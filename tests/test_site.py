"""Pricing display consistency, page positioning/layout, and admin contact options."""

import os
import re
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app  # noqa: E402
import credits as billing  # noqa: E402

HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

class PricingConsistency(unittest.TestCase):
    def test_every_number_fits_the_total(self):
        pkgs = billing.current_packages()
        self.assertEqual([p["price"] for p in pkgs], [15, 30, 45, 60, 75, 90, 105, 120, 135, 150, 215])
        for price, p in {x["price"]: x for x in pkgs}.items():
            self.assertEqual(p["baseQuestions"] + p["bonus"], p["questions"], price)
            self.assertEqual(Decimal(p["perQuestion"]), (Decimal(price) / p["questions"]).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP"))
        best = next(x for x in pkgs if x["price"] == 150)
        self.assertTrue(best["bestValue"])
        self.assertEqual(best["questions"], 20)

    def test_credits_granted_equal_total(self):
        for p in billing.current_packages():
            svc = billing.CreditService(billing.JsonStore(Path(self.tmp) / f"{p['price']}.json"))
            order = svc.create_order("v" * 32, p["price"])
            self.assertEqual(order["questions"], p["questions"])
            svc.approve(order["code"])
            self.assertEqual(svc.balance("v" * 32)["credits"], p["questions"], p["price"])

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()

    def test_page_copy_has_no_conflicting_numbers(self):
        # No "value ฿225"/strike-through prices, no "X questions + Y free" headline.
        for gone in ("worthPay", "dict.worth(", "<s>", "bonusFree", "bestGet", "฿225", "225"):
            self.assertNotIn(gone, JS, gone)
        self.assertIn("`${pkg.price} บาท ได้ ${pkg.questions} คำถาม`", JS)
        self.assertIn("ถูกลง ${pct}%", JS)
        self.assertIn("HOT PICK · แนะนำ", JS)
        self.assertIn('valueTag: "คุ้มที่สุด"', JS)
        self.assertIn('valueTag: "Best value"', JS)
        self.assertNotIn("BEST VALUE", JS)
        self.assertNotIn("promoEnds", JS)
        self.assertNotIn("promo-ends", HTML)
        self.assertNotIn("โปรถึง", HTML)
        self.assertNotIn("ราคาใหม่", HTML)
        self.assertNotIn("ราคาใหม่", JS)
        self.assertNotIn("moon-price-notice", JS)
        self.assertNotIn("return-notice", HTML)
        self.assertNotIn("price-banner", HTML)
        self.assertIn('data-i18n="pricingEyebrow">แพ็กเกจคำถาม · พร้อมเพย์<', HTML)
        self.assertIn('data-i18n="pricingTitle">ซื้อคำถาม ถามได้มากขึ้น<', HTML)
        for gone in (
            "คำถามละ 15 บาท ยิ่งเติมมาก ยิ่งได้คำถามโบนัสฟรี",
            "คำถามละ 15 บาท ยิ่งซื้อแพ็กเกจใหญ่ ยิ่งได้คำถามโบนัสฟรี",
            "ตอนนี้ถามจันทร์ปรับราคากลับมาเหมือนเดิมแล้ว ขอบคุณสำหรับเสียงตอบรับที่ดีในช่วง Special Sale 3 วัน",
            "15 THB a question. Bigger top-ups include free bonus questions.",
            "15 THB a question. Larger Question Packages include free bonus questions.",
            "Prices are back to the way they were. Thank you for the kind feedback during the 3-day Special Sale.",
            "pricingLede",
            "pricingNote",
            "pricing-lede",
            "pricing-note",
        ):
            self.assertNotIn(gone, HTML, gone)
            self.assertNotIn(gone, JS, gone)
        self.assertIn("เริ่มต้น 15 บาท ได้ 1 คำถาม", HTML)
        # Rendered badge text uses the live package totals.
        p = next(x for x in billing.current_packages() if x["bestValue"])
        badge = f"{p['price']} บาท ได้ {p['questions']} คำถาม"
        self.assertEqual(badge, "150 บาท ได้ 20 คำถาม")
        self.assertIn("พอดีบทอ่าน 12 ใบ", JS)


class PageLayout(unittest.TestCase):
    def test_tarot_first_positioning_everywhere(self):
        title = re.search(r"<title>(.*?)</title>", HTML).group(1)
        self.assertIn("ไพ่ทาโรต์", title)
        desc = re.search(r'<meta name="description" content="([^"]+)"', HTML).group(1)
        og_desc = re.search(r'<meta property="og:description" content="([^"]+)"', HTML).group(1)
        for d in (desc, og_desc):  # SEO: real Thai search terms
            for term in ("ดูดวงไพ่ทาโรต์", "ใช่ไม่ใช่", "ไพ่ทาโรต์ความรัก", "ออนไลน์"):
                self.assertIn(term, d)
        self.assertIn("ไพ่ทาโรต์", re.search(r'<meta property="og:title" content="([^"]+)"', HTML).group(1))
        self.assertNotIn('data-i18n="heroLede"', HTML)
        self.assertNotIn("พิมพ์คำถาม เลือกไพ่ 1–5 ใบ ตอบตรง ๆ พร้อมเหตุผลและคำแนะนำ", HTML)
        self.assertIn('data-i18n="faqTitle">คำถามที่พบบ่อย<', HTML)
        self.assertNotIn("faqIntro", HTML)
        self.assertNotIn("faq-intro", HTML)
        self.assertNotIn("faqIntro", JS)
        self.assertIn("ไพ่ยิปซี", HTML)
        self.assertIn("สำรับเดียวกันทั้ง 78 ใบ", HTML)
        self.assertGreater(HTML.index('id="faq"'), HTML.index('id="oracle"'))
        self.assertNotIn("อ่านดวง · ราศี · นักษัตร · เลขศาสตร์", HTML)

    def test_ad_after_form_and_gate_before_form(self):
        form = HTML.index('id="reading-form"')
        self.assertEqual(HTML.count('class="ad-slot'), 1)
        self.assertGreater(HTML.index('class="ad-slot'), HTML.index('id="pricing"'))
        self.assertGreater(HTML.index('class="ad-slot'), form)
        gate, fields = HTML.index('id="login-gate"'), HTML.index('id="form-fields"')
        self.assertTrue(form < gate < fields)
        self.assertIn('id="form-fields" disabled', HTML)  # locked until we know you're logged in
        self.assertIn(">สมัครฟรี รับคำถามแรกฟรี 1 ข้อ<", HTML)


class Contacts(unittest.TestCase):
    def env(self, **kw):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("CONTACT_")}
        clean.update(kw)
        return mock.patch.dict(os.environ, clean, clear=True)

    def test_default_is_existing_line_only(self):
        with self.env():
            self.assertEqual(app.contacts_payload(),
                             [{"kind": "line", "label": "LINE", "value": "LINE",
                               "url": "https://lin.ee/7wRcH8V"}])

    def test_only_configured_channels_show(self):
        with self.env(CONTACT_TIKTOK="@moon.tok", CONTACT_EMAIL="help@example.com", CONTACT_IG="bad value!"):
            got = {c["kind"]: c for c in app.contacts_payload()}
        self.assertEqual(set(got), {"line", "tiktok", "email"})
        self.assertEqual(got["tiktok"]["url"], "https://www.tiktok.com/@moon.tok")
        self.assertEqual(got["email"]["url"], "mailto:help@example.com")
        with self.env(CONTACT_LINE=""):
            self.assertEqual(app.contacts_payload(), [])
        with self.env(CONTACT_LINE="javascript:alert(1)"):
            self.assertEqual(app.contacts_payload(), [])
        with self.env(CONTACT_LINE="https://lin.ee/7wRcH8V"):
            self.assertEqual(app.contacts_payload()[0]["url"], "https://lin.ee/7wRcH8V")
        with self.env(CONTACT_LINE="https://line.me/R/ti/p/@otheroa"):
            got = app.contacts_payload()[0]
            self.assertEqual(got["url"], "https://line.me/R/ti/p/@otheroa")
            self.assertEqual(got["value"], "LINE")
        with self.env(CONTACT_LINE="@otheroa"):
            self.assertEqual(app.contacts_payload(),
                             [{"kind": "line", "label": "LINE", "value": "LINE",
                               "url": "https://line.me/R/ti/p/@otheroa"}])
        with self.env(CONTACT_LINE="https://evil.example/line"):
            self.assertEqual(app.contacts_payload(), [])

    def test_forgot_password_ui(self):
        self.assertIn('forgotLink: "ลืมรหัสผ่าน?"', JS)
        self.assertIn("ชื่อผู้ใช้", re.search(r'forgotHow: "([^"]+)"', JS).group(1))
        self.assertIn("contacts", JS)
        self.assertIn('c.kind === "line"', JS)
        self.assertNotIn("ivymoonask", JS)
        self.assertNotIn("389qkrpg", JS)
        self.assertNotIn("ivymoonask", HTML)
        self.assertNotIn("389qkrpg", HTML)
        self.assertIn('lineBtn: "ติดต่อทาง LINE"', JS)
        self.assertIn('lineBtn: "Contact via LINE"', JS)
        self.assertIn('adContact: "ติดต่อสอบถามรายละเอียดเพิ่มเติมได้ที่นี่"', JS)
        self.assertIn('adContact: "Contact us here for more details"', JS)
        self.assertIn('href="https://lin.ee/7wRcH8V"', HTML)
        self.assertIn(">ติดต่อสอบถามรายละเอียดเพิ่มเติมได้ที่นี่</a>", HTML)


