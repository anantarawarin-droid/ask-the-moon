"""Customers choose how many cards a reading draws.

Random tarot is 1–5 cards (or 12 for the deep reading), still 1 credit.
The oracle stays 1, 2 or 3.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="moon-test-"))

import app  # noqa: E402
import credits as billing  # noqa: E402
import oracle  # noqa: E402
import tarot  # noqa: E402

VISITOR = "c" * 32
BASE = {"name": "น้ำเพชร", "birthDate": "2006-07-07", "topic": "love", "lang": "th",
        "question": "เขาจะกลับมาไหม"}


def _cards(n, deck="tarot"):
    if deck == "oracle":
        return oracle.draw(n)
    return tarot.draw(n)


class ParseAndDraw(unittest.TestCase):
    def test_default_is_three(self):
        params = app.parse_reading_request(BASE)
        self.assertEqual(params["cardCount"], 3)
        self.assertEqual(params["deck"], "tarot")

    def test_accepts_tarot_1_to_5_and_oracle_1_to_3(self):
        for n in (1, 2, 3, 4, 5):
            params = app.parse_reading_request({**BASE, "cardCount": n})
            self.assertEqual(params["cardCount"], n)
            params = app.parse_reading_request({**BASE, "cardCount": str(n)})
            self.assertEqual(params["cardCount"], n)
            self.assertEqual(app.reading_cost(n), 1)
        for n in (1, 2, 3):
            params = app.parse_reading_request({**BASE, "cardCount": str(n), "deck": "oracle"})
            self.assertEqual(params["cardCount"], n)

    def test_rejects_bad_counts(self):
        for bad in (0, 6, -1, "two", 1.5, True):
            with self.assertRaises(ValueError):
                app.parse_reading_request({**BASE, "cardCount": bad})
        for bad in (0, 4, 5, 6, 12):
            with self.assertRaises(ValueError):
                app.parse_reading_request({**BASE, "cardCount": bad, "deck": "oracle"})

    def test_oracle_draw_honours_count(self):
        for n in (1, 2, 3):
            cards = oracle.draw(n)
            self.assertEqual(len(cards), n)
            self.assertEqual(len({c["id"] for c in cards}), n)
            self.assertTrue(all(c["id"] in oracle.BY_ID for c in cards))

    def test_tarot_draw_honours_count(self):
        for n in (1, 2, 3, 4, 5):
            cards = tarot.draw(n)
            self.assertEqual(len(cards), n)
            self.assertEqual(len({c["id"] for c in cards}), n)

    def test_oracle_headings_follow_count(self):
        self.assertEqual(oracle.heading_th(1), "ไพ่ออราเคิล 1 ใบ")
        self.assertEqual(oracle.heading_en(1), "1 oracle card")
        self.assertEqual(oracle.heading_th(2), "ไพ่ออราเคิล 2 ใบ")
        self.assertEqual(oracle.heading_en(3), "3 oracle cards")
        self.assertEqual(oracle.HEADING_TH, "ไพ่ออราเคิล 3 ใบ")
        self.assertEqual(oracle.HEADING_EN, "3 oracle cards")


class VerdictScale(unittest.TestCase):
    def test_scaled_matches_unscaled_for_three_oracle_cards(self):
        for _ in range(40):
            cards = oracle.draw(3)
            self.assertEqual(oracle.verdict_scaled(cards), oracle.verdict(cards))

    def test_one_strong_oracle_card_can_be_a_yes(self):
        card = oracle._drawn(oracle.ALL_BY_ID["oracle-26"])  # Feeling Time: Happiness +2
        self.assertEqual(oracle.verdict_scaled([card]), "yes")
        self.assertEqual(oracle.verdict([card]), "likely")
        star = oracle._drawn(oracle.BY_ID["oracle-xmas-01"])  # Christmas: Star on the Treetop +2
        self.assertEqual(oracle.verdict_scaled([star]), "yes")
        self.assertEqual(oracle.verdict([star]), "likely")

    def test_gentle_christmas_card_alone_is_never_a_hard_no(self):
        for card in oracle.DECK:
            self.assertNotEqual(oracle.verdict_scaled([oracle._drawn(card)]), "no", card["id"])

    def test_lone_not_yet_time_stays_not_yet(self):
        card = oracle._drawn(oracle.ALL_BY_ID["oracle-08"])  # kept-aside Feeling Time card
        self.assertEqual(oracle.verdict_scaled([card]), "not_yet")
        self.assertEqual(oracle.verdict([card]), "not_yet")


class Generate(unittest.TestCase):
    def test_each_count_and_deck_draws_that_many(self):
        with mock.patch.object(app, "llm_generate", return_value=None):
            for deck, counts in (("tarot", (1, 2, 3, 4, 5)), ("oracle", (1, 2, 3))):
                for n in counts:
                    result = app.generate_reading(
                        app.parse_reading_request({**BASE, "deck": deck, "cardCount": n})
                    )
                    cards = result["tarot"]["cards"]
                    self.assertEqual(len(cards), n, (deck, n))
                    if deck == "oracle":
                        self.assertTrue(all(c["id"].startswith("oracle-") for c in cards))
                        self.assertEqual(result["tarot"]["headingTh"], oracle.heading_th(n))
                        self.assertEqual(result["tarot"]["headingEn"], oracle.heading_en(n))
                    else:
                        self.assertTrue(all(not c["id"].startswith("oracle-") for c in cards))
                    self.assertTrue(result["reading"])

    def test_planted_cards_still_ignored_when_count_is_one(self):
        params = app.parse_reading_request({
            **BASE, "deck": "oracle", "cardCount": 1,
            "cards": [{"id": "oracle-01"}, {"id": "oracle-02"}],
        })
        result = app.generate_reading(params)
        self.assertEqual(len(result["tarot"]["cards"]), 1)
        # Even if the planted id happened to be drawn, the request must not require it.
        self.assertTrue(result["tarot"]["cards"][0]["id"].startswith("oracle-"))


class Prompts(unittest.TestCase):
    def test_tarot_prompt_adapts_to_count(self):
        one = app.build_prompt("น้ำเพชร", "love", "เขาจะกลับมาไหม", "th", tarot.draw(1))[1]
        self.assertIn("single message", one)
        self.assertIn("this card", one)
        self.assertNotIn("ONE flowing story", one)
        two = app.build_prompt("น้ำเพชร", "love", "เขาจะกลับมาไหม", "th", tarot.draw(2))[1]
        self.assertIn("the first is the situation", two)
        self.assertIn("the second is the advice", two)
        three = app.build_prompt("น้ำเพชร", "love", "เขาจะกลับมาไหม", "th", tarot.draw(3))[1]
        self.assertIn("ONE flowing story", three)
        self.assertIn("these three cards", three)
        self.assertNotIn("the first is the situation", three)

    def test_oracle_prompt_adapts_to_count(self):
        one = app.build_oracle_prompt("น้ำเพชร", "love", "เขาจะกลับมาไหม", "th", oracle.draw(1))[1]
        self.assertIn("single message", one)
        self.assertIn("this card", one)
        two = app.build_oracle_prompt("น้ำเพชร", "love", "เขาจะกลับมาไหม", "th", oracle.draw(2))[1]
        self.assertIn("the first is the situation", two)
        self.assertIn("the second is the advice", two)
        three = app.build_oracle_prompt("น้ำเพชร", "love", "เขาจะกลับมาไหม", "th", oracle.draw(3))[1]
        self.assertIn("These three Ask the Moon oracle cards are one spread", three)
        self.assertIn(app.NO_ADVICE_RULE, three)
        self.assertNotIn("the first is the situation", three)

    def test_tarot_prompt_handles_four_and_five_without_naming_positions(self):
        four = app.build_prompt("น้ำเพชร", "love", "เขาจะกลับมาไหม", "th", tarot.draw(4))[1]
        self.assertIn("these four cards", four)
        self.assertIn("The four Rider-Waite-Smith", four)
        self.assertIn("ONE flowing story", four)
        self.assertIn("no positions", four)
        self.assertIn("do not name any card, number, or position", four)
        self.assertIn("150–260", four)
        self.assertNotIn("these three cards", four)
        self.assertNotIn("the first is the situation", four)
        self.assertIn(app.UNNAMED_RULE_EN, four)
        self.assertIn(app.UNNAMED_RULE_TH, four)
        cards = tarot.draw(5)
        five = app.build_prompt("Nam", "love", "Will he come back?", "en", cards)[1]
        self.assertIn("these five cards", five)
        self.assertIn("The five Rider-Waite-Smith", five)
        self.assertIn("how the five meanings together", five)
        self.assertNotIn("these three cards", five)
        self.assertNotIn("the first is the situation", five)
        self.assertIn(tarot.VERDICT_HINT_EN[tarot.verdict_scaled(cards)], five)


def _face(cid, reversed_=False):
    card = tarot.BY_ID[cid]
    return {"id": cid, "nameEn": card["nameEn"], "nameTh": card["nameTh"], "reversed": reversed_,
            "meaningEn": card["revEn"] if reversed_ else card["upEn"],
            "meaningTh": card["revTh"] if reversed_ else card["upTh"]}


class ScaleAndFallback(unittest.TestCase):
    def test_verdict_scaled_uses_the_three_card_thresholds_for_four_and_five(self):
        # +1 +1 +1 −1 −1 = 1. Unscaled that is "likely"; scaled by 3/5 it is "not_yet".
        cards = [_face(cid) for cid in ("wands-02", "wands-03", "wands-07")]
        cards += [_face(cid, True) for cid in ("wands-08", "wands-09")]
        raw = sum(tarot.card_score(c) for c in cards)
        self.assertEqual(raw, 1)
        self.assertEqual(tarot.verdict(cards), "likely")
        self.assertEqual(tarot.verdict_scaled(cards), "not_yet")
        self.assertEqual(tarot.verdict_scaled(cards), tarot.verdict_for_score(raw * tarot.DRAW_COUNT / 5))
        four = cards[:4]
        raw4 = sum(tarot.card_score(c) for c in four)
        self.assertEqual(tarot.verdict_scaled(four), tarot.verdict_for_score(raw4 * tarot.DRAW_COUNT / 4))
        # Three cards are unchanged by the scale.
        self.assertEqual(tarot.verdict_scaled(cards[:3]), tarot.verdict(cards[:3]))

    def test_fallback_handles_five_cards_and_uses_the_scaled_lean(self):
        bright = [_face(cid) for cid in ("major-19", "major-21", "major-17", "cups-01", "cups-10")]
        th = tarot.fallback_reading("น้ำเพชร", "เขาจะกลับมาไหม", "", "", bright, "th")
        en = tarot.fallback_reading("Nam", "Will he come back?", "", "", bright, "en")
        self.assertIn("ทั้งห้าใบ", th)
        self.assertNotIn("ทั้งสามใบ", th)
        self.assertIn("All five cards", en)
        self.assertNotIn("All three cards", en)
        for card in bright:
            self.assertIn(card["meaningTh"], th)
            self.assertIn(card["meaningEn"], en)
            self.assertNotIn(card["nameEn"], th)
            self.assertNotIn(card["nameEn"], en)
        mixed = [_face(cid) for cid in ("wands-02", "wands-03", "wands-07")]
        mixed += [_face(cid, True) for cid in ("wands-08", "wands-09")]
        text = tarot.fallback_reading("น้ำเพชร", "เขาจะกลับมาไหม", "", "", mixed, "th")
        self.assertIn("ยังไม่ใช่ตอนนี้", text)
        self.assertNotIn("มีแนวโน้มสูงว่าใช่", text)
        for card in mixed:
            self.assertIn(card["meaningTh"], text)


class PickerMarkup(unittest.TestCase):
    def test_tarot_picker_offers_four_and_five_and_oracle_copy_stays_1_to_3(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        for n in ("1", "2", "3", "4", "5", "12"):
            self.assertIn(f'data-count="{n}"', html)
        self.assertNotIn('data-count="10"', html)  # Celtic Cross has its own block
        self.assertIn("[1, 2, 3, 4, 5, state.deepCount]", js)
        self.assertIn("isOracle && (n === 4 || n === 5 || n === state.celticCount || n === state.deepCount)", js)
        self.assertIn("โหมดหลักเลือกได้ 1–5 ใบ", html)
        self.assertIn("อ่านเชิงลึก 12 ใบ ใช้ 20 คำถาม", html)
        self.assertIn("Celtic Cross วางไพ่ 10 ใบ ใช้ 15 คำถาม", html)
        self.assertNotIn("ก็เลือกบนเว็บได้ 1–5 ใบเหมือนกัน", html)
        self.assertIn("a 12-card deep reading for 20 questions", js)
        self.assertIn("Celtic Cross is 10 cards for 15 questions", js)
        self.assertIn("เปิดได้ฟรีวันละ 3 ครั้ง ไม่ใช้คำถามจากแพ็กเกจ", html)


class Credits(unittest.TestCase):
    def setUp(self):
        self.old = app.SERVICE
        app.SERVICE = billing.CreditService(billing.JsonStore(tempfile.mkdtemp(prefix="moon-cc-")))

    def tearDown(self):
        app.SERVICE = self.old

    def test_one_and_three_card_readings_cost_the_same_one_credit(self):
        # Use the free question, then two paid readings of different lengths.
        vid = VISITOR
        with mock.patch.object(app, "llm_generate", return_value=("ok", {})):
            first = app.paid_reading({**BASE, "cardCount": 1, "deck": "tarot"}, vid)
            self.assertEqual(first["charge"], {"kind": "free", "charged": True})
            self.assertEqual(len(first["tarot"]["cards"]), 1)
            order = app.SERVICE.create_order(vid, 15)
            app.SERVICE.approve(order["code"])
            # 11 baht is 1 credit; buy a second for the 3-card reading.
            order2 = app.SERVICE.create_order(vid, 15)
            app.SERVICE.approve(order2["code"])
            second = app.paid_reading({**BASE, "cardCount": 1, "deck": "oracle"}, vid)
            third = app.paid_reading({**BASE, "cardCount": 3, "deck": "tarot"}, vid)
        self.assertEqual(second["charge"], {"kind": "paid", "charged": True})
        self.assertEqual(third["charge"], {"kind": "paid", "charged": True})
        self.assertEqual(len(second["tarot"]["cards"]), 1)
        self.assertEqual(len(third["tarot"]["cards"]), 3)
        self.assertEqual(app.SERVICE.balance(vid)["credits"], 0)

    def test_four_and_five_card_tarot_readings_cost_one_credit(self):
        vid = VISITOR
        with mock.patch.object(app, "llm_generate", return_value=("ok", {})):
            first = app.paid_reading({**BASE, "cardCount": 4, "deck": "tarot"}, vid)
            self.assertEqual(first["charge"], {"kind": "free", "charged": True})
            self.assertEqual(len(first["tarot"]["cards"]), 4)
            self.assertEqual(first["tarot"]["lean"], tarot.verdict_scaled(first["tarot"]["cards"]))
            order = app.SERVICE.create_order(vid, 15)
            app.SERVICE.approve(order["code"])
            second = app.paid_reading({**BASE, "cardCount": 5, "deck": "tarot"}, vid)
        self.assertEqual(second["charge"], {"kind": "paid", "charged": True})
        self.assertNotIn("cost", second["charge"])  # 1 credit: the deep reading is the one that records a cost
        self.assertEqual(len(second["tarot"]["cards"]), 5)
        self.assertEqual(second["tarot"]["lean"], tarot.verdict_scaled(second["tarot"]["cards"]))
        self.assertEqual(app.SERVICE.balance(vid)["credits"], 0)


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.old = app.SERVICE
        app.SERVICE = billing.CreditService(billing.JsonStore(tempfile.mkdtemp(prefix="moon-cc-http-")))
        self.fast = mock.patch.object(app.accounts, "PBKDF2_ITERATIONS", 2000)
        self.fast.start()
        for lim in (app.accounts.SIGNUP_BY_IP, app.accounts.SIGNUP_GLOBAL):
            lim._hits.clear()
        self.cookie = None

    def tearDown(self):
        self.fast.stop()
        app.SERVICE = self.old

    def req(self, method, path, payload=None, cookie=True, raw=False):
        import urllib.error
        import urllib.request
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"X-Visitor-Id": VISITOR}
        if data:
            headers["Content-Type"] = "application/json"
        if cookie and self.cookie:
            headers["Cookie"] = self.cookie
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r) as resp:
                body = resp.read()
                if raw:
                    return resp.status, body, resp.headers
                return resp.status, json.loads(body or b"{}"), resp.headers
        except urllib.error.HTTPError as e:
            body = e.read()
            if raw:
                return e.code, body, e.headers
            return e.code, json.loads(body or b"{}"), None

    def signup(self):
        code, _, headers = self.req("POST", "/api/auth/signup",
                                    {"username": "count_tester", "password": "moon-pass-123"})
        self.assertEqual(code, 201)
        self.cookie = headers.get("Set-Cookie").split(";")[0]

    def _user_id(self, username="count_tester"):
        with app.SERVICE.store.read() as data:
            for u in data["users"].values():
                if u["username"] == username:
                    return u["id"]
        self.fail("signup did not create the test user")

    def test_http_respects_card_count_for_both_decks(self):
        self.signup()
        uid = self._user_id()
        # Six readings (1/2/3 x two decks): one free question + five paid.
        order = app.SERVICE.create_order(uid, 75)
        app.SERVICE.approve(order["code"])
        with mock.patch.object(app, "llm_generate", return_value=("AI count test", {})):
            for deck in ("tarot", "oracle"):
                for n in (1, 2, 3):
                    code, data, _ = self.req("POST", "/api/reading", {**BASE, "deck": deck, "cardCount": n})
                    self.assertEqual(code, 200, (deck, n, data))
                    self.assertEqual(len(data["tarot"]["cards"]), n)
                    self.assertEqual(data["deck"], deck)
                    self.assertTrue(data["charge"]["charged"])

    def test_http_rejects_invalid_count_without_charging(self):
        self.signup()
        uid = self._user_id()
        before = app.SERVICE.balance(uid)
        for bad in (0, 6):
            code, data, _ = self.req("POST", "/api/reading", {**BASE, "cardCount": bad})
            self.assertEqual(code, 400, bad)
            self.assertIn("1, 2, 3, 4, 5, 10 or 12", data.get("error", ""))
        code, data, _ = self.req("POST", "/api/reading", {**BASE, "deck": "oracle", "cardCount": 5})
        self.assertEqual(code, 400)
        self.assertIn("1, 2 or 3", data.get("error", ""))
        after = app.SERVICE.balance(uid)
        self.assertEqual(after["credits"], before["credits"])
        self.assertEqual(after["freeAvailable"], before["freeAvailable"])

    def test_http_tarot_four_and_five_cost_one_credit(self):
        self.signup()
        uid = self._user_id()
        with mock.patch.object(app, "llm_generate", return_value=("AI count test", {})):
            # No purchased credits yet: the 4-card draw uses the free question.
            code, data, _ = self.req("POST", "/api/reading", {**BASE, "cardCount": 4})
            self.assertEqual(code, 200, data)
            self.assertEqual(len(data["tarot"]["cards"]), 4)
            self.assertEqual(data["charge"], {"kind": "free", "charged": True})
            order = app.SERVICE.create_order(uid, 15)  # exactly 1 credit
            app.SERVICE.approve(order["code"])
            code, data, _ = self.req("POST", "/api/reading", {**BASE, "cardCount": 5})
            self.assertEqual(code, 200, data)
            self.assertEqual(len(data["tarot"]["cards"]), 5)
            self.assertEqual(data["charge"], {"kind": "paid", "charged": True})
            self.assertEqual(data["tarot"]["lean"], tarot.verdict_scaled(data["tarot"]["cards"]))
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 0)

    def test_oracle_route_stays_404(self):
        status, body, headers = self.req("GET", "/oracle", raw=True)
        self.assertEqual(status, 404)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("Page not found", body.decode())



if __name__ == "__main__":
    unittest.main()
