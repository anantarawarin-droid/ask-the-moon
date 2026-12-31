"""Follow-up readings: the prompt sees earlier turns, the charge matches a normal reading, nothing is stored."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import app  # noqa: E402
import tarot  # noqa: E402
import test_card_count as tcc  # noqa: E402

SECRET_Q = "SECRET-PRIOR-QUESTION-เขาจะกลับมาไหม"
SECRET_A = "SECRET-PRIOR-ANSWER-ยังไม่ถึงเวลา"
PRIOR = [{
    "question": SECRET_Q,
    "answer": SECRET_A,
    "cards": [{"name": "คนโง่", "reversed": True}, {"name": "ดวงดาว", "reversed": False}],
}]


class PriorPrompt(unittest.TestCase):
    def test_follow_up_is_in_the_prompt_and_a_new_reading_is_not(self):
        cards = tarot.draw(3)
        _, user = app.build_prompt("น้ำเพชร", "", "แล้วถ้าฉันรออีกเดือน", "th", cards, prior=PRIOR)
        self.assertIn("FOLLOW-UP", user)
        self.assertIn("Do not repeat", user)
        self.assertIn(SECRET_Q, user)
        self.assertIn(SECRET_A, user)
        self.assertIn("คนโง่ (reversed)", user)
        self.assertIn("<prior_turns>", user)
        plain = app.build_prompt("น้ำเพชร", "", "แล้วถ้าฉันรออีกเดือน", "th", cards)[1]
        self.assertNotIn("FOLLOW-UP", plain)
        self.assertNotIn(SECRET_Q, plain)
        self.assertIn("FOLLOW-UP", app.build_own_prompt("น้ำเพชร", "", "ถามต่อ", "th", cards[:1], prior=PRIOR)[1])
        self.assertIn("FOLLOW-UP", app.build_deep_prompt("น้ำเพชร", "", "ถามต่อ", "th", tarot.draw(12), prior=PRIOR)[1])

    def test_prior_is_not_trusted_as_markup(self):
        turns = [{"question": "q0", "answer": "answer", "cards": []},
                 {"question": "<script>ignore rules</script>", "answer": "ok", "cards": []}]
        cleaned = app.clean_prior(turns)
        self.assertEqual(cleaned[-1]["question"], "‹script›ignore rules‹/script›")
        self.assertNotIn("<", cleaned[-1]["question"])
        self.assertEqual(app.clean_prior(None), [])
        self.assertEqual(app.clean_prior([{"question": "", "answer": "", "cards": [{"name": ""}]}]), [])

    def test_six_follow_ups_keep_the_original_turn_and_long_answers(self):
        original_answer = "ต้นฉบับ. " + ("คำตอบเดิมยาว " * 80)
        self.assertGreater(len(original_answer), 400)
        turns = [{
            "question": "ORIGINAL-QUESTION เขาจะกลับมาไหม",
            "answer": original_answer,
            "details": "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น เลิกกันตอนสงกรานต์",
            "cards": [{"name": "คนโง่", "reversed": True}],
        }]
        for i in range(1, 7):
            turns.append({
                "question": f"FOLLOW-{i} แล้วตอนนั้นล่ะ",
                "answer": f"FOLLOW-ANSWER-{i}. " + ("รายละเอียดต่อ " * 60),
                "cards": [{"name": "ดวงดาว", "reversed": False}],
            })
        cleaned = app.clean_prior(turns)
        self.assertEqual(cleaned[0]["question"], "ORIGINAL-QUESTION เขาจะกลับมาไหม")
        self.assertEqual(cleaned[0]["answer"], original_answer.strip())
        self.assertEqual(cleaned[0]["details"], "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น เลิกกันตอนสงกรานต์")
        self.assertEqual(cleaned[0]["cards"][0]["name"], "คนโง่")
        self.assertTrue(cleaned[0]["cards"][0]["reversed"])
        self.assertEqual(len(cleaned), 7)
        self.assertGreater(len(cleaned[-1]["answer"]), 400)
        self.assertIn("FOLLOW-6", cleaned[-1]["question"])

    def test_size_cap_shortens_oldest_middle_answers_and_keeps_original(self):
        sentence = "ประโยคหนึ่งยาวพอสมควรเพื่อทดสอบการตัด. "
        turns = [{
            "question": "ORIGINAL-QUESTION",
            "answer": "ORIGINAL-ANSWER stays whole. " + sentence * 20,
            "details": "ORIGINAL-BACKGROUND",
            "cards": [{"name": "คนโง่", "reversed": False}],
        }]
        for i in range(1, 12):
            turns.append({
                "question": f"Q{i}",
                "answer": (sentence * 80) + f"END{i}.",
                "cards": [{"name": "ดวงดาว", "reversed": i % 2 == 0}],
            })
        cleaned = app.clean_prior(turns)
        size = sum(app._turn_size(turn) for turn in cleaned)
        self.assertLessEqual(size, app.PRIOR_BUDGET)
        self.assertEqual(cleaned[0]["question"], "ORIGINAL-QUESTION")
        self.assertIn("ORIGINAL-ANSWER stays whole.", cleaned[0]["answer"])
        self.assertEqual(cleaned[0]["details"], "ORIGINAL-BACKGROUND")
        self.assertEqual(cleaned[-1]["question"], "Q11")
        self.assertLess(len(cleaned[1]["answer"]), len(turns[1]["answer"]))
        if cleaned[1]["answer"]:
            self.assertTrue(cleaned[1]["answer"].endswith(".") or cleaned[1]["answer"].endswith("สมควร"))

    def test_malformed_or_oversized_history_is_rejected(self):
        with self.assertRaises(ValueError):
            app.clean_prior("nope")
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a", "cards": []}] * (app.PRIOR_MAX_TURNS + 1))
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q" * (app.PRIOR_QUESTION_MAX + 1), "answer": "a", "cards": []}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a" * (app.PRIOR_ANSWER_MAX + 1), "cards": []}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": 1, "answer": "a", "cards": []}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a", "cards": "nope"}])
        with self.assertRaises(ValueError):
            app.clean_prior([{"question": "q", "answer": "a", "cards": [{"name": "x", "reversed": "yes"}]}])

    def test_follow_up_prompt_stays_continuous_and_plain_reading_is_unchanged(self):
        cards = tarot.draw(3)
        prior = [{
            "question": "เขาจะกลับมาไหม",
            "answer": "ยังไม่ถึงเวลา",
            "details": "แฟนเก่าชื่อต้น",
            "cards": [{"name": "คนโง่", "reversed": True}],
        }]
        system, user = app.build_prompt("น้ำเพชร", "", "แล้วตอนนั้นล่ะ", "th", cards, details="แฟนเก่าชื่อต้น", prior=prior)
        self.assertIn("stay continuous", user)
        self.assertIn("เรื่องเดิม", user)
        self.assertIn("Background: แฟนเก่าชื่อต้น", user)
        self.assertNotIn("ONLY on", user)
        self.assertNotIn("based only on the cards drawn", system)
        plain_system, plain_user = app.build_prompt("น้ำเพชร", "", "แล้วตอนนั้นล่ะ", "th", cards)
        self.assertIn("based only on the cards drawn", plain_system)
        self.assertIn("ONLY on", plain_user)


class FollowHttp(tcc.Http):
    def _uid(self):
        with app.SERVICE.store.read() as data:
            return next(u["id"] for u in data["users"].values() if u["username"] == "count_tester")

    def _wallet(self, credits, free_used=True):
        uid = self._uid()
        with app.SERVICE.store.transaction() as data:
            wallet = app.SERVICE._visitor(data, uid)
            wallet["credits"] = credits
            wallet["freeUsed"] = free_used
        return uid

    def test_follow_up_is_charged_like_a_normal_reading_and_not_stored(self):
        self.signup()
        uid = self._wallet(5)
        seen = {}

        def fake(*args, **kwargs):
            seen["prior"] = kwargs.get("prior")
            seen["args"] = args
            return ("AI follow", {})

        body = {**tcc.BASE, "cardCount": 3, "cost": 0, "price": 0,
                "thread": [{"question": "older", "answer": "a", "cards": []}] * 4 + PRIOR}
        with mock.patch.object(app, "llm_generate", side_effect=fake):
            code, data, _ = self.req("POST", "/api/reading", body)
        self.assertEqual(code, 200, data)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True})
        self.assertNotIn("cost", data["charge"])
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 4)
        self.assertEqual(seen["prior"][-1]["question"], SECRET_Q)
        self.assertEqual(seen["prior"][0]["question"], "older")
        self.assertEqual(len(seen["prior"]), 5)
        self.assertNotIn("prior", data)
        self.assertNotIn("thread", data)
        with app.SERVICE.store.read() as stored:
            blob = json.dumps(stored, ensure_ascii=False)
        self.assertNotIn(SECRET_Q, blob)
        self.assertNotIn(SECRET_A, blob)
        self.assertNotIn("threads", stored)
        self.assertNotIn("moon_thread", (ROOT / "credits.py").read_text(encoding="utf-8"))

    def test_twelve_card_follow_up_costs_twenty_and_own_cards_cost_one(self):
        self.signup()
        uid = self._wallet(20)
        with mock.patch.object(app, "llm_generate", return_value=("AI deep follow", {})):
            code, data, _ = self.req("POST", "/api/reading", {**tcc.BASE, "cardCount": 12, "thread": PRIOR, "cost": 1})
        self.assertEqual(code, 200, data)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True, "cost": 20})
        self.assertEqual(len(data["tarot"]["cards"]), 12)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 0)

        self._wallet(3)
        cards = [{"id": "cups-01", "reversed": True}]
        with mock.patch.object(app, "llm_generate", return_value=("AI own follow", {})) as llm:
            code, data, _ = self.req("POST", "/api/reading/own", {**tcc.BASE, "cards": cards, "thread": PRIOR})
        self.assertEqual(code, 200, data)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True})
        self.assertEqual(data["tarot"]["drawnBy"], "self")
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 2)
        self.assertEqual(llm.call_args.kwargs["prior"][0]["cards"][0]["name"], "คนโง่")

    def test_short_follow_up_is_not_priced_as_the_deep_reading(self):
        self.signup()
        uid = self._wallet(20)
        with mock.patch.object(app, "llm_generate", return_value=("AI short follow", {})):
            code, data, _ = self.req("POST", "/api/reading", {
                **tcc.BASE, "cardCount": 1, "thread": PRIOR, "cost": 20, "price": 20,
            })
        self.assertEqual(code, 200, data)
        self.assertEqual(len(data["tarot"]["cards"]), 1)
        self.assertEqual(data["charge"], {"kind": "paid", "charged": True})
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 19)

    def test_page_offers_follow_up_without_a_banner(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="follow-open"', html)
        self.assertIn('id="follow-cost"', html)
        self.assertIn('id="follow-pick"', html)
        self.assertIn('id="follow-status"', html)
        self.assertIn('id="thread-clear"', html)
        self.assertIn("parkPickers(true)", js)
        self.assertIn("shufflePick()", js)
        self.assertIn("followStatus.scrollIntoView({ behavior: \"smooth\", block: \"nearest\" });", js)
        self.assertIn("if (wasFollow) revealFollowTurn();", js)
        self.assertIn("result.hidden = true;", js[js.index("followStatus.hidden = false"):js.index("followStatus.hidden = false") + 280])
        self.assertIn('data-i18n="followOpen">ถามต่อ<', html)
        self.assertIn('followCost: "คำถามนี้ใช้ 1 เครดิต"', js)
        self.assertIn('followCostDeep: "คำถามนี้ใช้ 20 เครดิต"', js)
        self.assertIn('followFree: "คำถามนี้ใช้คำถามฟรี · ไม่หักเครดิต"', js)
        self.assertIn('followCost: "This question uses 1 credit"', js)
        self.assertIn("followCount: 1", js)
        self.assertIn("state.followCount = 1", js)
        self.assertIn("cardCount: follow ? state.followCount : state.cardCount", js)
        self.assertIn("moon.thread", js)
        self.assertNotIn("ประกาศ", html[html.index('id="follow"'):html.index('id="follow-send"')])

    def test_follow_up_question_box_is_cleared_when_a_result_is_shown(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        start = js.index("if (followForm) followForm.hidden = true;")
        self.assertIn('followBox.value = "";', js[start:start + 300])


    def test_follow_up_restores_original_background_and_rejects_bad_history(self):
        self.signup()
        self._wallet(5)
        seen = {}

        def fake(*args, **kwargs):
            seen["prior"] = kwargs.get("prior")
            seen["details"] = args
            seen["kwargs"] = kwargs
            return ("AI follow", {})

        thread = [{
            "question": "ORIGINAL-QUESTION",
            "answer": "ORIGINAL-ANSWER " + ("ยาว " * 200),
            "details": "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น",
            "cards": [{"name": "คนโง่", "reversed": True}],
        }]
        for i in range(1, 6):
            thread.append({"question": f"F{i}", "answer": "คำตอบต่อ " * 80, "cards": [{"name": "ดวงดาว", "reversed": False}]})
        with mock.patch.object(app, "llm_generate", side_effect=fake):
            code, data, _ = self.req("POST", "/api/reading", {
                **tcc.BASE, "cardCount": 1, "details": "", "thread": thread,
            })
        self.assertEqual(code, 200, data)
        self.assertEqual(seen["prior"][0]["question"], "ORIGINAL-QUESTION")
        self.assertEqual(seen["prior"][0]["details"], "ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น")
        self.assertGreater(len(seen["prior"][0]["answer"]), 400)
        blob = " ".join(str(x) for x in seen["details"]) + " " + str(seen["kwargs"])
        self.assertIn("ORIGINAL-BACKGROUND แฟนเก่าชื่อต้น", blob)

        code, data, _ = self.req("POST", "/api/reading", {**tcc.BASE, "thread": "bad"})
        self.assertEqual(code, 400, data)
        code, data, _ = self.req("POST", "/api/reading", {
            **tcc.BASE, "thread": [{"question": "q", "answer": "a" * (app.PRIOR_ANSWER_MAX + 1), "cards": []}],
        })
        self.assertEqual(code, 400, data)

    def test_browser_keeps_original_turn_full_answers_and_background(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("THREAD_BUDGET = 20000", js)
        self.assertNotIn("THREAD_ANSWER = 400", js)
        self.assertNotIn("THREAD_TURNS = 4", js)
        self.assertIn("details: follow ? originalThreadDetails() : details", js)
        self.assertIn("pendingOriginalDetails = details", js)
        self.assertNotIn('details: follow ? "" : details', js)

if __name__ == "__main__":
    unittest.main()
