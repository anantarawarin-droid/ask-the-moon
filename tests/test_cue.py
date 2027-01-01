"""The Cue: 30 verbatim cards, free server-side draws, 3 per Bangkok day."""

import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="moon-cue-test-"))

import accounts  # noqa: E402
import app  # noqa: E402
import credits as billing  # noqa: E402
import daily  # noqa: E402
import the_cue  # noqa: E402

EXPECTED = [
    (1, "Not Yet", "ยังไม่ใช่ตอนนี้ จังหวะยังไม่มา"),
    (2, "Wait", "ตั้งสติ คำนวณ และรออย่างรอบคอบ"),
    (3, "Pause", "พักสิ่งที่คิดแล้วมองในมุมที่ห่างออกมา"),
    (4, "Later", "ค่อยนำเรื่องนี้มาคิดหลังจากนี้ ตอนนี้ทำใจให้สบายก่อน"),
    (5, "Hold On", "อย่าเพิ่งตัดสินใจแต่อย่าถึงกับล้มเลิกความตั้งใจ พักไว้จนกว่าจะคิดอย่างถี่ถ้วน"),
    (6, "Soon", "ใกล้ถึงแล้ว อะไรที่ถามมา ใช่ มันใกล้ถึงแล้ว"),
    (7, "Slow Down", "ผ่อนผันลงหน่อย อะไรที่เกิดจากการเร่งรีบ ย่อมมีโอกาสพลาดกว่า"),
    (8, "Timing", "ขึ้นอยู่กับเวลา"),
    (9, "Stand By", "ใกล้ถึงตาคุณแล้ว อะไรที่เตรียมไว้หลังม่าน ใกล้ได้เวลาหยิบขึ้นมาโชว์"),
    (10, "Sleep On It", "นอนซะ"),
    (11, "Ask Again", "ตั้งคำถามให้ตรงจุดกว่านี้ แล้วลองใหม่"),
    (12, "Reconsider", "ลองเช็กเงื่อนไขอีกทีว่าคุ้มจริงไหม"),
    (13, "Look Closer", "อย่ามองข้ามรายละเอียดเล็กๆน้อยๆ"),
    (14, "Trust Gut", "สัญชาตญาณคุณบอกคำตอบไปแล้ว"),
    (15, "Let Go", "สุดทางก็ต้องวาง ไม่มีอะไรนิรันดร์"),
    (16, "Reframe", "เปลี่ยนคำถามใหม่ มุมมองจะเปลี่ยนตาม"),
    (17, "Check Ego", "อยากได้จริง หรือ อยากชนะกันแน่?"),
    (18, "Space", "หาพื้นที่ที่ใจจะสงบ คำตอบอยู่ที่นั่น"),
    (19, "Listen", "เงียบฟังเสียงข้างในมากกว่าเสียงคนอื่น"),
    (20, "Unlearn", "ทิ้งความเชื่อเก่าที่กดคุณไว้ก่อน"),
    (21, "Maybe", "ก้ำกึ่ง 50/50"),
    (22, "Go For It", "ลงมือทำ"),
    (23, "Green Light", "ไม่ว่าจะเรื่องอะไร คำตอบคือ ใช่"),
    (24, "Surprise", "มีเรื่องเหนือความคาดหมายรออยู่นะ"),
    (25, "Up To You", "คุณต้องตัดสินใจเรื่องนี้"),
    (26, "Take A Shot", "เกิดมาทั้งทีมาลองดูสักตั้ง"),
    (27, "Better Way", "มีทางอื่น"),
    (28, "Protect", "ป้องกันขอบเขตให้ดี"),
    (29, "Align", "ตรงกับจังหวะชีวิตตอนนี้พอดี"),
    (30, "New Door", "เปลี่ยนเรื่อง"),
]


