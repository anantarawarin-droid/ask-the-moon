"""Tests for the 10-card Celtic Cross tarot spread (random draw & own-cards mode, 15 credits; 12-card stays 20)."""
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
import urllib.error
import urllib.request

import app
import credits as billing
import tarot

ROOT = Path(__file__).resolve().parent.parent
VISITOR = "v_celtic_cross_test_0001"
BASE = {"name": "น้ำเพชร", "question": "งานนี้จะไปทางไหน", "lang": "th", "deck": "tarot"}
OWN10 = [{"id": c["id"], "reversed": i % 3 == 0} for i, c in enumerate(tarot.DECK[:10])]

EXPECTED_TH_POSITIONS = [
    "สถานการณ์ปัจจุบัน",
    "อุปสรรคที่ขัดขวาง",
    "ไพ่พลังงานภายในจิตใจ",
    "อดีตที่ผ่านมา",
    "อนาคตที่กำลังจะเกิดขึ้น",
    "เหตุการณ์ต่อเนื่องในอนาคต",
    "ไพ่ตัวตนทัศนคติผู้ถาม",
    "สภาพแวดล้อมที่ส่งผลถึงปัจจุบัน",
    "สิ่งที่อยู่ภายในใจ ทั้งความหวังและความกลัว",
    "ผลลัพธ์สุดท้าย",
]


def give(credits_n: int, free_used: bool = True, vid: str = VISITOR) -> None:
    app.SERVICE = billing.CreditService(billing.JsonStore(tempfile.mkdtemp(prefix="moon-cc10-")))
    with app.SERVICE.store.transaction() as data:
        v = app.SERVICE._visitor(data, vid)
        v["credits"] = credits_n
        v["freeUsed"] = free_used


def credits_of(vid: str = VISITOR) -> int:
    return app.SERVICE.balance(vid)["credits"]


class ParsingAndPositions(unittest.TestCase):
    def test_parse_card_count_tarot_accepts_10_and_rejects_gaps(self):
        self.assertEqual(app.parse_card_count({"cardCount": 10}, "tarot"), 10)
        self.assertEqual(app.parse_card_count({"cardCount": "10"}, "tarot"), 10)
        for bad in (6, 7, 8, 9, 11, 13):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    app.parse_card_count({"cardCount": bad}, "tarot")

    def test_parse_card_count_oracle_rejects_10(self):
        with self.assertRaises(ValueError):
            app.parse_card_count({"cardCount": 10}, "oracle")

    def test_parse_own_cards_accepts_10_and_attaches_positions(self):
        cards = tarot.parse_own_cards(OWN10)
        self.assertEqual(len(cards), 10)
        self.assertEqual([c["positionNum"] for c in cards], list(range(1, 11)))
        self.assertEqual([c["positionTh"] for c in cards], EXPECTED_TH_POSITIONS)
        for c in cards:
            self.assertTrue(c.get("positionEn"))

    def test_parse_own_cards_rejects_invalid_counts_and_duplicates(self):
        for bad_n in (6, 7, 8, 9, 11):
            raw = [{"id": c["id"], "reversed": False} for c in tarot.DECK[:bad_n]]
            with self.subTest(bad_n=bad_n):
                with self.assertRaises(ValueError):
                    tarot.parse_own_cards(raw)
        with self.assertRaises(ValueError):
            tarot.parse_own_cards(OWN10[:9] + [OWN10[0]])

    def test_draw_10_attaches_exact_positions(self):
        cards = tarot.draw(10)
        self.assertEqual(len(cards), 10)
        self.assertEqual(len({c["id"] for c in cards}), 10)
        self.assertEqual([c["positionNum"] for c in cards], list(range(1, 11)))
        self.assertEqual([c["positionTh"] for c in cards], EXPECTED_TH_POSITIONS)


