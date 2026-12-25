"""Omise PromptPay charge creation, webhook verification, and idempotency."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app  # noqa: E402
import omise  # noqa: E402
import test_credits as tc  # noqa: E402

VISITOR = tc.VISITOR
OMISE_ENV = {"OMISE_SECRET_KEY": "skey_test_moon"}
QR = "https://api.omise.co/charges/chrg_test_abc123/documents/docu_test_1/downloads/ABC"


def pending_charge(code, amount=15, charge_id="chrg_test_abc123"):
    return {
        "object": "charge",
        "id": charge_id,
        "amount": amount * 100,
        "currency": "thb",
        "status": "pending",
        "paid": False,
        "metadata": {"order_code": code},
        "source": {"type": "promptpay", "scannable_code": {"image": {"download_uri": QR}}},
    }


def paid_charge(code, amount=15, charge_id="chrg_test_abc123"):
    charge = pending_charge(code, amount, charge_id)
    charge.update(status="successful", paid=True)
    return charge


class OmiseHttp(tc.Http):
    def setUp(self):
        super().setUp()
        self.env2 = mock.patch.dict(os.environ, OMISE_ENV)
        self.env2.start()

    def tearDown(self):
        self.env2.stop()
        super().tearDown()

    def credits(self, visitor=VISITOR):
        _, data = self.req("GET", "/api/balance", headers={"X-Visitor-Id": visitor})
        return data["credits"]

    def test_packages_flag_omise_and_hides_slip_until_key_is_set(self):
        _, data = self.req("GET", "/api/packages")
        self.assertTrue(data["omiseEnabled"])
        self.assertTrue(data["paymentEnabled"])
        self.assertFalse(data["slipEnabled"])
        with mock.patch.dict(os.environ, {"OMISE_SECRET_KEY": ""}):
            _, data = self.req("GET", "/api/packages")
            self.assertFalse(data["omiseEnabled"])
            self.assertTrue(data["paymentEnabled"])  # SlipOK / PromptPay path stays available

    def test_create_promptpay_returns_qr(self):
        created = {}

        def fake_create(amount, code):
            created["amount"] = amount
            created["code"] = code
            return pending_charge(code, amount)

        with mock.patch.object(omise, "create_promptpay_charge", side_effect=fake_create):
            status, data = self.req("POST", "/api/omise/promptpay", {"amount": 15}, {"X-Visitor-Id": VISITOR})
        self.assertEqual(status, 200, data)
        self.assertEqual(created["amount"], 15)
        self.assertEqual(data["omise"]["qrImageUrl"], QR)
        self.assertEqual(data["omise"]["chargeId"], "chrg_test_abc123")
        self.assertEqual(data["order"]["price"], 15)
        stored = app.SERVICE.get_order(data["order"]["code"])
        self.assertEqual(stored["omiseChargeId"], "chrg_test_abc123")
        self.assertEqual(self.credits(), 0)

    def test_create_requires_login_and_key(self):
        status, data = self.req("POST", "/api/omise/promptpay", {"amount": 15},
                                {"X-Visitor-Id": VISITOR, "X-No-Auto-Login": "1"})
        self.assertEqual((status, data.get("code")), (401, "login_required"))
        with mock.patch.dict(os.environ, {"OMISE_SECRET_KEY": ""}):
            status, data = self.req("POST", "/api/omise/promptpay", {"amount": 15}, {"X-Visitor-Id": VISITOR})
            self.assertEqual((status, data.get("code")), (503, "omise_disabled"))

    def test_webhook_verifies_charge_and_credits_once(self):
        with mock.patch.object(omise, "create_promptpay_charge", side_effect=lambda amount, code: pending_charge(code, amount)):
            _, created = self.req("POST", "/api/omise/promptpay", {"amount": 45}, {"X-Visitor-Id": VISITOR})
        code = created["order"]["code"]
        questions = created["order"]["questions"]
        event = {"object": "event", "key": "charge.complete", "data": {"id": "chrg_test_abc123", "status": "successful"}}
        with mock.patch.object(omise, "retrieve_charge", return_value=paid_charge(code, 45)):
            status, data = self.req("POST", "/api/webhook/omise", event)
        self.assertEqual(status, 200, data)
        self.assertTrue(data["credited"])
        self.assertEqual(self.credits(), questions)
        with mock.patch.object(omise, "retrieve_charge", return_value=paid_charge(code, 45)):
            status, again = self.req("POST", "/api/webhook/omise", event)
        self.assertEqual(status, 200, again)
        self.assertTrue(again["alreadyApproved"])
        self.assertFalse(again["credited"])
        self.assertEqual(self.credits(), questions)

    def test_forged_webhook_is_rejected_when_omise_says_unpaid(self):
        with mock.patch.object(omise, "create_promptpay_charge", side_effect=lambda amount, code: pending_charge(code, amount)):
            _, created = self.req("POST", "/api/omise/promptpay", {"amount": 15}, {"X-Visitor-Id": VISITOR})
        code = created["order"]["code"]
        event = {"key": "charge.complete", "data": {"id": "chrg_test_abc123", "paid": True, "status": "successful"}}
        with mock.patch.object(omise, "retrieve_charge", return_value=pending_charge(code, 15)):
            status, data = self.req("POST", "/api/webhook/omise", event)
        self.assertEqual(status, 200, data)
        self.assertFalse(data["credited"])
        self.assertEqual(self.credits(), 0)

    def test_webhook_rejects_unknown_or_mismatched_charge(self):
        event = {"key": "charge.complete", "data": {"id": "chrg_test_missing"}}
        with mock.patch.object(omise, "retrieve_charge", side_effect=omise.OmiseError("not found", 502, "omise_http")):
            status, data = self.req("POST", "/api/webhook/omise", event)
        self.assertEqual(status, 502)
        self.assertEqual(self.credits(), 0)

        with mock.patch.object(omise, "create_promptpay_charge", side_effect=lambda amount, code: pending_charge(code, amount)):
            _, created = self.req("POST", "/api/omise/promptpay", {"amount": 15}, {"X-Visitor-Id": VISITOR})
        bad = paid_charge(created["order"]["code"], 30)  # wrong amount
        with mock.patch.object(omise, "retrieve_charge", return_value=bad):
            status, data = self.req("POST", "/api/webhook/omise",
                                    {"key": "charge.complete", "data": {"id": "chrg_test_abc123"}})
        self.assertEqual((status, data.get("code")), (409, "amount_mismatch"))
        self.assertEqual(self.credits(), 0)

        status, data = self.req("POST", "/api/webhook/omise", {"key": "charge.complete", "data": {"id": "nope"}})
        self.assertEqual((status, data.get("code")), (400, "bad_charge"))

    def test_same_charge_cannot_credit_two_orders(self):
        with mock.patch.object(omise, "create_promptpay_charge", side_effect=lambda amount, code: pending_charge(code, amount, "chrg_test_one")):
            _, first = self.req("POST", "/api/omise/promptpay", {"amount": 15}, {"X-Visitor-Id": VISITOR})
        other = "c" * 32
        self.signup(other)
        with mock.patch.object(omise, "create_promptpay_charge", side_effect=lambda amount, code: pending_charge(code, amount, "chrg_test_one")):
            status, data = self.req("POST", "/api/omise/promptpay", {"amount": 30}, {"X-Visitor-Id": other})
        self.assertEqual((status, data.get("code")), (409, "duplicate_charge"))
        self.assertEqual(app.SERVICE.get_order(first["order"]["code"])["omiseChargeId"], "chrg_test_one")

    def test_payment_disabled_without_promptpay(self):
        # Inherited from the shared HTTP suite; Omise keeps checkout available without PROMPTPAY_ID.
        with mock.patch.dict(os.environ, {"PROMPTPAY_ID": "", "OMISE_SECRET_KEY": ""}):
            self.assertFalse(self.req("GET", "/api/packages")[1]["paymentEnabled"])
            code, data = self.req("POST", "/api/orders", {"amount": 15}, {"X-Visitor-Id": VISITOR})
            self.assertEqual((code, data.get("code")), (503, "payment_disabled"))

    def test_existing_orders_endpoint_still_works_without_omise_key(self):
        with mock.patch.dict(os.environ, {"OMISE_SECRET_KEY": ""}):
            status, data = self.req("POST", "/api/orders", {"amount": 15}, {"X-Visitor-Id": VISITOR})
        self.assertEqual(status, 200, data)
        self.assertIn("promptpay", data)
        self.assertEqual(data["order"]["price"], 15)


class OmiseHelpers(unittest.TestCase):
    def test_charge_helpers(self):
        self.assertTrue(omise.valid_charge_id("chrg_test_abc123"))
        self.assertFalse(omise.valid_charge_id("chrg_ABC"))
        paid = paid_charge("MABCDE", 15)
        self.assertTrue(omise.charge_is_paid(paid))
        self.assertEqual(omise.charge_amount_thb(paid), 15)
        self.assertEqual(omise.qr_image_url(paid), QR)
        self.assertFalse(omise.charge_is_paid(pending_charge("MABCDE")))


class CopyAndContact(unittest.TestCase):
    def test_user_facing_wallet_phrases_are_gone(self):
        root = Path(__file__).resolve().parents[1]
        files = [
            root / "static" / "index.html",
            root / "static" / "app.js",
            root / "static" / "privacy.html",
            root / "static" / "terms.html",
            root / "static" / "refund.html",
            root / "static" / "siamsee.js",
        ]
        banned = ("Top up", "Charge the moon", "Credit packages", "เติมเครดิต", "namphet2232", "upload the slip")
        for path in files:
            text = path.read_text(encoding="utf-8")
            for phrase in banned:
                self.assertNotIn(phrase, text, f"{path.name}: {phrase}")

    def test_provider_email_hook_is_blank(self):
        import provider
        self.assertEqual(provider.PROVIDER_EMAIL, "")
        self.assertNotIn("@", provider.contact_html())
        self.assertIn("0933998992", provider.contact_html())
        self.assertIn("จิดาภา แจ่มจำรูญ", provider.contact_html())


if __name__ == "__main__":
    unittest.main()