class Deck(unittest.TestCase):
    def test_thirty_cards_verbatim(self):
        self.assertEqual(the_cue.CARDS, EXPECTED)
        self.assertEqual(len(the_cue.BY_NUMBER), 30)

    def test_card_texts_use_real_sara_ae(self):
        for _, name, meaning in the_cue.CARDS:
            self.assertNotIn("เเ", name)
            self.assertNotIn("เเ", meaning)
        self.assertNotIn("เเ", (ROOT / "the_cue.py").read_text(encoding="utf-8"))

    def test_assets_exist_and_sizes(self):
        from PIL import Image
        for n, _, _ in EXPECTED:
            for suffix, size in (("", (480, 654)), ("-thumb", (220, 300))):
                p = ROOT / "static" / "oracle" / f"cue-{n:02d}{suffix}.webp"
                self.assertTrue(p.is_file(), p)
                self.assertEqual(Image.open(p).size, size)
        for name, size in (("card-back-cue.webp", (480, 654)), ("card-back-cue-thumb.webp", (220, 300))):
            self.assertEqual(Image.open(ROOT / "static" / "oracle" / name).size, size)

    def test_christmas_assets_untouched(self):
        for n in range(1, 31):
            self.assertTrue((ROOT / "static" / "oracle" / f"oracle-xmas-{n:02d}.webp").is_file())
        self.assertTrue((ROOT / "static" / "oracle" / "card-back-xmas.webp").is_file())

    def test_draw_uses_system_random_and_covers_deck(self):
        import secrets
        self.assertIn("SystemRandom", (ROOT / "the_cue.py").read_text(encoding="utf-8"))
        seen = {the_cue.draw()["number"] for _ in range(3000)}
        self.assertEqual(seen, set(range(1, 31)))
        card = the_cue.draw()
        self.assertEqual(card["meaningTh"], the_cue.BY_NUMBER[card["number"]]["meaningTh"])
        self.assertIsInstance(secrets.SystemRandom(), secrets.SystemRandom)


class QuotaStore:
    def make(self):
        raise NotImplementedError

    def test_three_then_limit(self):
        svc = self.make()
        today = date(2026, 12, 26)
        keys = ["ip:a", "dev:b"]
        self.assertEqual(svc.cue_used(keys, today), 0)
        for i in range(1, 4):
            self.assertEqual(svc.cue_take(keys, today, 3), i)
        with self.assertRaises(billing.PaymentError) as cm:
            svc.cue_take(keys, today, 3)
        self.assertEqual(cm.exception.status, 429)
        self.assertEqual(svc.cue_used(keys, today), 3)

    def test_resets_next_bangkok_day(self):
        svc = self.make()
        d1, d2 = date(2026, 12, 26), date(2026, 12, 27)
        keys = ["ip:c", "dev:d"]
        for _ in range(3):
            svc.cue_take(keys, d1, 3)
        self.assertEqual(svc.cue_used(keys, d2), 0)
        self.assertEqual(svc.cue_take(keys, d2, 3), 1)
        # 16:59 UTC = 23:59 Bangkok; 17:00 UTC = next Bangkok day
        self.assertEqual(daily.bangkok_today(datetime(2026, 12, 26, 16, 59, tzinfo=timezone.utc)), d1)
        self.assertEqual(daily.bangkok_today(datetime(2026, 12, 26, 17, 0, tzinfo=timezone.utc)), d2)

    def test_shared_key_blocks(self):
        svc = self.make()
        today = date(2026, 12, 26)
        for i in range(3):
            svc.cue_take(["ip:e", f"dev:{i}"], today, 3)
        # A new device cookie on the same IP is still capped by the IP key.
        with self.assertRaises(billing.PaymentError):
            svc.cue_take(["ip:e", "dev:new"], today, 3)
        # Same device from another IP is still capped by the device key.
        for i in range(3):
            svc.cue_take([f"ip:x{i}", "dev:same"], today, 3)
        with self.assertRaises(billing.PaymentError):
            svc.cue_take(["ip:other", "dev:same"], today, 3)
        # Logged-in draws that also increment the device key still block a later guest
        # on that device, and guest draws still block a later login on that device.
        for _ in range(3):
            svc.cue_take(["ip:login", "dev:browser", "user:acct"], today, 3)
        with self.assertRaises(billing.PaymentError):
            svc.cue_take(["ip:logout", "dev:browser"], today, 3)
        for _ in range(3):
            svc.cue_take(["ip:guest", "dev:phone"], today, 3)
        with self.assertRaises(billing.PaymentError):
            svc.cue_take(["ip:signed", "dev:phone", "user:acct2"], today, 3)

    def test_concurrent_draws_never_exceed_limit(self):
        svc = self.make()
        today = date(2026, 12, 26)
        ok = []
        lock = threading.Lock()

        def run():
            try:
                svc.cue_take(["ip:conc", "dev:conc"], today, 3)
                with lock:
                    ok.append(1)
            except billing.PaymentError:
                pass

        threads = [threading.Thread(target=run) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(ok), 3)


