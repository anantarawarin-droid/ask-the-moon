"""Admin display of recent check-in credits; historical grants remain stored."""

import copy
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import accounts
import app
import test_credits as tc


class AdminRecentCheckinCredits(unittest.TestCase):
    def setUp(self):
        self.tc = tc

        class Local(self.tc.Http):
            def runTest(self):
                pass

        self.http_class = Local
        Local.setUpClass()
        self.addCleanup(Local.tearDownClass)
        self.http = Local()
        old_service = app.SERVICE
        self.addCleanup(setattr, app, "SERVICE", old_service)
        self.http.setUp()
        self.addCleanup(self.http.tearDown)

    def grants(self):
        code, data, _ = self.http.raw("GET", "/api/admin/streak-grants", None,
                                      {"X-Admin-Token": "test-secret-token"})
        self.assertEqual(code, 200)
        return data["grants"]

    def test_only_last_seven_days_are_displayed_and_nothing_is_deleted(self):
        uid = accounts.new_account_id()
        app.SERVICE.create_user(uid, "checkin_customer", "x")
        now = datetime(2027, 1, 1, 1, 0, tzinfo=timezone(timedelta(hours=7)))
        entries = (
            ("old", now - timedelta(days=8)),
            ("recent", now - timedelta(days=2)),
            ("boundary", now - timedelta(days=7)),
            ("past-boundary", now - timedelta(days=7, seconds=1)),
        )
        with app.SERVICE.store.transaction() as data:
            for key, saved in reversed(entries):
                data["streakGrants"][f"{uid}|{key}"] = {
                    "id": key,
                    "userId": uid,
                    # Use a different check-in day to ensure filtering uses the saved timestamp.
                    "day": "2027-01-01" if key == "old" else "2026-12-01",
                    "credits": 1,
                    "createdAt": saved.astimezone(timezone.utc).isoformat(timespec="seconds"),
                }
            before = copy.deepcopy(data["streakGrants"])

        with mock.patch.object(app, "_admin_streak_now", return_value=now):
            self.assertEqual([g["id"] for g in self.grants()], ["recent", "boundary"])
        with app.SERVICE.store.read() as data:
            self.assertEqual(data["streakGrants"], before)
        self.assertEqual(len(app.SERVICE.list_streak_grants()), 4)

        with mock.patch.object(app, "_admin_streak_now", return_value=now + timedelta(days=6)):
            self.assertEqual(self.grants(), [])
        with app.SERVICE.store.read() as data:
            self.assertEqual(data["streakGrants"], before)

    def test_hidden_grant_still_prevents_duplicate_credit(self):
        uid = accounts.new_account_id()
        app.SERVICE.create_user(uid, "checkin_repeat", "x")
        start = date(2026, 12, 1)
        for i in range(7):
            app.SERVICE.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 1)

        with mock.patch.object(app, "_admin_streak_now",
                               return_value=datetime.now(timezone.utc) + timedelta(days=8)):
            self.assertEqual(self.grants(), [])
            app.SERVICE.daily_card(uid, user_id=uid, today=start + timedelta(days=6), create=True)
            app.SERVICE.daily_card(uid, user_id=uid, today=start + timedelta(days=7), create=True)
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 1)
        self.assertEqual(len(app.SERVICE.list_streak_grants()), 1)


if __name__ == "__main__":
    unittest.main()
