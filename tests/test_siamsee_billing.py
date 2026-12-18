"""โพธิ์เงิน โพธิ์ทอง billing: 1 credit = 2 draws, the unused 2nd draw kept server-side."""

import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import accounts  # noqa: E402
import app  # noqa: E402
import credits as billing  # noqa: E402
from siamsee_fortunes import FORTUNES  # noqa: E402

TEST_PG = os.environ.get("TEST_DATABASE_URL")


class Server:
    def __init__(self):
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Client:
    """A browser: remembers its session cookie (sent by hand, since it is marked Secure)."""

    def __init__(self, base):
        self.base = base
        self.cookie = None

    def call(self, method, path, body=None, cookie=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        cookie = cookie or self.cookie
        if cookie:
            req.add_header("Cookie", cookie)
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                self._keep(res)
                return res.status, json.loads(res.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    def _keep(self, res):
        for h in res.headers.get_all("Set-Cookie") or []:
            if h.startswith(accounts.COOKIE_NAME + "="):
                self.cookie = h.split(";", 1)[0]

    def cookie_header(self):
        return self.cookie


class BillingBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_service = app.SERVICE
        app.SERVICE = billing.CreditService(billing.JsonStore(cls.tmp.name))
        cls.srv = Server()

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        app.SERVICE = cls.old_service
        cls.tmp.cleanup()

    n = 0

    def setUp(self):
        for lim in (accounts.SIGNUP_BY_IP, accounts.SIGNUP_GLOBAL):
            lim._hits.clear()

    def account(self, credits):
        BillingBase.n += 1
        c = Client(self.srv.base)
        status, data = c.call("POST", "/api/auth/signup",
                              {"username": f"siam_bill_{BillingBase.n}_{os.getpid()}", "password": "moonlight-88"})
        self.assertIn(status, (200, 201), data)
        uid = self.uid(c)
        self.set_credits(uid, credits)
        return c, uid

    def uid(self, c):
        token = c.cookie.split("=", 1)[1]
        return app.SERVICE.session_user(app.accounts.token_hash(token))["id"]

    def set_credits(self, uid, credits):
        store = app.SERVICE.store
        if hasattr(store, "transaction"):
            with store.transaction() as data:
                app.SERVICE._visitor(data, uid)["credits"] = credits
        else:
            def fn(cur):
                cur.execute("INSERT INTO moon_visitors (id, credits) VALUES (%s, %s) "
                            "ON CONFLICT (id) DO UPDATE SET credits = EXCLUDED.credits", (uid, credits))
            store_run = getattr(app.SERVICE, "_run")
            store_run(fn)

    def credits(self, uid):
        return app.SERVICE.balance(uid)["credits"]

    def draw(self, c, cookie=None):
        return c.call("POST", "/api/siamsee/draw", {}, cookie)

    def state(self, c, cookie=None):
        return c.call("GET", "/api/siamsee/state", None, cookie)


class SiamseeBilling(BillingBase):
    def test_login_required(self):
        c = Client(self.srv.base)
        status, data = self.draw(c)
        self.assertEqual(status, 401)
        self.assertEqual(data["code"], "login_required")
        status, data = self.state(c)
        self.assertEqual(status, 200)
        self.assertFalse(data["loggedIn"])

    def test_charge_first_second_free_third_charges(self):
        c, uid = self.account(3)
        s, d = self.state(c)
        self.assertEqual((d["pendingDraw"], d["drawsLeft"], d["nextDrawCost"], d["credits"]), (False, 2, 1, 3))

        s, d1 = self.draw(c)
        self.assertEqual(s, 200, d1)
        self.assertTrue(d1["charged"])
        self.assertEqual((d1["credits"], d1["pendingDraw"], d1["drawsLeft"]), (2, True, 1))
        self.assertIn(d1["fortune"], FORTUNES)
        self.assertIn(d1["leaf"], ("gold", "silver"))

        s, d2 = self.draw(c)
        self.assertFalse(d2["charged"])
        self.assertEqual((d2["credits"], d2["pendingDraw"], d2["drawsLeft"]), (2, False, 0))

        s, d3 = self.draw(c)
        self.assertTrue(d3["charged"])
        self.assertEqual((d3["credits"], d3["pendingDraw"], d3["drawsLeft"]), (1, True, 1))

    def test_pending_second_draw_survives_refresh_new_tab_and_new_login(self):
        c, uid = self.account(1)
        self.assertTrue(self.draw(c)[1]["charged"])
        # refresh: state still shows the paid 2nd draw waiting
        s, d = self.state(c)
        self.assertEqual((d["pendingDraw"], d["drawsLeft"], d["credits"]), (True, 1, 0))
        # new tab: same session, separate client
        tab = Client(self.srv.base)
        s, d = self.draw(tab, cookie=c.cookie_header())
        self.assertEqual(s, 200, d)
        self.assertFalse(d["charged"])
        # cleared storage / another device: the pending draw lives on the account, not the browser
        c2, uid2 = self.account(1)
        self.assertTrue(self.draw(c2)[1]["charged"])
        fresh = Client(self.srv.base)
        s, d = self.state(fresh, cookie=c2.cookie_header())
        self.assertTrue(d["pendingDraw"])
        s, d = self.draw(fresh, cookie=c2.cookie_header())
        self.assertEqual(s, 200)
        self.assertFalse(d["charged"])
        self.assertEqual(self.credits(uid2), 0)

    def test_insufficient_credits(self):
        c, uid = self.account(0)
        s, d = self.draw(c)
        self.assertEqual(s, 402)
        self.assertEqual(d["code"], "no_credits")
        self.assertEqual(self.credits(uid), 0)
        # a paid first draw with the last credit, then the free 2nd still works at 0 credits
        self.set_credits(uid, 1)
        self.assertTrue(self.draw(c)[1]["charged"])
        s, d = self.draw(c)
        self.assertEqual(s, 200)
        self.assertFalse(d["charged"])
        s, d = self.draw(c)
        self.assertEqual(s, 402)
        self.assertEqual(self.credits(uid), 0)

    def test_free_question_is_not_used_by_siamsee(self):
        c, uid = self.account(0)
        self.assertEqual(self.draw(c)[0], 402)
        self.assertTrue(app.SERVICE.balance(uid)["freeAvailable"])

    def test_concurrent_double_submit_charges_once_per_pair(self):
        c, uid = self.account(2)
        cookie = c.cookie_header()
        for rnd in range(6):
            self.set_credits(uid, 2)
            with app.SERVICE.store.transaction() if hasattr(app.SERVICE.store, "transaction") else _noop():
                pass
            # clear any pending
            if app.SERVICE.siamsee_state(uid)["pendingDraw"]:
                app.SERVICE.siamsee_take_draw(uid)
            before = self.credits(uid)
            with ThreadPoolExecutor(8) as ex:
                results = list(ex.map(lambda _: self.draw(Client(self.srv.base), cookie), range(8)))
            oks = [d for s, d in results if s == 200]
            charged = [d for d in oks if d["charged"]]
            self.assertEqual(len(oks), 4, results)       # 2 credits = 4 draws
            self.assertEqual(len(charged), 2)
            self.assertEqual(sum(1 for s, _ in results if s == 402), 4)
            self.assertEqual(self.credits(uid), before - 2)
            self.assertFalse(app.SERVICE.siamsee_state(uid)["pendingDraw"])

    def test_no_fortune_history_stored(self):
        c, uid = self.account(1)
        _, d = self.draw(c)
        raw = json.dumps(getattr(app.SERVICE.store, "_data", {}), ensure_ascii=False)
        if raw != "{}":
            self.assertNotIn(d["fortune"], raw)


import contextlib


@contextlib.contextmanager
def _noop():
    yield


@unittest.skipUnless(TEST_PG, "set TEST_DATABASE_URL to run against Postgres")
class SiamseeBillingPostgres(BillingBase):
    @classmethod
    def setUpClass(cls):
        cls.old_service = app.SERVICE
        app.SERVICE = billing.PostgresCreditService(TEST_PG)
        cls.srv = Server()

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        app.SERVICE.close()
        app.SERVICE = cls.old_service

    def test_pg_pair_and_concurrency(self):
        c, uid = self.account(2)
        cookie = c.cookie_header()
        self.assertTrue(self.draw(c)[1]["charged"])
        self.assertTrue(self.state(c)[1]["pendingDraw"])
        self.assertFalse(self.draw(c)[1]["charged"])
        self.assertEqual(self.credits(uid), 1)
        with ThreadPoolExecutor(8) as ex:
            results = list(ex.map(lambda _: self.draw(Client(self.srv.base), cookie), range(8)))
        oks = [d for s, d in results if s == 200]
        self.assertEqual(len(oks), 2, results)
        self.assertEqual(sum(1 for d in oks if d["charged"]), 1)
        self.assertEqual(self.credits(uid), 0)


if __name__ == "__main__":
    unittest.main()