class JsonQuota(QuotaStore, unittest.TestCase):
    def make(self):
        return billing.CreditService(billing.JsonStore(tempfile.mkdtemp(prefix="moon-cue-")))


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "TEST_DATABASE_URL not set")
class PostgresQuota(QuotaStore, unittest.TestCase):
    def make(self):
        svc = billing.PostgresCreditService(os.environ["TEST_DATABASE_URL"])
        with svc._tx() as cur:
            cur.execute("DELETE FROM moon_cue_draws")
        return svc


class _HttpsCookiePolicy(http.cookiejar.DefaultCookiePolicy):
    """Production session cookies are Secure; the test server is plain HTTP."""

    def return_ok_secure(self, cookie, request):
        return True


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def client(self):
        jar = http.cookiejar.CookieJar(policy=_HttpsCookiePolicy())
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)), jar

    def call(self, opener, path, method="GET", ip=None, headers=None, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        if ip:
            req.add_header("X-Forwarded-For", ip)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with opener.open(req) as r:
                return r.status, json.loads(r.read().decode()), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode()), e.headers

    def signup(self, opener, username, ip):
        st, data, _ = self.call(
            opener, "/api/auth/signup", "POST", ip=ip,
            body={"username": username, "password": "moonlight-88"},
        )
        self.assertEqual(st, 201, data)
        self.assertEqual(data["account"]["username"], username)
        st, me, _ = self.call(opener, "/api/auth/me", ip=ip, headers={"X-Visitor-Id": "a" * 32})
        self.assertEqual(st, 200, me)
        self.assertEqual(me["account"]["username"], username)
        return data

    def logout(self, opener, ip):
        st, data, _ = self.call(opener, "/api/auth/logout", "POST", ip=ip, body={})
        self.assertEqual(st, 200, data)
        self.assertIsNone(data["account"])

    def draw_three(self, opener, ip):
        for left in (2, 1, 0):
            st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip)
            self.assertEqual(st, 200, data)
            self.assertEqual(data["remaining"], left)

    def test_page_served(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/the-cue") as r:
            html = r.read().decode()
            self.assertEqual(r.status, 200)
        self.assertIn("ตั้งคำถามในใจ แล้วเลือกไพ่ 1 ใบ", html)
        self.assertIn("เลือกไพ่ 1 ใบ", html)
        self.assertIn("The Cue · ฟรีถึง 7 ม.ค.", html)
        self.assertIn('id="cue-panel"', html)
        self.assertIn('id="cue-fan"', html)
        self.assertIn('id="deck-oracle"', html)
        self.assertIn("ถามจันทร์", html)

    def test_guest_three_draws_then_429_even_after_clearing_storage(self):
        ip = "203.0.113.41"
        opener, jar = self.client()
        st, data, hdrs = self.call(opener, "/api/cue/state", ip=ip)
        self.assertEqual(st, 200)
        self.assertEqual((data["remaining"], data["limit"]), (3, 3))
        cookie = hdrs.get("Set-Cookie") or ""
        self.assertIn("moon_cue=", cookie)
        self.assertIn("HttpOnly", cookie)
        for left in (2, 1, 0):
            st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip)
            self.assertEqual(st, 200)
            self.assertEqual(data["remaining"], left)
            self.assertIn(data["card"]["number"], range(1, 31))
            self.assertEqual(data["card"]["meaningTh"], the_cue.BY_NUMBER[data["card"]["number"]]["meaningTh"])
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip)
        self.assertEqual(st, 429)
        self.assertEqual(data["code"], "cue_limit")
        # Clearing localStorage / cookies (fresh client) on the same IP cannot bypass the cap.
        fresh, _ = self.client()
        st, data, _ = self.call(fresh, "/api/cue/state", ip=ip, headers={"X-Visitor-Id": "f" * 32})
        self.assertEqual(data["remaining"], 0)
        st, data, _ = self.call(fresh, "/api/cue/draw", "POST", ip=ip)
        self.assertEqual(st, 429)
        # Another IP with its own cookie still has draws.
        other, _ = self.client()
        st, data, _ = self.call(other, "/api/cue/state", ip="203.0.113.42")
        self.assertEqual(data["remaining"], 3)

    def test_logged_in_draws_block_same_device_after_logout_and_new_ip(self):
        opener, jar = self.client()
        ip_a, ip_b = "203.0.113.51", "203.0.113.52"
        self.signup(opener, "cue_in_then_out", ip_a)
        st, data, _ = self.call(opener, "/api/cue/state", ip=ip_a)
        self.assertEqual(st, 200)
        self.assertEqual(data["remaining"], 3)
        self.assertTrue(any(c.name == "moon_cue" for c in jar))
        self.draw_three(opener, ip_a)
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip_a)
        self.assertEqual(st, 429)
        self.logout(opener, ip_a)
        st, me, _ = self.call(opener, "/api/auth/me", ip=ip_a, headers={"X-Visitor-Id": "a" * 32})
        self.assertEqual(st, 200, me)
        self.assertIsNone(me["account"])
        # Same browser/device, logged out, different network: device cookie still caps the day.
        st, data, _ = self.call(opener, "/api/cue/state", ip=ip_b)
        self.assertEqual(st, 200)
        self.assertEqual(data["remaining"], 0)
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip_b)
        self.assertEqual(st, 429)
        self.assertEqual(data["code"], "cue_limit")

    def test_guest_draws_block_same_device_after_login_and_new_ip(self):
        opener, jar = self.client()
        ip_a, ip_b = "203.0.113.61", "203.0.113.62"
        st, data, _ = self.call(opener, "/api/cue/state", ip=ip_a)
        self.assertEqual(st, 200)
        self.assertEqual(data["remaining"], 3)
        self.assertTrue(any(c.name == "moon_cue" for c in jar))
        self.draw_three(opener, ip_a)
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip_a)
        self.assertEqual(st, 429)
        # Sign in on a different network with the same device cookie.
        self.signup(opener, "cue_out_then_in", ip_b)
        st, data, _ = self.call(opener, "/api/cue/state", ip=ip_b)
        self.assertEqual(st, 200)
        self.assertEqual(data["remaining"], 0)
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip_b)
        self.assertEqual(st, 429)
        self.assertEqual(data["code"], "cue_limit")

    def test_homepage_slot_opens_cue_inline(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        cue_js = (ROOT / "static" / "cue.js").read_text(encoding="utf-8")
        self.assertIn('id="deck-oracle"', html)
        self.assertIn('data-choice="oracle"', html)
        self.assertNotIn('href="/the-cue"', html)
        self.assertIn('id="cue-panel"', html)
        self.assertIn('id="cue-fan"', html)
        self.assertIn('class="pick-table cue-inline"', html)
        self.assertIn("เลือกไพ่ 1 ใบ", html)
        self.assertIn("ตั้งคำถามในใจ แล้วเลือกไพ่ 1 ใบ", html)
        self.assertNotIn('id="cue-shuffle"', html)
        self.assertIn('id="pick-shuffle"', html)
        self.assertIn("สับไพ่ใหม่", html)
        self.assertIn("The Cue · ฟรีถึง 7 ม.ค.", html)
        self.assertNotIn('id="cue-kicker"', html)
        self.assertNotIn('class="cue-title"', html)
        self.assertLess(html.index('id="form-fields"'), html.index('class="choice-grid"'))
        self.assertLess(html.index('class="choice-grid"'), html.index('id="cue-panel"'))
        self.assertLess(html.index('id="cue-panel"'), html.index('id="pick-table"'))
        self.assertIn('deckOracleSub: "The Cue · ฟรีถึง 7 ม.ค."', js)
        self.assertIn('deckOracleSub: "The Cue · free until Jan 7"', js)
        self.assertIn("function preferredCue", js)
        self.assertIn("setCueOpen(true)", js)
        self.assertIn('path === "/the-cue"', js)
        self.assertNotIn("fields.hidden = on", js)
        self.assertNotIn('panel.scrollIntoView', js)
        self.assertIn('if (rest) rest.hidden = on;', js)
        self.assertIn("Ask your question in your mind, then pick 1 card", cue_js)
        self.assertIn('title: "Pick 1 card"', cue_js)
        self.assertNotIn("cue-shuffle", cue_js)
        self.assertNotIn('shuffle: "Shuffle"', cue_js)
        self.assertIn("free draws left today", cue_js)
        self.assertIn("const FAN = 18;", cue_js)
        self.assertIn("/oracle/card-back-cue.webp?v=1", cue_js)
        self.assertIn("window.MoonCue", cue_js)
        self.assertIn("/api/cue/draw", cue_js)
        self.assertIn("/api/cue/state", cue_js)
        self.assertIn("เปิดได้ไม่จำกัด", cue_js)
        self.assertIn("Unlimited draws", cue_js)
        self.assertIn("refresh()", cue_js)
        self.assertIn("MoonCue.refresh", js)
        css = (ROOT / "static" / "cue.css").read_text(encoding="utf-8")
        styles = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".pick-fan { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr));", styles)
        self.assertIn(".cue-inline { text-align: left; }", css)
        self.assertNotIn("fields.hidden", js)

    def test_shared_the_cue_link_serves_homepage(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/") as home:
            home_html = home.read().decode()
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/the-cue") as cue:
            cue_html = cue.read().decode()
            self.assertEqual(cue.status, 200)
        self.assertIn('id="cue-panel"', home_html)
        self.assertIn('id="cue-panel"', cue_html)
        self.assertEqual(home_html, cue_html)

    def google_session(self, email, sub):
        user = app.SERVICE.upsert_google_user(sub, email, accounts.new_account_id())
        token = accounts.new_session_token()
        app.SERVICE.create_session(user["id"], accounts.token_hash(token), accounts.session_expiry())
        return user, {"Cookie": f"{accounts.COOKIE_NAME}={token}"}

    def draw_n(self, opener, ip, n, headers=None):
        last = None
        for _ in range(n):
            st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip, headers=headers)
            self.assertEqual(st, 200, data)
            self.assertIn(data["card"]["number"], range(1, 31))
            last = data
        return last

    def test_unlimited_account_by_username_can_draw_past_limit(self):
        opener, _ = self.client()
        ip = "203.0.113.71"
        self.signup(opener, "CueOwner71", ip)
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": " cueowner71 , other_name "}):
            st, data, _ = self.call(opener, "/api/cue/state", ip=ip)
            self.assertEqual(st, 200, data)
            self.assertTrue(data["unlimited"])
            self.assertEqual((data["remaining"], data["limit"]), (3, 3))
            last = self.draw_n(opener, ip, 5)
            self.assertTrue(last["unlimited"])
            self.assertEqual((last["remaining"], last["limit"]), (3, 3))
            st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip)
            self.assertEqual(st, 200, data)
            self.assertTrue(data["unlimited"])

    def test_unlimited_account_by_google_email_case_insensitive(self):
        opener, _ = self.client()
        ip = "203.0.113.72"
        user, headers = self.google_session("Owner.Cue72@Example.COM", "sub-cue-72")
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": "owner.cue72@example.com"}):
            st, data, _ = self.call(opener, "/api/cue/state", ip=ip, headers=headers)
            self.assertEqual(st, 200, data)
            self.assertTrue(data["unlimited"])
            last = self.draw_n(opener, ip, 5, headers=headers)
            self.assertTrue(last["unlimited"])
            self.assertEqual((last["remaining"], last["limit"]), (3, 3))
        # Matching by account id also works.
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": user["id"].upper()}):
            st, data, _ = self.call(opener, "/api/cue/state", ip=ip, headers=headers)
            self.assertTrue(data["unlimited"])

    def test_unlimited_bypasses_exhausted_guest_ip_and_device(self):
        opener, jar = self.client()
        ip = "203.0.113.73"
        st, data, _ = self.call(opener, "/api/cue/state", ip=ip)
        self.assertEqual(data["remaining"], 3)
        self.assertTrue(any(c.name == "moon_cue" for c in jar))
        self.draw_three(opener, ip)
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip)
        self.assertEqual(st, 429)
        self.assertEqual(data["code"], "cue_limit")
        self.signup(opener, "cue_owner_73", ip)
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": "CUE_OWNER_73"}):
            st, data, _ = self.call(opener, "/api/cue/state", ip=ip)
            self.assertEqual(st, 200, data)
            self.assertTrue(data["unlimited"])
            self.assertGreater(data["remaining"], 0)
            last = self.draw_n(opener, ip, 5)
            self.assertTrue(last["unlimited"])
            self.assertEqual((last["remaining"], last["limit"]), (3, 3))
        # Unlimited draws must not consume the IP/device quota.
        self.logout(opener, ip)
        st, data, _ = self.call(opener, "/api/cue/state", ip=ip)
        self.assertEqual(data["remaining"], 0)
        self.assertFalse(data.get("unlimited"))
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip)
        self.assertEqual(st, 429)
        self.assertEqual(data["code"], "cue_limit")

    def test_other_accounts_and_guests_still_limited_to_three(self):
        guest, _ = self.client()
        guest_ip = "203.0.113.74"
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": "cue_owner_listed"}):
            self.draw_three(guest, guest_ip)
            st, data, _ = self.call(guest, "/api/cue/draw", "POST", ip=guest_ip)
            self.assertEqual(st, 429)
            self.assertEqual(data["code"], "cue_limit")
            other, _ = self.client()
            other_ip = "203.0.113.75"
            self.signup(other, "cue_other_75", other_ip)
            st, data, _ = self.call(other, "/api/cue/state", ip=other_ip)
            self.assertEqual((data["remaining"], data["limit"]), (3, 3))
            self.assertFalse(data.get("unlimited"))
            self.draw_three(other, other_ip)
            st, data, _ = self.call(other, "/api/cue/draw", "POST", ip=other_ip)
            self.assertEqual(st, 429)
            self.assertEqual(data["code"], "cue_limit")

    def test_empty_or_unset_unlimited_accounts_keeps_normal_quota(self):
        opener, _ = self.client()
        ip = "203.0.113.76"
        self.signup(opener, "cue_plain_76", ip)
        for value in (None, "", "  ,  "):
            patch = mock.patch.dict(os.environ, {}, clear=False)
            with patch:
                if value is None:
                    os.environ.pop("CUE_UNLIMITED_ACCOUNTS", None)
                else:
                    os.environ["CUE_UNLIMITED_ACCOUNTS"] = value
                st, data, _ = self.call(opener, "/api/cue/state", ip=ip)
                self.assertEqual(st, 200, data)
                self.assertEqual((data["remaining"], data["limit"]), (3, 3))
                self.assertFalse(data.get("unlimited"))
        self.draw_three(opener, ip)
        st, data, _ = self.call(opener, "/api/cue/draw", "POST", ip=ip)
        self.assertEqual(st, 429)
        self.assertEqual(data["code"], "cue_limit")


class UnlimitedMatch(unittest.TestCase):
    def test_match_is_case_insensitive_and_ignores_blank_entries(self):
        user = {"id": "acct_ABC", "username": "MoonOwner", "email": "Owner@Example.COM"}
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": " other, owner@example.com "}):
            self.assertTrue(app.cue_user_unlimited(user))
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": "MOONOWNER"}):
            self.assertTrue(app.cue_user_unlimited(user))
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": "acct_abc"}):
            self.assertTrue(app.cue_user_unlimited(user))
        with mock.patch.dict(os.environ, {"CUE_UNLIMITED_ACCOUNTS": ""}):
            self.assertFalse(app.cue_user_unlimited(user))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CUE_UNLIMITED_ACCOUNTS", None)
            self.assertFalse(app.cue_user_unlimited(user))
        self.assertFalse(app.cue_user_unlimited(None))


if __name__ == "__main__":
    unittest.main()
