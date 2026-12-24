"""Daily card (one per Bangkok day) and the 7-day check-in credit."""

import sys
import threading
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import accounts  # noqa: E402
import app  # noqa: E402
import daily  # noqa: E402
import tarot  # noqa: E402
import test_credits as tc  # noqa: E402

HTML = (Path(__file__).resolve().parents[1] / "static" / "index.html").read_text(encoding="utf-8")
JS = (Path(__file__).resolve().parents[1] / "static" / "app.js").read_text(encoding="utf-8")
ADMIN = (Path(__file__).resolve().parents[1] / "static" / "admin.html").read_text(encoding="utf-8")


def fixed(*cards):
    seq = list(cards)

    def draw():
        if not seq:
            raise AssertionError("drew more cards than the test expected")
        return seq.pop(0)

    return draw


class BangkokDay(unittest.TestCase):
    def test_rolls_over_at_midnight_bangkok(self):
        # 16:59 UTC is still 23:59 in Bangkok; 17:00 UTC is the next calendar day.
        late = datetime(2026, 12, 8, 16, 59, tzinfo=timezone.utc)
        midnight = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)
        self.assertEqual(daily.bangkok_today(late).isoformat(), "2026-12-08")
        self.assertEqual(daily.bangkok_today(midnight).isoformat(), "2026-12-09")
        # Naive datetimes are UTC, same as the rest of the server.
        self.assertEqual(daily.bangkok_today(datetime(2026, 12, 8, 17, 0)).isoformat(), "2026-12-09")

    def test_streak_math(self):
        today = date(2026, 12, 8)
        days = {today - timedelta(days=i) for i in range(6)}  # today and the five before
        self.assertEqual(daily.streak_length(days, today), 6)
        self.assertEqual(daily.filled_dots(6), 6)
        self.assertFalse(daily.grant_due(days, today))
        days.add(today - timedelta(days=6))
        self.assertEqual(daily.streak_length(days, today), 7)
        self.assertTrue(daily.grant_due(days, today))
        self.assertFalse(daily.grant_due(days, today, grants_already=1))
        self.assertEqual(daily.filled_dots(7), 7)
        self.assertEqual(daily.filled_dots(8), 1)
        # Days already checked in stay counted if today is still open.
        yesterday = days - {today}
        self.assertEqual(daily.streak_length(yesterday, today), 6)
        self.assertFalse(daily.grant_due(yesterday, today))
        # A gap does not drop earlier check-in days.
        gapped = {today - timedelta(days=i) for i in (0, 1, 2, 4, 5, 6)}
        self.assertEqual(daily.streak_length(gapped, today), 6)
        self.assertEqual(daily.filled_dots(daily.streak_length(gapped, today)), 6)
        later = today + timedelta(days=3)
        self.assertEqual(daily.streak_length(gapped, later), 6)


