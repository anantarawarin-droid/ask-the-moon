"""Server-side visibility window and verbatim content of the New Year note."""

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="moon-test-"))

import accounts  # noqa: E402
import app  # noqa: E402
import credits as billing  # noqa: E402
import newyear_note  # noqa: E402

BKK = timezone(timedelta(hours=7))
EXPECTED = (
    "เปิดพุทธศักราชใหม่ ๒๕๗๐ ขอให้ทุกๆท่านสุขกายสุขใจ คิดหวังสิ่งใดขอให้สมปรารถนาทุกประการ "
    "ขอให้เป็นปีแห่งโชค ปีแห่งทรัพย์ ปีแห่งความอุดมสมบูรณ์ "
    "ทางทีมงานถามจันทร์ขอถือโอกาส ขอบพระคุณทุกๆท่านที่ให้กำลังใจ แนะนำแนวทางการแก้ไข "
    "และยังเลือกอยู่ตรงนี้เพื่อดูการเติบโตตลอดมา ขอขอบคุณอีกครั้งที่ร่วมเดินทางมากับพวกเรา "
    "ถามจันทร์ Ask The Moon…"
)


class NoteParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paragraphs = []
        self.inside_note = False
        self.inside_p = False

    def handle_starttag(self, tag, attrs):
        if tag == "aside" and dict(attrs).get("id") == "newyear-note":
            self.inside_note = True
        if self.inside_note and tag == "p":
            self.inside_p = True
            self.paragraphs.append("")

    def handle_endtag(self, tag):
        if tag == "p":
            self.inside_p = False
        if tag == "aside":
            self.inside_note = False

    def handle_data(self, data):
        if self.inside_p:
            self.paragraphs[-1] += data


class NewYearWindow(unittest.TestCase):
    def test_before_start(self):
        for now in (
            datetime(2026, 12, 1, tzinfo=BKK),
            datetime(2026, 12, 31, 23, 44, 59, tzinfo=BKK),
            datetime(2026, 12, 31, 23, 44, 59, 999999, tzinfo=BKK),
        ):
            self.assertFalse(newyear_note.is_visible(now), now)

    def test_inside_including_endpoints(self):
        for now in (
            datetime(2026, 12, 31, 23, 45, 0, tzinfo=BKK),
            datetime(2027, 1, 1, 0, 0, 0, tzinfo=BKK),
            datetime(2027, 1, 2, 12, 0, 0, tzinfo=BKK),
            datetime(2027, 1, 3, 23, 59, 59, tzinfo=BKK),
            datetime(2027, 1, 3, 23, 59, 59, 999999, tzinfo=BKK),
        ):
            self.assertTrue(newyear_note.is_visible(now), now)

    def test_after_end(self):
        for now in (
            datetime(2027, 1, 4, 0, 0, 0, tzinfo=BKK),
            datetime(2027, 1, 4, 0, 0, 1, tzinfo=BKK),
            datetime(2028, 1, 1, tzinfo=BKK),
        ):
            self.assertFalse(newyear_note.is_visible(now), now)

    def test_boundaries_use_bangkok_time(self):
        self.assertFalse(newyear_note.is_visible(datetime(2026, 12, 31, 16, 44, 59, tzinfo=timezone.utc)))
        self.assertTrue(newyear_note.is_visible(datetime(2026, 12, 31, 16, 45, 0, tzinfo=timezone.utc)))
        self.assertTrue(newyear_note.is_visible(datetime(2027, 1, 3, 16, 59, 59, tzinfo=timezone.utc)))
        self.assertFalse(newyear_note.is_visible(datetime(2027, 1, 3, 17, 0, 0, tzinfo=timezone.utc)))

    def test_outside_returns_original_html_unchanged(self):
        original = b"<html><body>home</body></html>"
        for now in (
            newyear_note.NEWYEAR_NOTE_START - timedelta(seconds=1),
            newyear_note.NEWYEAR_NOTE_END,
        ):
            with mock.patch.object(newyear_note, "_now", return_value=now):
                self.assertEqual(newyear_note.inject(original), original)


class NewYearHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="moon-newyear-")
        self.addCleanup(tmp.cleanup)
        self.service = billing.CreditService(billing.JsonStore(Path(tmp.name) / "store.json"))
        patch = mock.patch.object(app, "SERVICE", self.service)
        patch.start()
        self.addCleanup(patch.stop)
        user = self.service.create_user(accounts.new_account_id(), "moon_customer", "unused-test-hash")
        self.token = accounts.new_session_token()
        self.service.create_session(user["id"], accounts.token_hash(self.token), accounts.session_expiry())
        self.user = user
        self.auth = {"Cookie": f"{accounts.COOKIE_NAME}={self.token}"}

    def request(self, now, path="/", method="GET", headers=None, authenticated=True):
        headers = {**(self.auth if authenticated else {}), **(headers or {})}
        with mock.patch.object(newyear_note, "_now", return_value=now):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
            conn.request(method, path, headers=headers or {})
            response = conn.getresponse()
            body = response.read()
            result = response.status, dict(response.getheaders()), body
            conn.close()
        return result

    def test_server_renders_only_during_window(self):
        cases = (
            (newyear_note.NEWYEAR_NOTE_START - timedelta(seconds=1), False),
            (newyear_note.NEWYEAR_NOTE_START, True),
            (datetime(2027, 1, 3, 23, 59, 59, tzinfo=BKK), True),
            (newyear_note.NEWYEAR_NOTE_END, False),
        )
        for path in ("/", "/the-cue"):
            for now, visible in cases:
                with self.subTest(path=path, now=now):
                    status, headers, body = self.request(now, path)
                    self.assertEqual(status, 200)
                    expected_cache = "private, no-store" if visible else "no-cache, must-revalidate"
                    self.assertEqual(headers["Cache-Control"], expected_cache)
                    self.assertEqual(int(headers["Content-Length"]), len(body))
                    page = body.decode("utf-8")
                    if visible:
                        self.assertEqual(page.count('id="newyear-note"'), 1)
                        parser = NoteParser()
                        parser.feed(page)
                        text = " ".join(parser.paragraphs)
                        self.assertEqual(text, EXPECTED)
                        self.assertNotIn("เเ", text)
                        self.assertNotIn("เเ", (ROOT / "newyear_note.py").read_text(encoding="utf-8"))
                    else:
                        self.assertNotIn("newyear-note", page)
                        self.assertNotIn("เปิดพุทธศักราชใหม่", page)
                        self.assertNotIn("ถามจันทร์ Ask The Moon…", page)

    def test_query_cannot_override_window_and_etags_change(self):
        before = newyear_note.NEWYEAR_NOTE_START - timedelta(seconds=1)
        inside = newyear_note.NEWYEAR_NOTE_START
        after = newyear_note.NEWYEAR_NOTE_END
        status, _, body = self.request(before, "/?preview=1&newyear=1", headers={"Date": "Fri, 01 Jan 2027 00:00:00 GMT"})
        self.assertEqual(status, 200)
        self.assertNotIn(b"newyear-note", body)

        _, active_headers, _ = self.request(inside)
        etag = active_headers["ETag"]
        status, _, _ = self.request(inside, headers={"If-None-Match": etag})
        self.assertEqual(status, 304)
        status, headers, body = self.request(after, headers={"If-None-Match": etag})
        self.assertEqual(status, 200)
        self.assertNotEqual(headers["ETag"], etag)
        self.assertNotIn(b"newyear-note", body)

        for now in (before, inside, after):
            _, _, get_body = self.request(now)
            status, headers, head_body = self.request(now, method="HEAD")
            self.assertEqual(status, 200)
            self.assertEqual(head_body, b"")
            self.assertEqual(int(headers["Content-Length"]), len(get_body))


    def assert_note(self, now, visible, authenticated):
        for path in ("/", "/the-cue"):
            with self.subTest(path=path, now=now, authenticated=authenticated):
                status, _, body = self.request(now, path, authenticated=authenticated)
                self.assertEqual(status, 200)
                status, headers, api = self.request(now, "/api/newyear-note", authenticated=authenticated)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Cache-Control"], "no-store")
                fragment = json.loads(api)["html"]
                if visible:
                    self.assertIn(b'id="newyear-note"', body)
                    self.assertIn('id="newyear-note"', fragment)
                else:
                    for content in (body.decode("utf-8"), fragment):
                        self.assertNotIn("newyear-note", content)
                        self.assertNotIn("เปิดพุทธศักราชใหม่", content)
                        self.assertNotIn("ถามจันทร์ Ask The Moon…", content)

    def test_logged_out_inside_window_absent(self):
        self.assert_note(newyear_note.NEWYEAR_NOTE_START, False, False)
        now = newyear_note.NEWYEAR_NOTE_START
        spoof = {"Cookie": f"{accounts.COOKIE_NAME}=invalid", "X-Visitor-Id": self.user["id"]}
        _, _, body = self.request(now, "/?logged_in=1", headers=spoof, authenticated=False)
        self.assertNotIn(b"newyear-note", body)
        _, _, api = self.request(now, "/api/newyear-note", headers=spoof, authenticated=False)
        self.assertEqual(json.loads(api)["html"], "")

        self.service.delete_session(accounts.token_hash(self.token))
        self.assert_note(now, False, True)
        self.service.create_session(self.user["id"], accounts.token_hash(self.token),
                                    datetime.now(timezone.utc) - timedelta(days=1))
        self.assert_note(now, False, True)

    def test_logged_in_inside_window_present(self):
        for now in (newyear_note.NEWYEAR_NOTE_START,
                    datetime(2027, 1, 3, 23, 59, 59, tzinfo=BKK)):
            self.assert_note(now, True, True)

    def test_logged_in_outside_window_absent(self):
        for now in (newyear_note.NEWYEAR_NOTE_START - timedelta(seconds=1),
                    newyear_note.NEWYEAR_NOTE_END):
            self.assert_note(now, False, True)

    def test_logout_with_previous_etag_does_not_return_note(self):
        now = newyear_note.NEWYEAR_NOTE_START
        _, active, _ = self.request(now)
        status, _, body = self.request(now, headers={"If-None-Match": active["ETag"]}, authenticated=False)
        self.assertEqual(status, 200)
        self.assertNotIn(b"newyear-note", body)


class NewYearCompactMarkup(unittest.TestCase):
    def test_starts_collapsed_with_first_line_and_loads_traditional_fonts(self):
        with mock.patch.object(newyear_note, "_now", return_value=newyear_note.NEWYEAR_NOTE_START):
            page = newyear_note.render()
        self.assertIn('aria-expanded="false"', page)
        self.assertIn('id="newyear-note-content" tabindex="0" hidden', page)
        self.assertIn('<span class="newyear-note-label">ข้อความจากเรา</span>', page)
        self.assertIn('<svg class="newyear-note-art"', page)
        self.assertIn("<p class=\"newyear-note-title\" id=\"newyear-note-title\">เปิดพุทธศักราชใหม่ ๒๕๗๐</p>", page)
        self.assertIn("family=Trirong", page)
        self.assertIn("family=Sarabun", page)


if __name__ == "__main__":
    unittest.main()