class BillingAndGating(unittest.TestCase):
    def setUp(self):
        self.old = app.SERVICE

    def tearDown(self):
        app.SERVICE = self.old

    def test_reading_cost_is_15_for_celtic_and_20_for_twelve(self):
        self.assertEqual(billing.CELTIC_COST, 15)
        self.assertEqual(app.CELTIC_COST, 15)
        self.assertEqual(app.reading_cost(10), 15)
        self.assertEqual(app.reading_cost(12), 20)
        for n in (1, 2, 3, 4, 5):
            self.assertEqual(app.reading_cost(n), 1)

    def test_random_10_takes_15_credits_and_unlocks_premium(self):
        give(25)
        with mock.patch.object(app, "llm_generate", return_value=("AI celtic reading", {})) as llm:
            r = app.paid_reading({**BASE, "cardCount": 10}, VISITOR)
        self.assertEqual(credits_of(), 10)
        self.assertEqual(r["charge"], {"kind": "paid", "charged": True, "cost": 15})
        self.assertTrue(r["premiumUnlocked"])
        self.assertEqual(len(r["tarot"]["cards"]), 10)
        self.assertEqual(len(llm.call_args.kwargs["cards"]), 10)
        self.assertIn("Celtic Cross", r["tarot"]["headingTh"])

    def test_own_10_takes_15_credits(self):
        give(15)
        with mock.patch.object(app, "llm_generate", return_value=("AI own celtic", {})) as llm:
            r = app.paid_reading({**BASE, "cards": OWN10}, VISITOR, own=True)
        self.assertEqual(credits_of(), 0)
        self.assertEqual(r["mode"], "own")
        self.assertEqual(r["charge"]["cost"], 15)
        self.assertEqual(len(r["tarot"]["cards"]), 10)
        self.assertEqual(len(llm.call_args.kwargs["cards"]), 10)
        self.assertTrue(llm.call_args.kwargs["own"])

    def test_insufficient_credits_blocks_without_partial_charge(self):
        for have in (0, 1, 14):
            give(have, free_used=True)
            with mock.patch.object(app, "llm_generate", return_value=("AI", {})) as llm:
                with self.assertRaises(billing.PaymentError) as ctx:
                    app.paid_reading({**BASE, "cardCount": 10}, VISITOR)
            self.assertEqual((ctx.exception.status, ctx.exception.code), (402, "not_enough_credits"))
            llm.assert_not_called()
            self.assertEqual(credits_of(), have)

    def test_free_preview_never_pays_for_celtic_cross(self):
        give(0, free_used=False)
        with mock.patch.object(app, "llm_generate", return_value=("AI", {})) as llm:
            with self.assertRaises(billing.PaymentError):
                app.paid_reading({**BASE, "cardCount": 10}, VISITOR)
            with self.assertRaises(billing.PaymentError):
                app.paid_reading({**BASE, "cards": OWN10}, VISITOR, own=True)
        llm.assert_not_called()
        self.assertTrue(app.SERVICE.balance(VISITOR)["freeAvailable"])

    def test_fifteen_credits_is_enough_for_celtic_but_not_for_twelve(self):
        give(15)
        with mock.patch.object(app, "llm_generate", return_value=("AI", {})):
            r = app.paid_reading({**BASE, "cardCount": 10}, VISITOR)
            self.assertEqual(r["charge"]["cost"], 15)
            self.assertEqual(credits_of(), 0)
            give(15)
            with self.assertRaises(billing.PaymentError):
                app.paid_reading({**BASE, "cardCount": 12}, VISITOR)
            self.assertEqual(credits_of(), 15)

    def test_ai_failure_refunds_all_15(self):
        give(15)
        with mock.patch.object(app, "llm_generate", return_value=None):
            r = app.paid_reading({**BASE, "cardCount": 10}, VISITOR)
        self.assertEqual(r["source"], "template")
        self.assertEqual(credits_of(), 15)
        self.assertFalse(r["charge"]["charged"])