class DailyCopy(unittest.TestCase):
    def test_every_card_has_its_own_message(self):
        seen = set()
        for card in tarot.DECK:
            for rev in (False, True):
                msg = daily.message_pair(card["id"], rev)
                self.assertGreater(len(msg["th"]), 40, card["id"])
                self.assertGreater(len(msg["en"]), 40, card["id"])
                self.assertRegex(msg["th"], r"[\u0e00-\u0e7f]")
                self.assertNotRegex(msg["en"], r"[\u0e00-\u0e7f]")
                self.assertNotEqual(msg["th"], msg["en"])
                seen.add(msg["th"])
                seen.add(msg["en"])
            self.assertNotEqual(daily.message_pair(card["id"], False)["th"], daily.message_pair(card["id"], True)["th"])
            self.assertNotEqual(daily.message_pair(card["id"], False)["en"], daily.message_pair(card["id"], True)["en"])
        self.assertEqual(len(seen), 78 * 4)

    def test_homepage_offers_the_daily_card_before_the_reading(self):
        self.assertLess(HTML.index('id="daily"'), HTML.index('id="oracle"'))
        self.assertIn('href="#daily"', HTML)
        self.assertIn('data-i18n="navDaily"', HTML)
        self.assertIn('id="daily-draw"', HTML)
        self.assertIn('id="streak"', HTML)
        self.assertIn('class="streak-row"', JS)
        self.assertNotIn('class="streak-title"', JS)
        self.assertIn("return `${filled}/${goal}`;", JS)
        self.assertNotIn("วันเดียวกันได้ใบเดิม", HTML)
        self.assertNotIn("วันเดียวกันได้ใบเดิม", JS)
        self.assertNotIn("เปิดวันนี้เพื่อเก็บสตรีค", JS)
        self.assertIn("open ? dict.dailyTitle : dict.dailyBar(name)", JS)
        self.assertIn('card.reversed\n    ? `<span class="daily-orient">', JS)
        self.assertIn("dailyDraw", JS)
        self.assertIn("/api/admin/streak-grants", ADMIN)
        self.assertIn("เครดิตจากเช็คอิน 7 วัน", ADMIN)
        self.assertIn("เช็คอินสะสมครบ 7 วัน", ADMIN)
        self.assertNotIn("ติดต่อกัน", ADMIN)
        self.assertNotIn("consecutive", ADMIN.lower())

    def test_drawn_card_collapses_and_can_be_hidden_for_the_day(self):
        self.assertIn('id="daily-bar"', HTML)
        self.assertIn('id="daily-toggle"', HTML)
        self.assertIn('id="daily-hide"', HTML)
        self.assertIn('aria-expanded="false"', HTML)
        self.assertIn("moon-daily-hidden", HTML)
        self.assertIn("Asia/Bangkok", HTML)
        for needle in (
            "moon-daily-hidden",
            "dailyHiddenToday",
            "hideDailyForToday",
            "state.dailyExpanded",
            "ไพ่วันนี้:",
            "Today's card:",
            "is-drawn",
            "is-open",
            "is-hidden",
            "daily-bar-streak",
            "revealDaily",
            "linkPointsAtDaily",
            'localStorage.removeItem("moon-daily-hidden")',
            'location.hash === "#daily"',
            'scrollIntoView({ behavior: "smooth", block: "start" })',
        ):
            self.assertIn(needle, JS, needle)
        self.assertIn('location.hash === "#daily"', HTML)
        css = (Path(__file__).resolve().parents[1] / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".daily.is-drawn:not(.is-open) .daily-panel", css)
        self.assertIn("height: 42px", css)
        self.assertIn("text-overflow: ellipsis", css)
        self.assertIn(".daily.is-drawn.is-open .daily-thumb", css)
        self.assertIn(".daily.is-drawn.is-open .daily-bar-rev", css)
        self.assertIn(".daily.is-drawn.is-open .daily-bar-streak", css)

    def test_daily_draw_is_a_random_upright_major(self):
        majors = {c["id"] for c in tarot.DECK if c["arcana"] == "major"}
        self.assertEqual(len(majors), 22)
        self.assertEqual(tarot.REVERSED_CHANCE, 0.05)
        seen = set()
        for _ in range(2000):
            card_id, reversed_ = daily.draw_one()
            self.assertFalse(reversed_)
            self.assertIn(card_id, majors)
            self.assertTrue(card_id.startswith("major-"))
            seen.add(card_id)
        self.assertEqual(seen, majors)
        # Paid draws still flip about one card in twenty.
        flips = [tarot.is_reversed() for _ in range(4000)]
        rate = sum(flips) / len(flips)
        self.assertGreater(rate, 0.03)
        self.assertLess(rate, 0.08)