if __name__ == "__main__":
    unittest.main()


class PayStepsWording(unittest.TestCase):
    """Slips are verified on the site; LINE is only a 'problem? contact us' fallback."""

    def test_steps_say_upload_not_line(self):
        index = (ROOT / "static" / "index.html").read_text()
        js = (ROOT / "static" / "app.js").read_text()
        for text in ("เลือกแพ็กเกจ แล้วสแกน QR พร้อมเพย์ด้วยแอปธนาคาร", "สแกนชำระผ่าน PromptPay QR และรับสิทธิ์ใช้งานอัตโนมัติทันที",
                     "คำถามจากแพ็กเกจเข้าบัญชีของคุณทันทีหลังชำระผ่าน"):
            self.assertIn(text, index)
            self.assertIn(text, js)
        self.assertIn("Scan to pay with PromptPay QR and receive access automatically.", js)

    def test_no_send_slip_via_line_anywhere(self):
        files = [ROOT / "static" / n for n in ("index.html", "app.js", "admin.html")] + [ROOT / "slips.py", ROOT / "app.py"]
        bad = re.compile(r"ส่งสลิป|send (the |your )?slip|slip on LINE|LINE slip", re.I)
        for f in files:
            self.assertEqual(bad.findall(f.read_text()), [], f.name)

    def test_pay_modal_two_steps_no_line_instructions(self):
        js = (ROOT / "static" / "app.js").read_text()
        body = js[js.index("function renderPayModal"):js.index("function slipSectionHtml")]
        self.assertEqual(re.findall(r"<li>", body[body.index('<ol class="pay-steps">'):body.index("</ol>")]).__len__(), 2)
        self.assertNotIn("copy-code", js)
        self.assertNotIn("payStep3", js)
        self.assertNotIn("line-btn\" href=\"https://lin.ee/7wRcH8V\" target=\"_blank\" rel=\"noopener\">${escapeHtml(dict.payLine)}", body)
        for text in ("สแกน QR ด้วยแอปธนาคาร แล้วโอน", "สแกนชำระผ่าน PromptPay QR และรับสิทธิ์ใช้งานอัตโนมัติทันที",
                     "กำลังตรวจสอบเพิ่มเติม คำถามจะเข้าอัตโนมัติเมื่อผ่าน", 'payLine: "มีปัญหา? ติดต่อ LINE"',
                     "กรุณาชำระภายใน 30 นาที มิฉะนั้นออเดอร์จะถูกยกเลิกอัตโนมัติ",
                     "Please complete payment within 30 minutes, or the order will be cancelled automatically.",
                     "pay-expire-note"):
            self.assertIn(text, js)


class SingleSignInButton(unittest.TestCase):
    def test_hero_has_no_signup_button_when_logged_out(self):
        index = (ROOT / "static" / "index.html").read_text()
        self.assertIn('<p class="hero-offer" id="hero-offer" hidden>', index)
        self.assertNotIn("สมัครฟรี รับคำถามแรกฟรี 1 ข้อ</button>", index)
        js = (ROOT / "static" / "app.js").read_text()
        body = js[js.index("function renderOffer"):js.index("function renderBalance")]
        self.assertIn("const show = Boolean(state.account) && (credits > 0 || freeAvailable);", body)
        self.assertIn("btn.parentElement.hidden = !show;", body)
        self.assertNotIn("dict.heroOffer;", body)
