"""Anonymous 3-day poll: one vote per cookie, hidden after close, owner totals."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import app  # noqa: E402
import credits as billing  # noqa: E402
import poll as moon_poll  # noqa: E402
import test_credits as tc  # noqa: E402

ADMIN = "test-secret-token"
CLOSE = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)


class CloseTime(unittest.TestCase):
    def test_constant_is_bangkok_1600_and_env_overrides_it(self):
        self.assertEqual(moon_poll.POLL_CLOSES_AT, "2026-12-10T09:00:00+00:00")
        self.assertEqual(moon_poll.closes_at(), CLOSE)
        self.assertTrue(moon_poll.is_open(CLOSE - timedelta(seconds=1)))
        self.assertFalse(moon_poll.is_open(CLOSE))
        with mock.patch.dict(os.environ, {"POLL_CLOSES_AT": "2026-12-11T00:00:00+00:00"}):
            self.assertEqual(moon_poll.closes_at(), datetime(2026, 12, 11, tzinfo=timezone.utc))
            self.assertTrue(moon_poll.is_open(CLOSE))
        with mock.patch.dict(os.environ, {"POLL_CLOSES_AT": "not-a-date"}):
            self.assertEqual(moon_poll.closes_at(), CLOSE)

    def test_percents_sum_to_100(self):
        self.assertEqual(moon_poll.percents({"yes": 0, "no": 0}), {"yes": 0, "no": 0})
        self.assertEqual(moon_poll.percents({"yes": 1, "no": 0}), {"yes": 100, "no": 0})
        self.assertEqual(moon_poll.percents({"yes": 1, "no": 1}), {"yes": 50, "no": 50})
        self.assertEqual(moon_poll.percents({"yes": 1, "no": 2}), {"yes": 33, "no": 67})

    def test_schema_stores_hash_option_and_time_only(self):
        table = billing.SCHEMA.split("moon_poll_votes", 1)[1].split(");", 1)[0]
        self.assertIn("voter_hash", table)
        self.assertIn("option", table)
        self.assertIn("created_at", table)
        for banned in ("ip", "visitor", "question", "reading", "email"):
            self.assertNotIn(banned, table)


class Store(unittest.TestCase):
    def setUp(self):
        self.svc = tc.json_service()

    def test_one_vote_per_hash_and_nothing_else_is_stored(self):
        digest = "ab" * 32
        first = self.svc.cast_poll_vote(digest, "yes")
        self.assertTrue(first["created"])
        self.assertEqual(first["counts"], {"yes": 1, "no": 0})
        again = self.svc.cast_poll_vote(digest, "no")
        self.assertFalse(again["created"])
        self.assertEqual(again["option"], "yes")
        self.assertEqual(again["counts"], {"yes": 1, "no": 0})
        with self.svc.store.read() as data:
            item = data["pollVotes"][digest]
            self.assertEqual(set(item), {"option", "createdAt"})
            self.assertEqual(item["option"], "yes")
            blob = json.dumps(data["pollVotes"])
        self.assertNotIn("ip", blob)
        self.assertNotIn("visitor", blob)
        self.assertEqual(self.svc.poll_choice(digest), "yes")
        self.assertIsNone(self.svc.poll_choice("nope"))
        with self.assertRaises(billing.PaymentError):
            self.svc.cast_poll_vote(digest, "maybe")


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = mock.patch.dict(os.environ, {"ADMIN_TOKEN": ADMIN})
        cls.env.start()
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.env.stop()

    def setUp(self):
        app.SERVICE = tc.json_service()

    def req(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        if data:
            r.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(r) as resp:
                raw = resp.read()
                payload = json.loads(raw or b"{}") if raw and path.startswith("/api/") else raw
                return resp.status, payload, resp.headers
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                payload = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                payload = raw
            return e.code, payload, e.headers

    def admin(self, path, token=ADMIN):
        return self.req("GET", path, headers={"X-Admin-Token": token})

    def test_vote_duplicate_rejected_and_admin_totals(self):
        extra = {
            "X-Visitor-Id": "vis_should_not_be_stored",
            "X-Forwarded-For": "203.0.113.9",
        }
        status, data, headers = self.req("POST", "/api/poll", {
            "option": "yes",
            "ip": "203.0.113.9",
            "userId": "acct_nope",
            "question": "secret question",
            "reading": "secret reading",
        }, extra)
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["choice"], "yes")
        self.assertEqual(data["results"]["total"], 1)
        self.assertEqual(data["results"]["options"][0]["percent"], 100)
        cookie = headers.get("Set-Cookie") or ""
        self.assertIn("moon_voter=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Secure", cookie)  # localhost is plain HTTP
        token = cookie.split("moon_voter=", 1)[1].split(";", 1)[0]
        digest = hashlib.sha256(token.encode()).hexdigest()
        self.assertNotIn(token, json.dumps(data))
        with app.SERVICE.store.read() as stored:
            item = stored["pollVotes"][digest]
            self.assertEqual(set(item), {"option", "createdAt"})
            blob = json.dumps(stored)
        for secret in ("203.0.113.9", "acct_nope", "secret question", "secret reading", "vis_should_not_be_stored", token):
            self.assertNotIn(secret, blob)

        status, data, _ = self.req("GET", "/api/poll")
        self.assertEqual(status, 200)
        self.assertTrue(data["open"])
        self.assertFalse(data["voted"])
        self.assertNotIn("results", data)
        self.assertEqual(data["question"]["th"], "อยากให้ถามจันทร์บันทึกประวัติการดูดวงไหม?")
        self.assertEqual([o["label"]["th"] for o in data["options"]], ["อยากให้บันทึก", "ไม่ต้องบันทึก"])

        status, data, _ = self.req("GET", "/api/poll", headers={"Cookie": f"moon_voter={token}"})
        self.assertTrue(data["voted"])
        self.assertEqual(data["choice"], "yes")
        self.assertEqual(data["results"]["total"], 1)

        status, data, _ = self.req("POST", "/api/poll", {"option": "no"}, {"Cookie": f"moon_voter={token}"})
        self.assertEqual(status, 409)
        self.assertEqual(data["code"], "already_voted")
        self.assertFalse(data["ok"])
        self.assertEqual(data["choice"], "yes")
        self.assertEqual(data["results"]["total"], 1)
        self.assertEqual(app.SERVICE.poll_counts(), {"yes": 1, "no": 0})

        status, data, _ = self.req("GET", "/api/admin/poll")
        self.assertEqual(status, 401)
        status, data, _ = self.admin("/api/admin/poll", token="wrong")
        self.assertEqual(status, 401)
        status, data, _ = self.admin("/api/admin/poll")
        self.assertEqual(status, 200)
        self.assertTrue(data["open"])
        self.assertEqual(data["closesAt"], "2026-12-10T09:00:00+00:00")
        self.assertEqual(data["results"]["total"], 1)
        self.assertEqual(data["question"]["th"], "อยากให้ถามจันทร์บันทึกประวัติการดูดวงไหม?")
        yes = next(o for o in data["results"]["options"] if o["id"] == "yes")
        no = next(o for o in data["results"]["options"] if o["id"] == "no")
        self.assertEqual((yes["count"], yes["percent"]), (1, 100))
        self.assertEqual((no["count"], no["percent"]), (0, 0))
        admin_blob = json.dumps(data)
        self.assertNotIn(digest, admin_blob)
        self.assertNotIn(token, admin_blob)

        status, _, _ = self.req("GET", "/oracle")
        self.assertEqual(status, 404)

    def test_closed_poll_is_hidden_and_stores_nothing(self):
        with mock.patch.dict(os.environ, {"POLL_CLOSES_AT": "2000-01-01T00:00:00+00:00"}):
            status, data, headers = self.req("GET", "/api/poll")
            self.assertEqual(status, 200)
            self.assertEqual(data, {"ok": True, "open": False})
            self.assertIsNone(headers.get("Set-Cookie"))
            status, data, _ = self.req("POST", "/api/poll", {"option": "yes"})
            self.assertEqual(status, 403)
            self.assertEqual(data, {"ok": False, "open": False, "code": "closed"})
            self.assertEqual(app.SERVICE.poll_counts(), {"yes": 0, "no": 0})
            status, data, _ = self.admin("/api/admin/poll")
            self.assertEqual(status, 200)
            self.assertFalse(data["open"])
            self.assertEqual(data["results"]["total"], 0)

    def test_bad_option_is_rejected(self):
        status, data, headers = self.req("POST", "/api/poll", {"option": "maybe"})
        self.assertEqual(status, 400)
        self.assertEqual(data["code"], "bad_option")
        self.assertIsNone(headers.get("Set-Cookie"))
        self.assertEqual(app.SERVICE.poll_counts(), {"yes": 0, "no": 0})

    def test_page_slots_stay_hidden_until_script_and_admin_shows_results(self):
        status, html, _ = self.req("GET", "/")
        self.assertEqual(status, 200)
        page = html.decode()
        self.assertIn('<aside class="poll" id="poll-home" hidden', page)
        self.assertIn('<aside class="poll poll-after" id="poll-result" hidden', page)
        self.assertNotIn("อยากให้ถามจันทร์บันทึกประวัติการดูดวงไหม?", page)
        self.assertIn('name="google-site-verification"', page)
        self.assertIn('data-i18n="noHistoryResult">ไม่มีการเก็บประวัติการดูดวง · แคปเก็บไว้ได้เอง<', page)
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("pollView.open = false", js)
        self.assertIn('el.innerHTML = show ? pollCardHtml() : ""', js)
        self.assertIn('localStorage.setItem(POLL_VOTE_KEY, choice)', js)
        admin = (ROOT / "static" / "admin.html").read_text(encoding="utf-8")
        self.assertIn('id="poll-card"', admin)
        self.assertIn("/api/admin/poll", admin)
        self.assertLess(admin.index('id="poll-card"'), admin.index('id="rows"'))


@unittest.skipUnless(tc.TEST_PG, "set TEST_DATABASE_URL to run against Postgres")
class PgStore(unittest.TestCase):
    def setUp(self):
        self.svc = tc.pg_service()

    def test_duplicate_is_rejected_in_postgres(self):
        yes = "a" * 64
        no = "b" * 64
        first = self.svc.cast_poll_vote(yes, "yes")
        self.assertTrue(first["created"])
        again = self.svc.cast_poll_vote(yes, "no")
        self.assertFalse(again["created"])
        self.assertEqual(again["option"], "yes")
        self.svc.cast_poll_vote(no, "no")
        self.assertEqual(self.svc.poll_counts(), {"yes": 1, "no": 1})
        self.assertEqual(self.svc.poll_choice(yes), "yes")
        self.assertIsNone(self.svc.poll_choice("c" * 64))


if __name__ == "__main__":
    unittest.main()