class DailyCard(unittest.TestCase):
    make = staticmethod(tc.json_service)

    def setUp(self):
        self.svc = self.make()

    def user(self, name):
        uid = accounts.new_account_id()
        self.svc.create_user(uid, name, "x")
        return uid

    def test_one_card_per_identity_per_bangkok_day(self):
        day = date(2026, 5, 1)
        draw = fixed(("major-00", False), ("major-01", True))
        who = "v" * 32
        first = self.svc.daily_card(who, today=day, create=True, draw_fn=draw)
        second = self.svc.daily_card(who, today=day, create=True, draw_fn=draw)
        self.assertEqual(first["card"]["id"], "major-00")
        self.assertFalse(first["card"]["reversed"])
        self.assertEqual(second["card"]["id"], first["card"]["id"])
        self.assertEqual(second["card"]["reversed"], False)
        self.assertEqual(second["message"]["en"], first["message"]["en"])
        self.assertIn("th", first["message"])
        nxt = self.svc.daily_card(who, today=day + timedelta(days=1), create=True, draw_fn=draw)
        self.assertEqual(nxt["card"]["id"], "major-01")
        self.assertTrue(nxt["card"]["reversed"])
        # Only the current Bangkok day is kept, so yesterday's card is not still on file.
        self.assertFalse(self.svc.daily_card(who, today=day, create=False)["drawn"])
        other = self.svc.daily_card("w" * 32, today=day, create=True, draw_fn=lambda: ("cups-02", True))
        self.assertEqual(other["card"]["id"], "cups-02")
        self.assertEqual(self.svc.daily_card(who, today=day + timedelta(days=1), create=False)["card"]["id"], "major-01")

    def test_get_does_not_draw(self):
        out = self.svc.daily_card("g" * 32, today=date(2026, 1, 2), create=False, draw_fn=fixed(("major-19", False)))
        self.assertFalse(out["drawn"])
        self.assertIsNone(out["card"])
        self.assertFalse(out["streak"]["signedIn"])

    def test_anonymous_week_never_grants_a_credit(self):
        vis = "n" * 32
        start = date(2026, 3, 1)
        for i in range(7):
            out = self.svc.daily_card(vis, today=start + timedelta(days=i), create=True)
            self.assertFalse(out["streak"]["signedIn"])
            self.assertFalse(out["granted"])
        self.assertEqual(self.svc.balance(vis)["credits"], 0)
        self.assertEqual(self.svc.list_streak_grants(), [])

    def test_login_keeps_the_card_already_drawn_on_this_device(self):
        uid = self.user("adopt_user")
        vis = "h" * 32
        day = date(2026, 2, 2)
        self.svc.daily_card(vis, today=day, create=True, draw_fn=fixed(("wands-01", True)))

        def boom():
            raise AssertionError("should reuse the card already drawn today")

        out = self.svc.daily_card(uid, user_id=uid, visitor_id=vis, today=day, create=False, draw_fn=boom)
        self.assertEqual(out["card"]["id"], "wands-01")
        self.assertTrue(out["card"]["reversed"])
        self.assertTrue(out["streak"]["checkedInToday"])
        self.assertEqual(out["streak"]["filled"], 1)
        self.assertEqual(out["balance"]["credits"], 0)

    def test_seven_days_grants_one_credit_once_and_keeps_the_free_question(self):
        uid = self.user("streak_01")
        # End on the real Bangkok today so the admin check-in count is this run.
        today = daily.bangkok_today()
        start = today - timedelta(days=7)
        for i in range(6):
            out = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
            self.assertFalse(out["granted"], i)
            self.assertEqual(out["streak"]["filled"], i + 1)
            self.assertEqual(out["balance"]["credits"], 0)
            self.assertTrue(out["balance"]["freeAvailable"])
        day7 = start + timedelta(days=6)
        out = self.svc.daily_card(uid, user_id=uid, today=day7, create=True)
        self.assertTrue(out["granted"])
        self.assertTrue(out["streak"]["grantedToday"])
        self.assertEqual(out["streak"]["filled"], 7)
        self.assertEqual(out["balance"]["credits"], 1)
        self.assertTrue(out["balance"]["freeAvailable"])
        again = self.svc.daily_card(uid, user_id=uid, today=day7, create=True)
        self.assertFalse(again["granted"])
        self.assertEqual(again["card"]["id"], out["card"]["id"])
        self.assertEqual(again["balance"]["credits"], 1)
        grants = self.svc.list_streak_grants()
        self.assertEqual(len(grants), 1)
        self.assertEqual(grants[0]["username"], "streak_01")
        self.assertEqual(grants[0]["credits"], 1)
        self.assertEqual(grants[0]["day"], day7.isoformat())
        nxt = self.svc.daily_card(uid, user_id=uid, today=day7 + timedelta(days=1), create=True)
        self.assertFalse(nxt["granted"])
        self.assertEqual(nxt["streak"]["streak"], 8)
        self.assertEqual(nxt["streak"]["filled"], 1)
        self.assertEqual(nxt["balance"]["credits"], 1)
        me = next(u for u in self.svc.list_users() if u["username"] == "streak_01")
        self.assertEqual(me["credits"], 1)
        self.assertEqual(me["streak"], 8)
        self.assertEqual(me["streakCredits"], 1)
        self.assertFalse(me["freeUsed"])
        # The bonus is an ordinary credit: it is spent first, and the free question is still there.
        self.assertEqual(self.svc.reserve_reading(uid), "paid")
        self.assertEqual(self.svc.balance(uid)["credits"], 0)
        self.assertTrue(self.svc.balance(uid)["freeAvailable"])
        self.assertEqual(self.svc.reserve_reading(uid), "free")
        self.assertFalse(self.svc.balance(uid)["freeAvailable"])

    def test_two_cycles_grant_two_credits(self):
        uid = self.user("streak_02")
        start = date(2026, 6, 1)
        for i in range(14):
            self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
        self.assertEqual(self.svc.balance(uid)["credits"], 2)
        self.assertEqual(len(self.svc.list_streak_grants()), 2)
        self.assertTrue(self.svc.balance(uid)["freeAvailable"])

    def test_a_missed_day_does_not_reset_progress(self):
        uid = self.user("gap_user1")
        start = date(2026, 7, 1)
        for i in (0, 1, 2):
            out = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
            self.assertEqual(out["streak"]["filled"], i + 1)
        quiet = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=3), create=False)
        self.assertEqual(quiet["streak"]["streak"], 3)
        self.assertEqual(quiet["streak"]["filled"], 3)
        self.assertFalse(quiet["streak"]["checkedInToday"])
        nxt = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=4), create=True)
        self.assertEqual(nxt["streak"]["streak"], 4)
        self.assertEqual(nxt["streak"]["filled"], 4)
        self.assertFalse(nxt["granted"])
        self.assertEqual(self.svc.balance(uid)["credits"], 0)
        self.assertEqual(self.svc.list_streak_grants(), [])

    def test_seven_nonconsecutive_days_grant_one_credit_then_restart(self):
        uid = self.user("gap_user2")
        start = date(2026, 8, 1)
        # Days 1, 2, 3, skip 4, then 5, 6, 7, skip 8, then 9 completes the first round.
        first_round = (0, 1, 2, 4, 5, 6, 8)
        last = None
        for n, i in enumerate(first_round, start=1):
            last = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
            self.assertEqual(last["streak"]["filled"], n if n < 7 else 7, n)
            self.assertEqual(last["granted"], n == 7, n)
        self.assertEqual(last["streak"]["filled"], 7)
        self.assertTrue(last["streak"]["grantedToday"])
        self.assertEqual(last["balance"]["credits"], 1)
        day7 = start + timedelta(days=8)
        again = self.svc.daily_card(uid, user_id=uid, today=day7, create=True)
        self.assertFalse(again["granted"])
        self.assertEqual(again["balance"]["credits"], 1)
        self.assertEqual(len(self.svc.list_streak_grants()), 1)
        held = self.svc.daily_card(uid, user_id=uid, today=day7 + timedelta(days=2), create=False)
        self.assertEqual(held["streak"]["filled"], 7)
        self.assertFalse(held["granted"])
        nxt = self.svc.daily_card(uid, user_id=uid, today=day7 + timedelta(days=3), create=True)
        self.assertFalse(nxt["granted"])
        self.assertEqual(nxt["streak"]["streak"], 8)
        self.assertEqual(nxt["streak"]["filled"], 1)
        self.assertEqual(nxt["balance"]["credits"], 1)

        second_round = (12, 14, 15, 17, 18)
        for n, i in enumerate(second_round, start=2):
            out = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
            self.assertFalse(out["granted"], n)
            self.assertEqual(out["streak"]["filled"], n, n)
        finish_day = start + timedelta(days=20)
        finish = self.svc.daily_card(uid, user_id=uid, today=finish_day, create=True)
        self.assertTrue(finish["granted"])
        self.assertEqual(finish["streak"]["filled"], 7)
        self.assertEqual(finish["balance"]["credits"], 2)
        replay = self.svc.daily_card(uid, user_id=uid, today=finish_day, create=True)
        self.assertFalse(replay["granted"])
        self.assertEqual(replay["balance"]["credits"], 2)
        grants = self.svc.list_streak_grants()
        self.assertEqual(len(grants), 2)
        self.assertEqual({g["day"] for g in grants}, {day7.isoformat(), finish_day.isoformat()})
        me = next(u for u in self.svc.list_users() if u["username"] == "gap_user2")
        self.assertEqual(me["streak"], 14)
        self.assertEqual(me["streakCredits"], 2)

    def test_existing_gapped_checkins_catch_up_without_a_second_grant(self):
        uid = self.user("legacy_gap")
        start = date(2026, 9, 1)
        real = daily.grant_due
        daily.grant_due = lambda *a, **k: False
        try:
            for i in (0, 1, 2, 4, 5, 6, 8, 9):  # 8 stored days, no grant under the old rule
                self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
        finally:
            daily.grant_due = real
        self.assertEqual(self.svc.balance(uid)["credits"], 0)
        self.assertEqual(self.svc.list_streak_grants(), [])
        out = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=11), create=True)
        self.assertTrue(out["granted"])
        self.assertEqual(out["streak"]["streak"], 9)
        self.assertEqual(out["streak"]["filled"], 2)
        self.assertEqual(out["balance"]["credits"], 1)
        again = self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=11), create=True)
        self.assertFalse(again["granted"])
        self.assertEqual(again["balance"]["credits"], 1)
        self.assertEqual(len(self.svc.list_streak_grants()), 1)

    def test_seventh_day_grants_once_under_concurrency(self):
        uid = self.user("racer_01")
        start = date(2026, 10, 1)
        for i in range(6):
            self.svc.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
        day = start + timedelta(days=6)
        errors = []

        def go():
            try:
                self.svc.daily_card(uid, user_id=uid, today=day, create=True)
            except Exception as exc:  # pragma: no cover - failure is the assertion
                errors.append(exc)

        threads = [threading.Thread(target=go) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.svc.balance(uid)["credits"], 1)
        self.assertEqual(len(self.svc.list_streak_grants()), 1)


