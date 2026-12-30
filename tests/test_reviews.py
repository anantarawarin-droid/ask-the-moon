"""Review-for-credit: eligibility, one grant, and admin approval."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app  # noqa: E402
import credits as billing  # noqa: E402
import test_credits as tc  # noqa: E402

URL = "https://www.instagram.com/p/foolmoon-review"
ADMIN = {"X-Admin-Token": "test-secret-token"}
JS = (Path(__file__).resolve().parents[1] / "static" / "app.js").read_text(encoding="utf-8")
HTML = (Path(__file__).resolve().parents[1] / "static" / "index.html").read_text(encoding="utf-8")


class ReviewRulesOnThePage(unittest.TestCase):
    def test_owner_rules_are_shown_and_no_owner_contact_is_added(self):
        for line in (
            "ต้องมีบัญชีในเว็บและเคยเปิดไพ่จริงอย่างน้อย 1 ครั้ง",
            "โพสต์หรือสตอรี่บนโซเชียลไหนก็ได้ แต่ต้องตั้งเป็นสาธารณะ",
            "ในโพสต์ต้องมีลิงก์ foolmoon.lol",
            "ถ้าเป็นสตอรี่ให้ส่งตอนที่ยังไม่หมด 24 ชม.",
            "แอดมินจะตรวจและเติม 3 เครดิตให้ภายใน 24 ชม.",
            "รีวิวรับ 3 เครดิต",
            "รับได้บัญชีละ 1 ครั้ง",
        ):
            self.assertIn(line, JS, line)
        self.assertIn('id="review-open"', HTML)
        self.assertIn('id="review-modal"', HTML)
        hero_links = HTML[HTML.index('class="hero-links"'):HTML.index("</p>", HTML.index('class="hero-links"'))]
        self.assertNotIn('id="review-open"', hero_links)  # moved to the footer
        footer = HTML[HTML.index("<footer>"):HTML.index("</footer>")]
        self.assertIn('id="review-open"', footer)
        pricing = HTML[HTML.index('id="pricing"'):HTML.index('id="faq"')]
        self.assertNotIn("review-open", pricing)
        self.assertNotIn("review-entry", HTML)
        self.assertNotIn("ivymoonask", JS[JS.index("reviewRules"):JS.index("reviewUrlPh")])
        self.assertNotIn("389qkrpg", JS[JS.index("reviewRules"):JS.index("reviewUrlPh")])


class ReviewHttp(tc.Http):
    def auth(self, visitor, username):
        self.signup(visitor, username)
        return {"X-Visitor-Id": visitor, "Cookie": self.sessions[visitor].split(";")[0]}

    def test_login_reading_url_and_three_credits(self):
        code, data, _ = self.raw("POST", "/api/review", {"url": URL}, {})
        self.assertEqual((code, data["code"]), (401, "login_required"))

        headers = self.auth("r" * 32, "reviewer1")
        code, data, _ = self.raw("POST", "/api/review", {"url": URL}, headers)
        self.assertEqual((code, data["code"]), (403, "no_reading"))
        self.assertFalse(self.raw("GET", "/api/review", None, headers)[1]["hasReading"])

        uid = app.SERVICE.find_user("reviewer1")["id"]
        before = app.SERVICE.balance(uid)["credits"]
        app.SERVICE.note_reading_completed(uid)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], before)
        self.assertTrue(app.SERVICE.has_completed_reading(uid))

        for bad in ("javascript:alert(1)", "ftp://files.example/a", "http://localhost/post", "not a url", ""):
            code, data, _ = self.raw("POST", "/api/review", {"url": bad}, headers)
            self.assertEqual(code, 400, bad)
            self.assertEqual(data["code"], "bad_url", bad)

        code, data, _ = self.raw("POST", "/api/review", {"url": "  " + URL + "  "}, headers)
        self.assertEqual(code, 200, data)
        self.assertEqual(data["submission"]["status"], "pending")
        self.assertEqual(data["submission"]["url"], URL)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], before)

        code, data, _ = self.raw("POST", "/api/review", {"url": URL}, headers)
        self.assertEqual((code, data["code"]), (409, "already_pending"))
        state = self.raw("GET", "/api/review", None, headers)[1]
        self.assertEqual(state["submission"]["status"], "pending")
        self.assertFalse(state["eligible"])

        code, listed, _ = self.raw("GET", "/api/admin/reviews?status=pending", None, ADMIN)
        self.assertEqual(code, 200)
        mine = next(r for r in listed["reviews"] if r["url"] == URL)
        self.assertEqual(mine["username"], "reviewer1")
        self.assertNotIn("ivymoonask", str(listed))
        self.assertNotIn("389qkrpg", str(listed))
        self.assertEqual(self.raw("GET", "/api/admin/reviews", None, {})[0], 401)

        code, approved, _ = self.raw("POST", f"/api/admin/reviews/{mine['id']}/approve", {}, ADMIN)
        self.assertEqual(code, 200, approved)
        self.assertFalse(approved["alreadyApproved"])
        self.assertEqual(billing.REVIEW_REWARD, 3)
        self.assertEqual(approved["credits"], before + 3)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], before + 3)
        self.assertTrue(app.SERVICE.balance(uid)["freeAvailable"])

        again = self.raw("POST", f"/api/admin/reviews/{mine['id']}/approve", {}, ADMIN)[1]
        self.assertTrue(again["alreadyApproved"])
        self.assertEqual(again["credits"], before + 3)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], before + 3)
        code, data, _ = self.raw("POST", "/api/review", {"url": URL}, headers)
        self.assertEqual((code, data["code"]), (409, "already_approved"))

    def test_reject_allows_another_link_and_free_reading_counts(self):
        headers = self.auth("s" * 32, "reviewer2")
        uid = app.SERVICE.find_user("reviewer2")["id"]
        with app.SERVICE.store.transaction() as data:
            app.SERVICE._visitor(data, uid)["freeUsed"] = True
        self.assertTrue(app.SERVICE.has_completed_reading(uid))
        first = self.raw("POST", "/api/review", {"url": "https://x.com/moon/status/1"}, headers)[1]["submission"]
        rejected = self.raw("POST", f"/api/admin/reviews/{first['id']}/reject", {}, ADMIN)[1]
        self.assertEqual(rejected["review"]["status"], "rejected")
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 0)
        second = self.raw("POST", "/api/review", {"url": "https://x.com/moon/status/2"}, headers)
        self.assertEqual(second[0], 200, second[1])
        self.assertEqual(second[1]["submission"]["status"], "pending")
        code, _, _ = self.raw("POST", f"/api/admin/reviews/{first['id']}/approve", {}, ADMIN)
        self.assertEqual(code, 409)

    def test_a_finished_reading_marks_the_account(self):
        headers = self.auth("t" * 32, "reviewer3")
        uid = app.SERVICE.find_user("reviewer3")["id"]
        self.assertFalse(app.SERVICE.has_completed_reading(uid))
        code, data, _ = self.raw("POST", "/api/reading",
                                 {"name": "A", "topic": "love", "lang": "th"}, headers)
        self.assertEqual(code, 200, data)
        self.assertTrue(app.SERVICE.has_completed_reading(uid))
