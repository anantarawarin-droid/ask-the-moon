"""Crawlable tarot meaning pages (/tarot, /tarot/<slug>), robots and sitemap."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_credits as tc  # noqa: E402
import tarot  # noqa: E402
import tarot_meanings  # noqa: E402
import tarot_pages  # noqa: E402


class MeaningsData(unittest.TestCase):
    def test_card_image_sizes_match_files(self):
        from PIL import Image
        tarot_pages._IMG_SIZE.clear()
        for card in tarot_pages.CARDS:
            path = ROOT / "static" / "tarot" / f"{card['id']}.webp"
            with Image.open(path) as im:
                self.assertEqual(tarot_pages.card_image_size(card["id"]), im.size, card["id"])

    def test_every_card_has_full_thai_meanings(self):
        self.assertEqual(len(tarot.DECK), 78)
        self.assertEqual(set(tarot_meanings.MEANINGS), {c["id"] for c in tarot.DECK})
        for cid, parts in tarot_meanings.MEANINGS.items():
            self.assertEqual(len(parts), 5, cid)
            for text in parts:
                self.assertRegex(text, r"[\u0E00-\u0E7F]", cid)
                self.assertGreater(len(text), 25, cid)

    def test_slugs_unique_and_readable(self):
        self.assertEqual(len(set(tarot_pages.SLUGS)), 78)
        for slug in ("the-fool", "wheel-of-fortune", "ace-of-cups", "king-of-pentacles", "the-world"):
            self.assertIn(slug, tarot_pages.BY_SLUG)


class PagesOverHttp(unittest.TestCase):
    def setUp(self):
        import threading
        self.server = tc.app.ThreadingHTTPServer(("127.0.0.1", 0), tc.app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def _req(self, path, method="GET"):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path)
        resp = conn.getresponse()
        body = resp.read()
        out = resp.status, resp.getheader("Content-Type") or "", body
        conn.close()
        return out

    def test_robots(self):
        status, ctype, body = self._req("/robots.txt")
        text = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("Disallow: /api/", text)
        self.assertIn("Disallow: /admin", text)
        self.assertIn("Sitemap: https://foolmoon.lol/sitemap.xml", text)
        self.assertNotIn("Disallow: /tarot", text)
        self.assertNotIn("Disallow: /en", text)

    def test_sitemap_has_every_card_page(self):
        status, _, body = self._req("/sitemap.xml")
        text = body.decode()
        self.assertEqual(status, 200)
        for slug in tarot_pages.SLUGS:
            self.assertIn(f"<loc>https://foolmoon.lol/tarot/{slug}</loc>", text)
            self.assertIn(f"<loc>https://foolmoon.lol/en/tarot/{slug}</loc>", text)
        self.assertIn("<loc>https://foolmoon.lol/en/tarot</loc>", text)
        self.assertNotIn("/admin", text)
        self.assertNotIn("/api/", text)

    def test_index_lists_all_cards(self):
        status, ctype, body = self._req("/tarot")
        html = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn('<link rel="canonical" href="https://foolmoon.lol/tarot" />', html)
        self.assertIn('<html lang="th">', html)
        self.assertIn("ไพ่ยิปซี", html)
        self.assertIn("สำรับเดียวกันทั้ง 78 ใบ", html)
        self.assertEqual(len(set(re.findall(r'href="/tarot/([a-z0-9-]+)"', html))), 78)
        self.assertIn('href="/#oracle"', html)
        for card in tarot_pages.CARDS:
            self.assertIn(tarot.thumb_path(card["id"]), html)
            self.assertNotIn(tarot.image_path(card["id"]), html)
            iw, ih = tarot_pages.card_image_size(card["id"])
            thumb_h = max(1, round(150 * ih / iw)) if iw else 259
            self.assertRegex(
                html,
                rf'src="{re.escape(tarot.thumb_path(card["id"]))}" alt="ไพ่[^"]+" width="150" height="{thumb_h}"',
            )
        heights = {tarot_pages.card_image_size(c["id"])[1] for c in tarot_pages.CARDS}
        self.assertGreater(len(heights), 1)
        self.assertEqual(self._req("/tarot/")[0], 301)

    def test_card_pages(self):
        for slug, th, en in (("the-fool", "คนโง่", "The Fool"), ("three-of-cups", "สามถ้วย", "Three of Cups")):
            status, ctype, body = self._req(f"/tarot/{slug}")
            html = body.decode()
            self.assertEqual(status, 200, slug)
            self.assertIn("text/html", ctype)
            title = re.search(r"<title>(.*?)</title>", html).group(1)
            self.assertIn(f"ความหมายไพ่{th}", title)
            self.assertIn(en, title)
            self.assertGreaterEqual(len(title), 60, title)
            self.assertLessEqual(len(title), 70, title)
            self.assertIn(f'<link rel="canonical" href="https://foolmoon.lol/tarot/{slug}" />', html)
            desc = re.search(r'<meta name="description" content="([^"]+)"', html).group(1)
            self.assertGreaterEqual(len(desc), 150, desc)
            self.assertLessEqual(len(desc), 160, desc)
            self.assertIn("กลับหัว", html)
            for topic in ("ความรัก", "การงาน", "การเงิน"):
                self.assertIn(topic, html)
            self.assertIn('href="/#oracle"', html)
            self.assertIn("application/ld+json", html)
            card = tarot_pages.BY_SLUG[slug]
            self.assertIn(tarot.image_path(card["id"]), html)
            self.assertNotIn(tarot.thumb_path(card["id"]), html)

    def test_card_images_and_unknown_slugs_still_static(self):
        status, ctype, _ = self._req("/tarot/major-00.webp")
        self.assertEqual(status, 200)
        self.assertIn("image/webp", ctype)
        status, ctype, _ = self._req("/tarot/major-00-thumb.webp")
        self.assertEqual(status, 200)
        self.assertIn("image/webp", ctype)
        self.assertEqual(self._req("/tarot/not-a-card")[0], 404)

    def test_head_requests(self):
        for path in ("/tarot", "/tarot/the-fool", "/robots.txt", "/sitemap.xml"):
            status, _, body = self._req(path, "HEAD")
            self.assertEqual(status, 200, path)
            self.assertEqual(body, b"", path)

    def test_home_links_to_meanings(self):
        html = (ROOT / "static" / "index.html").read_text()
        self.assertIn('href="/tarot"', html)
        self.assertIn('data-meanings', html)
        self.assertIn('application/ld+json', html)
        self.assertIn('og:image', html)


def _extract_choice(html: str) -> str:
    start = html.index("function meaningLangChoice(")
    i = html.index("{", start)
    depth = 0
    for j, ch in enumerate(html[i:], i):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return html[start:j + 1]
    raise AssertionError("could not extract meaningLangChoice")


CHOICE_HARNESS = r"""
FUNCTION
function run(here, saved, search) {
  return meaningLangChoice(here, saved, search);
}
const cases = [
  { here: "th", saved: "en", search: "", go: "en", persist: "" },
  { here: "en", saved: "th", search: "?lang=en", go: "th", persist: "" },
  { here: "th", saved: null, search: "?lang=en", go: "en", persist: "en" },
  { here: "en", saved: null, search: "?lang=th", go: "th", persist: "th" },
  { here: "th", saved: null, search: "", go: "", persist: "" },
  { here: "en", saved: "en", search: "?lang=th", go: "", persist: "" },
  { here: "th", saved: "nope", search: "?lang=EN", go: "en", persist: "en" },
  { here: "en", saved: null, search: "?lang=es", go: "", persist: "" },
];
const fails = [];
for (const c of cases) {
  const got = run(c.here, c.saved, c.search);
  if (got.go !== c.go || got.persist !== c.persist) fails.push({ c, got });
}
if (fails.length) {
  console.error(JSON.stringify(fails, null, 2));
  process.exit(1);
}
console.log("ok", cases.length);
"""


class EnglishLibrary(unittest.TestCase):
    def test_every_card_has_original_english(self):
        import tarot_meanings_en
        self.assertEqual(set(tarot_meanings_en.MEANINGS), {c["id"] for c in tarot.DECK})
        seen = set()
        for cid, parts in tarot_meanings_en.MEANINGS.items():
            self.assertEqual(len(parts), 5, cid)
            for text in parts:
                self.assertGreater(len(text), 40, cid)
                self.assertNotRegex(text, r"[\u0E00-\u0E7F]", cid)
            self.assertNotEqual(parts[0], parts[1], cid)
            seen.add(parts[0])
        self.assertEqual(len(seen), 78)
        fool = tarot_meanings_en.MEANINGS["major-00"][0].lower()
        self.assertIn("beginning", fool)
        death = tarot_meanings_en.MEANINGS["major-13"][0].lower()
        self.assertNotIn("literal death", death)
        self.assertTrue("ending" in death or "chapter" in death)

    def test_english_titles_name_the_card(self):
        for card in tarot_pages.CARDS:
            title = tarot_pages.card_title_en(card["nameEn"])
            desc = tarot_pages.card_description_en(card["nameEn"])
            self.assertIn(card["nameEn"], title)
            self.assertIn("Ask the Moon", title)
            self.assertLessEqual(len(title), 70, title)
            self.assertGreaterEqual(len(desc), 140, desc)
            self.assertLessEqual(len(desc), 170, desc)
            self.assertIn("upright", desc)
            self.assertNotRegex(title + desc, r"[\u0E00-\u0E7F]")

    def test_language_choice_follows_saved_preference_then_query(self):
        html = tarot_pages.render_index().decode()
        self.assertIn("function meaningLangChoice(", html)
        self.assertIn('localStorage.getItem("duang-lang")', html)
        fn = _extract_choice(html)
        script = CHOICE_HARNESS.replace("FUNCTION", fn)
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
            fh.write(script)
            path = fh.name
        result = subprocess.run(["node", path], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok 8", result.stdout)


class EnglishPagesOverHttp(unittest.TestCase):
    def setUp(self):
        import threading
        self.server = tc.app.ThreadingHTTPServer(("127.0.0.1", 0), tc.app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def _req(self, path, method="GET"):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path)
        resp = conn.getresponse()
        body = resp.read()
        out = resp.status, resp.getheader("Content-Type") or "", body
        conn.close()
        return out

    def test_english_index_is_its_own_page(self):
        status, ctype, body = self._req("/en/tarot")
        html = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn('<html lang="en">', html)
        self.assertIn('<link rel="canonical" href="https://foolmoon.lol/en/tarot" />', html)
        self.assertIn('<link rel="alternate" hreflang="en" href="https://foolmoon.lol/en/tarot" />', html)
        self.assertIn('<link rel="alternate" hreflang="th" href="https://foolmoon.lol/tarot" />', html)
        self.assertIn('<link rel="alternate" hreflang="x-default" href="https://foolmoon.lol/tarot" />', html)
        self.assertIn("Tarot card meanings for all 78 cards", html)
        self.assertIn("Major Arcana", html)
        self.assertIn("Wands", html)
        self.assertIn("Pentacles", html)
        self.assertIn('class="m-lang"', html)
        self.assertIn('data-set-lang="en"', html)
        self.assertIn("Source+Sans+3", html)
        self.assertIn("family=Lora", html)
        self.assertIn('class="m-ask-full">Ask the cards</span>', html)
        self.assertIn('class="m-ask-short">Ask</span>', html)
        self.assertIn('class="lang-en"', html)
        self.assertNotIn("<small>foolmoon.lol</small>", html)
        self.assertEqual(len(set(re.findall(r'href="/en/tarot/([a-z0-9-]+)"', html))), 78)
        self.assertNotIn("ความหมายไพ่ทาโรต์และไพ่ยิปซี", html)
        # Thai URLs stay the indexed default and keep their own canonical.
        thai = self._req("/tarot")[2].decode()
        self.assertIn('<html lang="th">', thai)
        self.assertIn('<link rel="canonical" href="https://foolmoon.lol/tarot" />', thai)
        self.assertIn('<link rel="alternate" hreflang="en" href="https://foolmoon.lol/en/tarot" />', thai)
        self.assertIn("สำรับเดียวกันทั้ง 78 ใบ", thai)
        self.assertIn(">ถามไพ่</a>", thai)
        self.assertNotIn("m-ask-short", thai)
        self.assertNotIn("<small>foolmoon.lol</small>", thai)

    def test_english_card_page(self):
        status, ctype, body = self._req("/en/tarot/the-fool")
        html = body.decode()
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn('<html lang="en">', html)
        title = re.search(r"<title>(.*?)</title>", html).group(1)
        self.assertIn("The Fool", title)
        self.assertIn("Ask the Moon", title)
        self.assertNotIn("ความหมายไพ่", title)
        self.assertIn('<link rel="canonical" href="https://foolmoon.lol/en/tarot/the-fool" />', html)
        self.assertIn('hreflang="th" href="https://foolmoon.lol/tarot/the-fool"', html)
        self.assertIn("<h2>Upright</h2>", html)
        self.assertIn("<h2>Reversed</h2>", html)
        for topic in ("Love", "Work", "Money"):
            self.assertIn(topic, html)
        self.assertIn(tarot_pages.MEANINGS_EN["major-00"][0], html)
        self.assertNotIn("ไพ่คนโง่หมายถึง", html)
        self.assertIn('href="/?lang=en#oracle"', html)
        card = tarot_pages.BY_SLUG["the-fool"]
        self.assertIn(tarot.image_path(card["id"]), html)
        # The Thai page is unchanged in substance.
        thai = self._req("/tarot/the-fool")[2].decode()
        self.assertIn("กลับหัว", thai)
        self.assertIn('<link rel="canonical" href="https://foolmoon.lol/tarot/the-fool" />', thai)
        self.assertNotIn("<h2>Upright</h2>", thai)

    def test_english_head_and_unknown_slug(self):
        status, _, body = self._req("/en/tarot/three-of-cups", "HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertEqual(self._req("/en/tarot/not-a-card")[0], 404)
        self.assertEqual(self._req("/en/tarot/")[0], 301)


if __name__ == "__main__":
    unittest.main()