@unittest.skipUnless(tc.TEST_PG, "set TEST_DATABASE_URL to run against Postgres")
class DailyCardPostgres(DailyCard):
    make = staticmethod(tc.pg_service)


class DailyHttp(tc.Http):
    def test_http_draw_is_stable_and_checkin_needs_an_account(self):
        code, data, _ = self.raw("POST", "/api/daily", {}, {})
        self.assertEqual(code, 400)
        headers = {"X-Visitor-Id": "e" * 32}
        code, data, _ = self.raw("POST", "/api/daily", {}, headers)
        self.assertEqual(code, 200, data)
        self.assertTrue(data["ok"])
        self.assertTrue(data["drawn"])
        self.assertFalse(data["streak"]["signedIn"])
        self.assertIn("th", data["message"])
        self.assertIn("en", data["message"])
        self.assertNotIn("balance", data)
        again = self.raw("POST", "/api/daily", {}, headers)[1]
        self.assertEqual(again["card"]["id"], data["card"]["id"])
        self.assertEqual(again["card"]["reversed"], data["card"]["reversed"])
        got = self.raw("GET", "/api/daily", None, headers)[1]
        self.assertEqual(got["card"]["id"], data["card"]["id"])

        self.signup("f" * 32, "daily_user")
        cookie = self.sessions["f" * 32].split(";")[0]
        auth = {"X-Visitor-Id": "f" * 32, "Cookie": cookie}
        out = self.raw("POST", "/api/daily", {}, auth)[1]
        self.assertTrue(out["streak"]["checkedInToday"])
        self.assertEqual(out["streak"]["filled"], 1)
        self.assertEqual(out["balance"]["credits"], 0)
        self.assertTrue(out["balance"]["freeAvailable"])
        out2 = self.raw("GET", "/api/daily", None, auth)[1]
        self.assertEqual(out2["card"]["id"], out["card"]["id"])
        self.assertEqual(out2["balance"]["credits"], 0)
        self.assertFalse(out2["granted"])

        uid = app.SERVICE.find_user("daily_user")["id"]
        start = date(2026, 11, 1)
        for i in range(6):
            app.SERVICE.daily_card(uid, user_id=uid, today=start + timedelta(days=i), create=True)
        # The HTTP draw above may have used the real "today", which is not in this backdated run.
        # Finish the 7th day on the injected calendar so the grant is about the check-in count, not the clock.
        granted = app.SERVICE.daily_card(uid, user_id=uid, today=start + timedelta(days=6), create=True)
        self.assertTrue(granted["granted"])
        self.assertEqual(app.SERVICE.balance(uid)["credits"], 1)
        self.assertTrue(app.SERVICE.balance(uid)["freeAvailable"])
        code, admin, _ = self.raw("GET", "/api/admin/streak-grants", None, {"X-Admin-Token": "test-secret-token"})
        self.assertEqual(code, 200)
        self.assertEqual(len(admin["grants"]), 1)
        self.assertEqual(admin["grants"][0]["username"], "daily_user")
        self.assertEqual(admin["grants"][0]["credits"], 1)
        self.assertEqual(self.raw("GET", "/api/admin/streak-grants", None, {})[0], 401)
        # Repeating the real today through HTTP does not add another credit.
        live = self.raw("POST", "/api/daily", {}, auth)[1]
        self.assertGreaterEqual(live["balance"]["credits"], 1)
        self.assertFalse(live["granted"])

    def test_draw_rate_limit(self):
        old = daily.DRAW_LIMIT.limit
        daily.DRAW_LIMIT.limit = 2
        daily.DRAW_LIMIT._hits.clear()
        try:
            self.assertEqual(self.raw("POST", "/api/daily", {}, {"X-Visitor-Id": "1" * 32})[0], 200)
            self.assertEqual(self.raw("POST", "/api/daily", {}, {"X-Visitor-Id": "2" * 32})[0], 200)
            code, data, _ = self.raw("POST", "/api/daily", {}, {"X-Visitor-Id": "3" * 32})
            self.assertEqual((code, data["code"]), (429, "rate_limited"))
            self.assertEqual(self.raw("GET", "/api/daily", None, {"X-Visitor-Id": "1" * 32})[0], 200)
        finally:
            daily.DRAW_LIMIT.limit = old
            daily.DRAW_LIMIT._hits.clear()
