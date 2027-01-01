"""Ask the Moon oracle (active theme: 30-card Christmas; Feeling Time kept aside): catalog, draw, credits, pages, assets."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="moon-test-"))

import app  # noqa: E402
import credits as billing  # noqa: E402
import oracle  # noqa: E402
import tarot  # noqa: E402

VISITOR = "o" * 32
BASE = {"name": "น้ำเพชร", "birthDate": "2006-07-07", "topic": "love", "lang": "th",
        "question": "เขาจะกลับมาไหม", "deck": "oracle"}


class Catalog(unittest.TestCase):
    def test_active_theme_is_30_christmas_cards_in_one_category(self):
        self.assertEqual(oracle.THEME, "christmas")
        self.assertEqual(len(oracle.DECK), 30)
        self.assertEqual(len({c["id"] for c in oracle.DECK}), 30)
        self.assertEqual([c["id"] for c in oracle.DECK], [f"oracle-xmas-{i:02d}" for i in range(1, 31)])
        self.assertEqual([c["number"] for c in oracle.DECK], list(range(1, 31)))
        counts = {cat: len(cards) for cat, cards in oracle.BY_CATEGORY.items()}
        self.assertEqual(counts, {"christmas": 30})
        self.assertEqual(oracle.POSITIONS, [{"id": "christmas", "nameEn": "Christmas", "nameTh": "คริสต์มาส"}])
        first, last = oracle.DECK[0], oracle.DECK[-1]
        self.assertEqual((first["nameEn"], first["nameTh"]), ("Star on the Treetop", "ดาวบนยอดต้นสน"))
        self.assertEqual((last["nameEn"], last["nameTh"]), ("Christmas Morning", "รุ่งเช้าวันคริสต์มาส"))
        self.assertEqual(oracle.BY_ID["oracle-xmas-05"]["meaningTh"],
                         "โอกาสอยู่ตรงหน้าแล้ว แต่เธอต้องกล้าลงมือแกะมันเอง")
        scores = {c["score"] for c in oracle.DECK}
        self.assertTrue(scores <= {2, 1, 0, -0.5})
        self.assertGreater(len(scores), 2)
        for card in oracle.DECK:
            self.assertTrue(card["nameEn"] and card["nameTh"] and card["meaningEn"] and card["meaningTh"])
            self.assertEqual(card["textEn"], card["meaningEn"])
            self.assertEqual(card["textTh"], card["meaningTh"])

    def test_feeling_time_deck_is_kept_aside_and_restorable(self):
        kept = oracle.THEMES["feeling-time"]
        self.assertEqual(len(kept["cards"]), 37)
        self.assertEqual([c["id"] for c in kept["cards"]], [f"oracle-{i:02d}" for i in range(1, 38)])
        counts = {}
        for c in kept["cards"]:
            counts[c["category"]] = counts.get(c["category"], 0) + 1
        self.assertEqual(counts, {"time": 8, "emotion": 19, "words": 10})
        self.assertEqual(kept["back"], "card-back")
        for card in kept["cards"]:
            self.assertTrue((ROOT / "static" / "oracle" / f"{card['id']}.webp").is_file())
            self.assertTrue((ROOT / "static" / "oracle" / f"{card['id']}-thumb.webp").is_file())
        self.assertFalse({c["id"] for c in kept["cards"]} & {c["id"] for c in oracle.DECK})
        for card in kept["cards"]:
            self.assertTrue(card["nameEn"] and card["nameTh"])
            self.assertTrue(card["meaningEn"] and card["meaningTh"])
            self.assertTrue(card["textEn"] and card["textTh"])
            self.assertGreaterEqual(len(card["textTh"]), 40)
            self.assertGreaterEqual(len(card["textEn"]), 40)
            self.assertNotIn("الخطوة", card["textTh"])
            self.assertNotIn("swearing", card["textTh"])
            banned = (
                "คุยทับ", "ความจริงที่จืดกว่า",
                "เรื่องนี้เป็นทางยาว ไกลกว่าหนึ่งปี",
                "อยู่บนนาฬิกาที่ยาวกว่า", "คลี่คลายเป็นฤดูกาล",
                "การรั่วของเวลา", "การไร้เกราะ", "เดินหลับ",
                "เรื่องที่ยืมมา", "เมื่อพื้นจริง ๆ", "วางเท้าใต้ฝัน",
                "ความซื่อจะเจ็บ", "งานที่ซื่อ", "จิตกำลังซ้อม",
                "ระบบประสาท", "ตกผล", "จุดโหวง",
            )
            blob = " ".join(card[k] for k in ("nameTh", "meaningTh", "textTh"))
            for phrase in banned:
                self.assertNotIn(phrase, blob, f"{card['id']} still has {phrase!r}")

    def test_assets_exist_and_are_lightweight(self):
        static = ROOT / "static" / "oracle"
        sizes = []
        for card in oracle.DECK:
            full = static / f"{card['id']}.webp"
            thumb = static / f"{card['id']}-thumb.webp"
            self.assertTrue(full.is_file(), full)
            self.assertTrue(thumb.is_file(), thumb)
            self.assertLessEqual(full.stat().st_size, 60 * 1024, full)
            self.assertLessEqual(thumb.stat().st_size, 16 * 1024, thumb)
            self.assertGreater(thumb.stat().st_size, 2 * 1024)
            sizes.append(full.stat().st_size)
            self.assertEqual(oracle.image_path(card["id"]), f"/oracle/{card['id']}.webp?v={oracle.IMAGE_VERSION}")
            self.assertEqual(oracle.thumb_path(card["id"]), f"/oracle/{card['id']}-thumb.webp?v={oracle.THUMB_VERSION}")
        self.assertLess(sum(sizes), 2_000_000)
        self.assertEqual(oracle.back_path(), f"/oracle/card-back-xmas.webp?v={oracle.BACK_VERSION}")
        self.assertEqual(oracle.back_thumb_path(), f"/oracle/card-back-xmas-thumb.webp?v={oracle.BACK_VERSION}")
        for name in ("card-back-xmas.webp", "card-back-xmas-thumb.webp", "card-back.webp", "card-back-thumb.webp"):
            path = static / name
            self.assertTrue(path.is_file(), path)
            self.assertLess(path.stat().st_size, 40 * 1024)

    def test_draw_is_three_distinct_cards_from_the_full_deck(self):
        seen = set()
        leans = set()
        same_category = False
        for _ in range(400):
            cards = oracle.draw()
            self.assertEqual(len(cards), 3)
            ids = [c["id"] for c in cards]
            self.assertEqual(len(set(ids)), 3)
            self.assertTrue(all(i in oracle.BY_ID for i in ids))
            self.assertTrue(all(c["reversed"] is False for c in cards))
            self.assertTrue(all(c["image"] == oracle.image_path(c["id"]) for c in cards))
            cats = [c["category"] for c in cards]
            self.assertTrue(all(cat in oracle.CATEGORIES for cat in cats))
            if len(set(cats)) < 3:
                same_category = True
            for c in cards:
                self.assertEqual(c["position"], c["category"])
                self.assertEqual(c["positionTh"], oracle.CATEGORIES[c["category"]]["th"])
                self.assertEqual(c["positionEn"], oracle.CATEGORIES[c["category"]]["en"])
                self.assertEqual(c["categoryTh"], oracle.CATEGORIES[c["category"]]["th"])
                self.assertEqual(c["categoryEn"], oracle.CATEGORIES[c["category"]]["en"])
            seen.update(ids)
            leans.add(oracle.verdict(cards))
        self.assertEqual(seen, {c["id"] for c in oracle.DECK})
        self.assertTrue(same_category)
        self.assertTrue(leans <= {"yes", "likely", "not_yet", "unlikely", "no"})
        self.assertGreaterEqual(len(leans), 2)

    def test_not_yet_time_blocks_a_clear_yes(self):
        # Feeling Time rule, kept for when that theme is restored.
        time_c = oracle.ALL_BY_ID["oracle-08"]  # Not Yet Time
        feel = oracle.ALL_BY_ID["oracle-26"]    # Happiness (+2)
        words = oracle.ALL_BY_ID["oracle-30"]
        cards = [
            {**oracle.public_card(time_c), "position": "time"},
            {**oracle.public_card(feel), "position": "emotion"},
            {**oracle.public_card(words), "position": "words"},
        ]
        self.assertEqual(oracle.verdict(cards), "not_yet")


    def test_result_cards_omit_oracle_meanings(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('${oracleCard ? "" : `<span class="tcard-meaning">${escapeHtml(meaning)}</span>`}', js)
        self.assertIn('${oracleCard ? "" : `<small class="tcard-sub">${escapeHtml(sub)}</small>`}', js)

    def test_category_labels_are_short_thai(self):
        self.assertEqual(oracle.HEADING_TH, "ไพ่ออราเคิล 3 ใบ")
        self.assertEqual(oracle.HEADING_EN, "3 oracle cards")
        self.assertEqual(oracle.CATEGORIES, {"christmas": {"en": "Christmas", "th": "คริสต์มาส"}})
        ft = oracle.FEELING_TIME_CATEGORIES
        self.assertEqual(ft["time"]["th"], "เวลา")
        self.assertEqual(ft["emotion"]["th"], "อารมณ์")
        self.assertEqual(ft["words"]["th"], "คำพูด")
        self.assertEqual(ft["time"]["en"], "Time")
        self.assertEqual(ft["emotion"]["en"], "Emotion")
        self.assertEqual(ft["words"]["en"], "Words")

    def test_christmas_prompt_has_no_feeling_time_rules(self):
        for n in (1, 2, 3):
            system, user = app.build_oracle_prompt("น้ำเพชร", "", "เขาจะกลับมาไหม", "th", oracle.draw(n))
            self.assertIn("30-card Christmas oracle", system)
            self.assertIn("English titles only", system)
            self.assertNotIn("37-card", system)
            for phrase in ("Time / Emotion / Words", "Not Yet Time", "Time Will Tell",
                           "เวลา / อารมณ์ / คำพูด", "Christmas / คริสต์มาส"):
                self.assertNotIn(phrase, user)
                self.assertNotIn(phrase, system)

    def test_christmas_reading_omits_the_repeated_category_label(self):
        cards = [oracle._drawn(c) for c in oracle.DECK[:3]]
        th = oracle.fallback_reading("น้ำเพชร", "เขาจะกลับมาไหม", "", "", cards, "th")
        en = oracle.fallback_reading("Nam", "Will he come back?", "", "", cards, "en")
        for text in (th, en):
            self.assertNotIn("(คริสต์มาส)", text)
            self.assertNotIn("(Christmas)", text)
        for c in cards:
            self.assertNotIn(f"«{c['nameTh']}»", th)
            self.assertNotIn(f"“{c['nameEn']}”", en)
            self.assertIn(c["meaningTh"], th)
            self.assertIn(c["meaningEn"], en)
            self.assertNotIn(c["nameTh"], th)
            self.assertNotIn(c["nameEn"], en)
        # Feeling Time no longer cites the card or its category in the reading text.
        # The prompt still receives the category, so a restored theme can use it.
        ft = [oracle._drawn(oracle.ALL_BY_ID["oracle-01"]),
              oracle._drawn(oracle.ALL_BY_ID["oracle-09"]),
              oracle._drawn(oracle.ALL_BY_ID["oracle-29"])]
        ft_th = oracle.fallback_reading("น้ำเพชร", "เขาจะกลับมาไหม", "", "", ft, "th")
        ft_en = oracle.fallback_reading("Nam", "Will he come back?", "", "", ft, "en")
        self.assertNotIn("(เวลา)", ft_th)
        self.assertNotIn("(Time)", ft_en)
        self.assertNotIn("«ภายในหนึ่งวัน»", ft_th)
        self.assertNotIn("“Within a Day”", ft_en)
        for c in ft:
            self.assertIn(c["meaningTh"], ft_th)
            self.assertIn(c["meaningEn"], ft_en)
        line = oracle.prompt_lines(ft)
        self.assertIn("Time / เวลา", line)

    def test_reading_view_hides_christmas_category_kicker(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('const pos = (c.category === "christmas")', js)
        self.assertIn('${pos ? `<span class="tcard-pos">${escapeHtml(pos)}</span>` : ""}', js)


class Reading(unittest.TestCase):
    def setUp(self):
        self.old = app.SERVICE
        app.SERVICE = billing.CreditService(billing.JsonStore(tempfile.mkdtemp(prefix="moon-orc-")))

    def tearDown(self):
        app.SERVICE = self.old

    def test_generate_uses_oracle_spread_and_ignores_planted_cards(self):
        params = app.parse_reading_request({**BASE, "cards": [{"id": "oracle-01"}, {"id": "major-00"}]})
        self.assertEqual(params["deck"], "oracle")
        result = app.generate_reading(params)
        self.assertEqual(result["deck"], "oracle")
        cards = result["tarot"]["cards"]
        self.assertEqual(len(cards), 3)
        ids = [c["id"] for c in cards]
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(all(i.startswith("oracle-") and i in oracle.BY_ID for i in ids))
        self.assertNotEqual(ids, ["oracle-01", "major-00"])
        self.assertTrue(all(c["category"] in oracle.CATEGORIES for c in cards))
        self.assertEqual(result["tarot"]["headingTh"], "ไพ่ออราเคิล 3 ใบ")
        self.assertEqual(result["tarot"]["headingEn"], "3 oracle cards")
        self.assertIn(result["reading"], [result["reading"]])  # non-empty
        self.assertTrue(result["reading"])
        self.assertEqual(result["premium"]["kind"], "oracle")
        self.assertEqual(result["premium"]["numbers"], [])

    def test_unknown_deck_rejected(self):
        with self.assertRaises(ValueError):
            app.parse_reading_request({**BASE, "deck": "poker"})

    def test_default_deck_is_still_tarot(self):
        body = {k: v for k, v in BASE.items() if k != "deck"}
        params = app.parse_reading_request(body)
        self.assertEqual(params["deck"], "tarot")
        result = app.generate_reading(params)
        self.assertEqual(result["deck"], "tarot")
        self.assertTrue(all(not c["id"].startswith("oracle-") for c in result["tarot"]["cards"]))

    def test_credits_match_tarot_and_own_oracle_is_rejected(self):
        vid = VISITOR
        with mock.patch.object(app, "llm_generate", return_value=("AI oracle", {})):
            first = app.paid_reading(BASE, vid)
        self.assertEqual(first["deck"], "oracle")
        self.assertEqual(first["charge"], {"kind": "free", "charged": True})
        with self.assertRaises(ValueError):
            app.paid_reading({**BASE, "cards": [{"id": "major-00", "reversed": False}]}, vid, own=True)
        # Free preview already used; paid credit required, same wallet as tarot.
        order = app.SERVICE.create_order(vid, 15)
        app.SERVICE.approve(order["code"])
        with mock.patch.object(app, "llm_generate", return_value=("AI oracle 2", {})):
            second = app.paid_reading(BASE, vid)
        self.assertEqual(second["charge"], {"kind": "paid", "charged": True})
        self.assertEqual(app.SERVICE.balance(vid)["credits"], 0)
        with mock.patch.object(app, "llm_generate", return_value=("AI tarot", {})):
            with self.assertRaises(billing.PaymentError) as ctx:
                app.paid_reading({"name": "A", "birthDate": "2006-07-07", "topic": "love", "lang": "th"}, vid)
        self.assertEqual(ctx.exception.status, 402)

    def test_template_fallback_is_free(self):
        with mock.patch.object(app, "llm_generate", return_value=None):
            result = app.paid_reading(BASE, VISITOR + "1")
        self.assertEqual(result["source"], "template")
        self.assertFalse(result["charge"]["charged"])
        self.assertTrue(app.SERVICE.balance(VISITOR + "1")["freeAvailable"])


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.old = app.SERVICE
        app.SERVICE = billing.CreditService(billing.JsonStore(tempfile.mkdtemp(prefix="moon-orc-http-")))
        self.fast = mock.patch.object(app.accounts, "PBKDF2_ITERATIONS", 2000)
        self.fast.start()
        for lim in (app.accounts.SIGNUP_BY_IP, app.accounts.SIGNUP_GLOBAL):
            lim._hits.clear()
        self.cookie = None

    def tearDown(self):
        self.fast.stop()
        app.SERVICE = self.old

    def req(self, method, path, payload=None, cookie=True, raw=False):
        import urllib.error
        import urllib.request
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"X-Visitor-Id": VISITOR}
        if data:
            headers["Content-Type"] = "application/json"
        if cookie and self.cookie:
            headers["Cookie"] = self.cookie
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r) as resp:
                body = resp.read()
                if raw:
                    return resp.status, body, resp.headers
                return resp.status, json.loads(body or b"{}"), resp.headers
        except urllib.error.HTTPError as e:
            body = e.read()
            if raw:
                return e.code, body, e.headers
            return e.code, json.loads(body or b"{}"), None

    def signup(self):
        code, _, headers = self.req("POST", "/api/auth/signup", {"username": "oracle_tester", "password": "moon-pass-123"})
        self.assertEqual(code, 201)
        self.cookie = headers.get("Set-Cookie").split(";")[0]

    def test_oracle_catalog_is_not_public(self):
        code, data, _ = self.req("GET", "/api/oracle")
        self.assertEqual(code, 200)
        self.assertEqual(data.get("ok"), True)
        self.assertEqual(data.get("back"), oracle.back_path())
        self.assertNotIn("cards", data)
        self.assertNotIn("count", data)
        blob = json.dumps(data, ensure_ascii=False)
        for card in oracle.DECK:
            self.assertNotIn(card["id"], blob)
            self.assertNotIn(card["nameTh"], blob)
            self.assertNotIn(card["nameEn"], blob)
        status, body, headers = self.req("GET", "/oracle", raw=True)
        html = body.decode()
        self.assertEqual(status, 404)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("Page not found", html)
        self.assertNotIn("ไพ่ออราเคิลถามจันทร์ 37 ใบ", html)
        self.assertNotIn("ไพ่ออราเคิลคริสต์มาส", html)
        for card in oracle.DECK:
            self.assertNotIn(card["nameTh"], html)
            self.assertNotIn(f'id="{card["id"]}"', html)
        # Directory must not list the card files.
        self.assertNotIn(".webp", html)
        self.assertIn("CeGm1Qc04OUh2c-3fS746cp97VAdIWcOUM2xhsbnaEk", (ROOT / "static" / "index.html").read_text(encoding="utf-8"))

    def test_assets_are_immutable(self):
        cid = oracle.DECK[0]["id"]
        for path in (oracle.image_path(cid), oracle.thumb_path(cid), oracle.back_path(), "/oracle/card-back.webp?v=1"):
            status, body, headers = self.req("GET", path, raw=True)
            self.assertEqual(status, 200, path)
            self.assertEqual(headers.get("Cache-Control"), "public, max-age=31536000, immutable")
            self.assertIn("image/webp", headers.get("Content-Type", ""))
            self.assertGreater(len(body), 2000)

    def test_reading_http_flow_and_planted_cards_ignored(self):
        self.signup()
        planted = {**BASE, "cards": [{"id": "oracle-01"}, {"id": "oracle-02"}, {"id": "oracle-03"}]}
        with mock.patch.object(app, "llm_generate", return_value=("AI oracle http", {})):
            code, data, _ = self.req("POST", "/api/reading", planted)
        self.assertEqual(code, 200)
        self.assertEqual(data["deck"], "oracle")
        ids = [c["id"] for c in data["tarot"]["cards"]]
        self.assertEqual(len(ids), 3)
        # Server randomization: planted identities must not be trusted.
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(all(i.startswith("oracle-") and i in oracle.BY_ID for i in ids))
        self.assertTrue(all(c["category"] in oracle.CATEGORIES for c in data["tarot"]["cards"]))
        self.assertTrue(all(c["image"] == oracle.image_path(c["id"]) for c in data["tarot"]["cards"]))
        self.assertEqual(data["charge"]["kind"], "free")

    def test_homepage_has_pick_ui_and_does_not_lose_verification(self):
        status, body, _ = self.req("GET", "/", raw=True)
        html = body.decode()
        self.assertEqual(status, 200)
        self.assertIn('name="google-site-verification" content="CeGm1Qc04OUh2c-3fS746cp97VAdIWcOUM2xhsbnaEk"', html)
        self.assertIn('id="pick-table"', html)
        self.assertIn('id="deck-oracle"', html)
        self.assertIn("มีไพ่อยู่แล้ว", html)
        self.assertIn('class="choice-grid"', html)
        self.assertIn('data-choice="tarot"', html)
        self.assertIn('data-choice="own"', html)
        self.assertIn('id="deck-oracle"', html)
        self.assertIn('data-choice="oracle"', html)  # The Cue opens inline on the homepage
        self.assertNotIn('href="/the-cue"', html)
        self.assertIn('id="cue-panel"', html)
        self.assertIn('id="cue-fan"', html)
        self.assertIn('class="pick-table cue-inline"', html)
        self.assertIn("เลือกไพ่ 1 ใบ", html)
        self.assertIn('data-choice="celtic"', html)
        self.assertEqual(html.count('data-choice="'), 4)  # 2x2: tarot, own, The Cue, Celtic Cross
        self.assertLess(html.index('id="deck-tarot"'), html.index('id="mode-own"'))
        self.assertLess(html.index('id="mode-own"'), html.index('id="deck-oracle"'))
        self.assertNotIn('deck-btn-wide', html)
        self.assertIn("สำรับ 78 ใบ", html)
        self.assertNotIn('id="mode-draw"', html)
        self.assertNotIn('class="mode-switch"', html)
        self.assertNotIn('id="hero-own-link"', html)
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function setChoice", js)
        self.assertIn('if (choice === "own")', js)
        self.assertIn('if (choice === "oracle")', js)
        self.assertIn("setCueOpen(true)", js)
        self.assertNotIn("fields.hidden = on", js)
        self.assertIn("function preferredCue", js)
        self.assertNotIn("ownBtn.hidden", js)
        self.assertIn('modeDraw: "เลือกไพ่"', js)
        self.assertIn('modeDrawSub: "แตะเลือก 1–5 ใบ"', js)
        self.assertIn('modeDraw: "Pick cards"', js)
        self.assertIn('modeDrawSub: "Tap 1–5 cards"', js)
        self.assertIn('deck: ownMode ? "tarot" : state.deckKind', js)
        self.assertIn("pickTitle: (n) =>", js)
        self.assertNotIn("pickHint", js)
        self.assertNotIn('id="pick-hint"', html)
        self.assertNotIn("class=\"pick-hint\"", html)
        self.assertIn("cardCount: 3", js)
        self.assertIn("cardCount: follow ? state.followCount : state.cardCount", js)
        self.assertIn('id="card-count"', html)
        self.assertIn('data-count="1"', html)
        self.assertIn('data-count="2"', html)
        self.assertIn('data-count="3"', html)
        self.assertIn("function setCardCount", js)
        for phrase in ("สุ่มไพ่จริง", "ไม่ใช่ใบที่เห็นตอนคว่ำ", "คว่ำหน้า", "สุ่มไพ่ให้ตอนเปิด",
                       "the Moon draws the actual cards", "not the backs you see now",
                       "facedown cards", "Pick 3 facedown"):
            self.assertNotIn(phrase, html)
            self.assertNotIn(phrase, js)
        self.assertNotIn("heroLede: \"ดูดวงไพ่ทาโรต์ 3 ใบ ตอบตรง ๆ + โปรไฟล์", js)
        self.assertNotIn('href="/oracle"', html)
        self.assertNotIn('href="/oracle#', js)
        self.assertIn('cardBack: "/oracle/card-back.webp?v=1"', js)
        self.assertIn('oracleBack: "/oracle/card-back-xmas.webp?v=2"', js)
        self.assertIn("state.oracleBack = data.back;", js)
        for phrase in ("จั่วหนึ่งใบต่อชุด", "หมวดละ 1 ใบ", "อย่างละใบ", "one from each group", "one card from each"):
            self.assertNotIn(phrase, html)
            self.assertNotIn(phrase, js)
        self.assertIn("เปิดได้ฟรีวันละ 3 ครั้ง ไม่ใช้คำถามจากแพ็กเกจ", html)
        self.assertIn("It is free, 3 draws a day, and uses no purchased questions.", js)
        self.assertIn('id="oracle-theme"', html)
        self.assertIn('<small data-i18n="deckOracleSub">The Cue · ฟรีถึง 7 ม.ค.</small>', html)
        self.assertIn('data-i18n="oracleTheme">ไพ่ออราเคิลคริสต์มาส 30 ใบ</p>', html)
        self.assertIn('deckOracleSub: "The Cue · ฟรีถึง 7 ม.ค."', js)
        self.assertIn('oracleTheme: "ไพ่ออราเคิลคริสต์มาส 30 ใบ"', js)
        self.assertIn('deckOracleSub: "The Cue · free until Jan 7"', js)
        self.assertIn('oracleTheme: "Christmas oracle · 30 cards"', js)
        self.assertIn('deckOracle: "ไพ่ออราเคิล 30 ใบ"', js)
        self.assertIn('deckOracle: "Oracle · 30 cards"', js)
        self.assertIn('faqQOracle: "What is the 30-card oracle?"', js)
        for blob in (html, js):
            self.assertNotIn("Feeling Time", blob)
            self.assertNotIn("37 ใบ", blob)
            self.assertNotIn("37-card", blob)
        self.assertIn("theme.hidden = state.cueOpen || state.deckKind !== \"oracle\"", js)
        css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
        grid = css[css.index(".choice-grid"):css.index(".deck-btn {")]
        self.assertIn("grid-template-columns: 1fr 1fr", grid)
        self.assertNotIn(".choice-grid > .deck-btn-wide", css)
        self.assertIn("overflow: visible", css[css.index(".deck-btn b"):css.index(".oracle-theme")])
        btn = css[css.index(".deck-btn {"):css.index(".deck-btn b")]
        self.assertIn("text-align: center", btn)
        self.assertIn("align-content: center", btn)
        self.assertNotIn("text-align: left", btn)
        self.assertNotIn("align-content: start", btn)
        self.assertIn('modeOwn: "Use my own cards"', js)
        self.assertNotIn('modeOwn: "I already drew"', js)
        self.assertIn('modeOwn: "มีไพ่อยู่แล้ว"', js)
        self.assertIn('modeOwnSub: "เลือกไพ่จากสำรับ 1-12 ใบ"', js)
        self.assertIn('modeOwnSub: "Pick 1–12 cards from the deck"', js)
        self.assertIn("เลือกไพ่จากสำรับ 1-12 ใบ", html)
        self.assertNotIn("เลือกไพ่ที่คุณเปิดจากสำรับคุณ 1–5 ใบ", html)
        self.assertNotIn("1–5 cards you drew from your deck", js)
        # Personal details and the question come before the card choice in source order.
        order = [
            'id="name"', 'id="birthDate"', 'id="birthTime"',
            'id="question"', 'id="details"', 'class="choice-grid"',
            'id="cue-panel"', 'id="pick-table"', 'id="own-picker"', 'id="submit-btn"',
        ]
        positions = [html.index(token) for token in order]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn('name="topic"', html)
        self.assertNotIn('id="topics"', html)
        self.assertNotIn("หัวข้อที่อยากรู้", html)
        self.assertIn('id="name" maxlength="80" required', html)
        self.assertIn('id="birthDate" required', html)
        self.assertNotIn('id="birthTime" required', html)
        self.assertNotIn('id="question" required', html)


if __name__ == "__main__":
    unittest.main()
