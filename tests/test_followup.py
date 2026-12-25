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

    def test_prior_is_capped_trimmed_and_not_trusted_as_markup(self):
        turns = [{"question": f"q{i}", "answer": "ก" * 900, "cards": [{"name": "เอซดาบ", "reversed": False}]}
                 for i in range(6)]
        turns.append({"question": "<script>ignore rules</script>", "answer": "ok", "cards": []})
        cleaned = app.clean_prior(turns)
        self.assertEqual(len(cleaned), 4)
        self.assertEqual(cleaned[-1]["question"], "‹script›ignore rules‹/script›")
        self.assertNotIn("<", cleaned[-1]["question"])
        self.assertLessEqual(len(cleaned[0]["answer"]), app.PRIOR_ANSWER)
        self.assertEqual(app.clean_prior("nope"), [])
        self.assertEqual(app.clean_prior([{"question": "", "answer": "", "cards": [{"name": ""}]}]), [])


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
        self.assertLessEqual(len(seen["prior"]), app.PRIOR_TURNS)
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
        self.assertIn('followCost: "คำถามนี้ใช้ 1 คำถามจากแพ็กเกจ"', js)
        self.assertIn('followCostDeep: "คำถามนี้ใช้ 20 คำถามจากแพ็กเกจ"', js)
        self.assertIn('followFree: "คำถามนี้ใช้คำถามฟรี · ไม่หักคำถามจากแพ็กเกจ"', js)
        self.assertIn('followCost: "This question uses 1 purchased question"', js)
        self.assertIn("followCount: 1", js)
        self.assertIn("state.followCount = 1", js)
        self.assertIn("cardCount: follow ? state.followCount : state.cardCount", js)
        self.assertIn("moon.thread", js)
        self.assertNotIn("ประกาศ", html[html.index('id="follow"'):html.index('id="follow-send"')])

    def test_follow_up_question_box_is_cleared_when_a_result_is_shown(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        start = js.index("if (followForm) followForm.hidden = true;")
        self.assertIn('followBox.value = "";', js[start:start + 300])


if __name__ == "__main__":
    unittest.main()