class PromptAndFallback(unittest.TestCase):
    def test_celtic_prompt_has_all_10_positions_and_unnamed_rule(self):
        cards = tarot.draw(10)
        own_cards = tarot.parse_own_cards(OWN10)
        for lang in ("th", "en"):
            for own, cset in ((False, cards), (True, own_cards)):
                with self.subTest(lang=lang, own=own):
                    system, user = app.build_deep_prompt("น้ำเพชร", "", "งานนี้จะไปทางไหน", lang, cset, own=own)
                    self.assertIn(app.UNNAMED_RULE_EN, system)
                    self.assertIn(app.UNNAMED_RULE_TH, system)
                    self.assertIn("Forbidden in the reading text", user)
                    self.assertIn("Celtic Cross", user)
                    self.assertIn("แกนไม้กางเขน", user)
                    self.assertIn("เสาค้ำด้านขวา", user)
                    for pos_th in EXPECTED_TH_POSITIONS:
                        self.assertIn(pos_th, user)
                    if own:
                        self.assertIn("own physical", user)
                    else:
                        self.assertNotIn("own physical", user)

    def test_llm_generate_uses_deep_model_and_tokens_for_10_cards(self):
        cards = tarot.draw(10)
        seen = {}

        def fake_urlopen(req, timeout=None):
            seen["body"] = json.loads(req.data.decode("utf-8"))
            seen["timeout"] = timeout
            payload = {"choices": [{"finish_reason": "stop", "message": {"content": "x" * 700}}]}
            resp = io.BytesIO(json.dumps(payload).encode("utf-8"))
            resp.__enter__ = lambda s=resp: s
            resp.__exit__ = lambda *a: False
            return resp

        env = {"OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "small-model", "OPENAI_MODEL_DEEP": "deep-model"}
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
                out = app.llm_generate("น้ำเพชร", "", "งานนี้จะไปทางไหน", "th", cards=cards)
        self.assertIsNotNone(out)
        self.assertEqual(seen["body"]["model"], "deep-model")
        self.assertEqual(seen["body"]["max_tokens"], app.deep_max_tokens())
        self.assertIn("Celtic Cross", seen["body"]["messages"][1]["content"])

    def test_fallback_reading_10_cards_keeps_advice_and_no_card_names(self):
        cards = tarot.draw(10)
        for lang in ("th", "en"):
            text = tarot.fallback_reading("น้ำเพชร", "จะได้งานไหม", "", "", cards, lang)
            self.assertIn("คำแนะนำ" if lang == "th" else "Advice", text)
            for c in cards:
                self.assertNotIn(c["nameEn"], text)


class DeckEndpointAndStaticUi(unittest.TestCase):
    def setUp(self):
        self.old = app.SERVICE
        app.SERVICE = billing.CreditService(billing.JsonStore(tempfile.mkdtemp(prefix="moon-cc-http-")))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        app.SERVICE = self.old

    def test_deck_endpoint_exposes_celtic_metadata(self):
        with urllib.request.urlopen(self.base + "/api/deck") as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["celtic"], 10)
        self.assertEqual(data["deep"], 12)
        self.assertEqual(data["deepCost"], 20)
        self.assertEqual(data["celticCost"], 15)
        self.assertEqual(len(data["celticPositions"]), 10)
        self.assertEqual([p["th"] for p in data["celticPositions"]], EXPECTED_TH_POSITIONS)

    def test_static_ui_has_celtic_cross_controls_and_layout(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertNotIn('data-count="10"', html)
        self.assertIn('data-choice="celtic"', html)
        self.assertIn('id="mode-celtic"', html)
        self.assertIn('<small data-i18n="deckCelticSub">วางไพ่ 10 ใบ · 15 คำถาม</small>', html)
        self.assertIn('deckCelticSub: "10-card spread · 15 questions"', js)
        self.assertIn('choice === "celtic"', js)
        self.assertIn("is-celtic-mode", css)
        self.assertLess(html.index('id="deck-oracle"'), html.index('id="mode-celtic"'))
        self.assertIn('id="celtic-detail"', html)
        self.assertIn("Celtic Cross 10 ใบ (คำตอบยาว) · ใช้ 15 คำถาม", js)
        self.assertIn("Celtic Cross 10 cards (long answer) · uses 15 questions", js)
        self.assertIn("อ่านเชิงลึก (คำตอบยาว) · ใช้ 20 คำถาม", js)
        self.assertNotIn("Celtic Cross 10 ใบ (คำตอบยาว) · ใช้ 20 คำถาม", js)
        self.assertIn('row.classList.toggle("is-celtic", isCeltic)', js)
        self.assertIn(".tarot-row.is-celtic", css)
        self.assertIn(".cc-pos-2", css)


if __name__ == "__main__":
    unittest.main()
