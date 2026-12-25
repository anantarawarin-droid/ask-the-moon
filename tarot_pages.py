"""Server-rendered, crawlable tarot meaning pages: /tarot and /tarot/<slug>.

Card names and images come from tarot.DECK; the long Thai meanings live in
tarot_meanings.py. Pages are plain HTML (no JS needed) so search engines can
read them. Reading logic and randomness are not touched here.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any

import tarot
from tarot_meanings import MEANINGS
from tarot_meanings_en import MEANINGS as MEANINGS_EN

SITE = "https://foolmoon.lol"
STATIC = Path(__file__).resolve().parent / "static"
_IMG_SIZE: dict[str, tuple[int, int]] = {}


def _fit_len(base: str, pads: list[str], lo: int, hi: int) -> str:
    """Pick the longest of base+pad that stays within lo–hi characters."""
    candidates = [base] + [base + pad for pad in pads]
    in_range = [c for c in candidates if lo <= len(c) <= hi]
    if in_range:
        return max(in_range, key=len)
    under = [c for c in candidates if len(c) <= hi]
    return max(under, key=len) if under else min(candidates, key=len)


def card_title(th: str, en: str) -> str:
    return _fit_len(
        f"ความหมายไพ่{th} ({en})",
        [
            " ไพ่ทาโรต์ ปกติ กลับหัว | ถามจันทร์",
            " ไพ่ทาโรต์ออนไลน์ | ถามจันทร์",
            " ไพ่ทาโรต์ | ถามจันทร์",
            " | ถามจันทร์",
        ],
        60,
        70,
    )


def card_description(th: str, en: str) -> str:
    return _fit_len(
        f"ความหมายไพ่{th} ({en}) ไพ่ทาโรต์ทั้งปกติและกลับหัว แนวทางความรัก การงาน และการเงิน อ่านภาษาไทยแล้วถามไพ่ออนไลน์ได้ที่ถามจันทร์",
        [" สมัครฟรี ถามฟรี 1 ข้อ", " ใช้เป็นแนวทาง", " เป็นแนวทาง"],
        150,
        160,
    )


def _webp_size(path: Path) -> tuple[int, int]:
    """Read canvas width/height from a WebP file without Pillow (not installed on Render)."""
    data = path.read_bytes()
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a webp")
    i, n = 12, len(data)
    while i + 8 <= n:
        tag = data[i:i + 4]
        size = int.from_bytes(data[i + 4:i + 8], "little")
        payload = data[i + 8:i + 8 + size]
        if tag == b"VP8X" and len(payload) >= 10:
            return (1 + int.from_bytes(payload[4:7], "little"),
                    1 + int.from_bytes(payload[7:10], "little"))
        if tag == b"VP8 " and len(payload) >= 10:
            start = 3 if payload[3:6] == b"\x9d\x01\x2a" else 0
            if payload[start:start + 3] != b"\x9d\x01\x2a":
                raise ValueError("bad VP8 frame")
            w = int.from_bytes(payload[start + 3:start + 5], "little") & 0x3FFF
            h = int.from_bytes(payload[start + 5:start + 7], "little") & 0x3FFF
            return w, h
        if tag == b"VP8L" and len(payload) >= 5 and payload[0] == 0x2F:
            bits = int.from_bytes(payload[1:5], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        i = i + 8 + size + (size & 1)
    raise ValueError("no VP8 chunk")


def card_image_size(card_id: str) -> tuple[int, int]:
    if card_id not in _IMG_SIZE:
        path = STATIC / "tarot" / f"{card_id}.webp"
        try:
            _IMG_SIZE[card_id] = _webp_size(path)
        except Exception:
            _IMG_SIZE[card_id] = (300, 518)
    return _IMG_SIZE[card_id]

SUIT_ORDER = [
    ("major", "ไพ่ชุดใหญ่ (Major Arcana)", "22 ใบ ว่าด้วยบทเรียนสำคัญและจุดเปลี่ยนของชีวิต"),
    ("wands", "ชุดไม้เท้า (Wands)", "ธาตุไฟ: แรงบันดาลใจ ความกล้า การลงมือทำ"),
    ("cups", "ชุดถ้วย (Cups)", "ธาตุน้ำ: ความรัก อารมณ์ ความสัมพันธ์"),
    ("swords", "ชุดดาบ (Swords)", "ธาตุลม: ความคิด การสื่อสาร ความขัดแย้ง"),
    ("pentacles", "ชุดเหรียญ (Pentacles)", "ธาตุดิน: เงิน งาน ความมั่นคง"),
]
EN_SUIT_ORDER = [
    ("major", "Major Arcana", "22 cards about the big lessons and turning points of a life"),
    ("wands", "Wands", "Fire: drive, courage, and the will to begin"),
    ("cups", "Cups", "Water: love, feeling, and relationships"),
    ("swords", "Swords", "Air: thought, truth, and conflict"),
    ("pentacles", "Pentacles", "Earth: money, work, and what lasts"),
]


def slugify(name_en: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name_en.lower()).strip("-")


def short_th(card: dict[str, Any]) -> str:
    return re.sub(r"\s*\(.*\)$", "", card["nameTh"])


CARDS = list(tarot.DECK)
BY_SLUG = {slugify(c["nameEn"]): c for c in CARDS}
SLUGS = [slugify(c["nameEn"]) for c in CARDS]
PATHS = ["/tarot"] + [f"/tarot/{s}" for s in SLUGS]
EN_PATHS = ["/en/tarot"] + [f"/en/tarot/{s}" for s in SLUGS]

# Saved preference wins over ?lang=, matching the homepage. With neither, stay on this URL
# (Thai pages stay Thai for crawlers). A bare ?lang= is remembered, the way the homepage does it.
LANG_CHOICE_JS = """
function meaningLangChoice(here, saved, search) {
  var param = "";
  try { param = String(new URLSearchParams(search || "").get("lang") || "").toLowerCase(); }
  catch (e) { param = ""; }
  var remembered = (saved === "en" || saved === "th") ? saved : "";
  var fromUrl = (param === "en" || param === "th") ? param : "";
  var chosen = remembered || fromUrl;
  var persist = (!remembered && fromUrl) ? fromUrl : "";
  var go = (chosen && chosen !== here) ? chosen : "";
  return { persist: persist, go: go };
}
"""


def parse_meaning_route(route: str) -> tuple[str, str] | None:
    """(lang, slug) for a meaning page. slug is '' on the index. None for images and unknown paths."""
    if route == "/tarot":
        return ("th", "")
    if route == "/en/tarot":
        return ("en", "")
    for lang, prefix in (("en", "/en/tarot/"), ("th", "/tarot/")):
        if route.startswith(prefix):
            slug = route[len(prefix):]
            if slug in BY_SLUG:
                return (lang, slug)
    return None


def meaning_paths(path: str) -> tuple[str, str]:
    """Thai and English URLs for one meaning page."""
    if path == "/en/tarot" or path.startswith("/en/tarot/"):
        en = path
        th = "/tarot" + path[len("/en/tarot"):]
    else:
        th = path
        en = "/en" + path
    return th, en


def card_title_en(name: str) -> str:
    return f"{name}: Upright & Reversed Tarot Meaning | Ask the Moon"


def card_description_en(name: str) -> str:
    return (
        f"{name} tarot meaning in English: upright and reversed, with guidance for love, work, and money. "
        "Read the card, then ask your question at Ask the Moon."
    )


def group_of(card: dict[str, Any]) -> str:
    return "major" if card["id"].startswith("major") else card["id"].split("-")[0]


def _e(s: str) -> str:
    return html.escape(s, quote=True)


def _asset_v(name: str) -> str:
    return hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:10]


def _versioned_image(image: str) -> str:
    name = image.split("?", 1)[0].lstrip("/")
    if name in {"og-image.jpg", "og-image.png"} and (STATIC / name).is_file():
        return f"/{name}?v={_asset_v(name)}"
    return image


def _norm_lang(lang: str) -> str:
    return "en" if str(lang or "").lower().startswith("en") else "th"


def _boot(here: str, th_path: str, en_path: str) -> str:
    urls = json.dumps({"th": th_path, "en": en_path}, ensure_ascii=False)
    return (
        "<script>\n"
        + LANG_CHOICE_JS
        + "(function () {\n"
        + f"  var here = {json.dumps(here)};\n"
        + f"  var urls = {urls};\n"
        + """  var saved = null;
  try { saved = localStorage.getItem("duang-lang"); } catch (e) {}
  var choice = meaningLangChoice(here, saved, location.search);
  if (choice.persist) {
    try { localStorage.setItem("duang-lang", choice.persist); } catch (e) {}
  }
  if (choice.go) location.replace(urls[choice.go]);
})();
document.addEventListener("click", function (event) {
  var a = event.target.closest("[data-set-lang]");
  if (!a) return;
  try { localStorage.setItem("duang-lang", a.getAttribute("data-set-lang")); } catch (e) {}
});
</script>
"""
    )


def _lang_switch(lang: str, th_path: str, en_path: str) -> str:
    th_on = " is-on" if lang != "en" else ""
    en_on = " is-on" if lang == "en" else ""
    return (
        f'<nav class="m-lang" aria-label="Language">'
        f'<a href="{_e(th_path)}" data-set-lang="th" class="m-lang-btn{th_on}">ไทย</a>'
        f'<a href="{_e(en_path)}" data-set-lang="en" class="m-lang-btn{en_on}">EN</a>'
        f"</nav>"
    )


def _head(title: str, desc: str, path: str, image: str, ld: list[dict[str, Any]], lang: str = "th") -> str:
    lang = _norm_lang(lang)
    url = SITE + path
    image = _versioned_image(image)
    th_path, en_path = meaning_paths(path)
    lds = "\n".join(
        f'  <script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in ld
    )
    html_lang = "en" if lang == "en" else "th"
    locale = "en_US" if lang == "en" else "th_TH"
    alt_locale = "th_TH" if lang == "en" else "en_US"
    site_name = "Ask the Moon · foolmoon.lol" if lang == "en" else "ถามจันทร์ · foolmoon.lol"
    brand = "Ask the Moon" if lang == "en" else "ถามจันทร์"
    # Phones use the short label so the pill stays one line and the same height as the language toggle.
    if lang == "en":
        ask_html = '<span class="m-ask-full">Ask the cards</span><span class="m-ask-short">Ask</span>'
    else:
        ask_html = "ถามไพ่"
    ask_href = "/?lang=en#oracle" if lang == "en" else "/#oracle"
    body = ' class="lang-en"' if lang == "en" else ""
    return f"""<!DOCTYPE html>
<html lang="{html_lang}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
  <meta name="theme-color" content="#0a0614" />
  <title>{_e(title)}</title>
  <meta name="description" content="{_e(desc)}" />
  <link rel="canonical" href="{url}" />
  <link rel="alternate" hreflang="th" href="{SITE}{_e(th_path)}" />
  <link rel="alternate" hreflang="en" href="{SITE}{_e(en_path)}" />
  <link rel="alternate" hreflang="x-default" href="{SITE}{_e(th_path)}" />
  <meta property="og:type" content="article" />
  <meta property="og:site_name" content="{site_name}" />
  <meta property="og:locale" content="{locale}" />
  <meta property="og:locale:alternate" content="{alt_locale}" />
  <meta property="og:url" content="{url}" />
  <meta property="og:title" content="{_e(title)}" />
  <meta property="og:description" content="{_e(desc)}" />
  <meta property="og:image" content="{SITE}{image}" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content="{_e(title)}" />
  <meta name="twitter:description" content="{_e(desc)}" />
  <meta name="twitter:image" content="{SITE}{image}" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Lora:ital,wght@0,500;0,600;0,700;1,500&family=Source+Sans+3:ital,wght@0,400;0,500;0,600;0,700;1,400&family=Cinzel:wght@400;600&family=Cormorant+Garamond:wght@500;600&family=Noto+Sans+Thai:wght@400;500;600;700&family=Noto+Serif+Thai:wght@500;600;700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/meanings.css?v={_asset_v('meanings.css')}" />
  <link rel="icon" href="/favicon.ico" sizes="any">
  <link rel="icon" type="image/svg+xml" href="/favicon.svg">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
{lds}
  {_boot(lang, th_path, en_path)}
</head>
<body{body}>
  <header class="m-top">
    <a class="m-brand" href="/"><img src="/favicon.svg" alt="" width="34" height="34" /> <span>{brand}</span></a>
    <div class="m-tools">
      {_lang_switch(lang, th_path, en_path)}
      <a class="m-ask" href="{ask_href}">{ask_html}</a>
    </div>
  </header>
  <main class="m-main">
"""


def _foot(lang: str) -> str:
    if lang == "en":
        return """  </main>
  <footer class="m-foot">
    <p>These meanings were written by Ask the Moon as a guide for reading the cards. They are not medical, legal, or financial advice.</p>
    <p>Card art: the Rider-Waite-Smith deck (1909), drawn by Pamela Colman Smith · public domain, via Wikimedia Commons.</p>
    <!--PROVIDER_CONTACT-->
    <p><a href="/?lang=en">Home</a> · <a href="/en/tarot">All 78 tarot meanings</a> · <a href="/privacy">Privacy</a> · <a href="/terms">Terms</a> · <a href="/refund">Refund Policy</a></p>
  </footer>
</body>
</html>
"""
    return """  </main>
  <footer class="m-foot">
    <p>ความหมายไพ่เขียนโดยถามจันทร์ เพื่อเป็นแนวทางในการอ่านไพ่ ไม่ใช่คำแนะนำทางการแพทย์ กฎหมาย หรือการเงิน</p>
    <p>ภาพไพ่: สำรับ Rider-Waite-Smith (ค.ศ. 1909) วาดโดย Pamela Colman Smith · สาธารณสมบัติ จาก Wikimedia Commons</p>
    <!--PROVIDER_CONTACT-->
    <p><a href="/">หน้าแรก</a> · <a href="/tarot">ความหมายไพ่ทาโรต์ทั้ง 78 ใบ</a> · <a href="/privacy">นโยบายความเป็นส่วนตัว</a> · <a href="/terms">ข้อกำหนดการใช้งาน</a> · <a href="/refund">นโยบายการคืนเงิน</a></p>
  </footer>
</body>
</html>
"""


def _cta(text: str, lang: str = "th") -> str:
    if lang == "en":
        return f"""    <section class="m-cta">
      <p class="m-cta-title">{_e(text)}</p>
      <p>Type your question and choose 1–5 cards. Ask the Moon answers straight, with the reason in the cards. Sign up free, and the first question is free.</p>
      <a class="m-btn" href="/?lang=en#oracle">Ask the cards at foolmoon.lol</a>
    </section>
"""
    return f"""    <section class="m-cta">
      <p class="m-cta-title">{_e(text)}</p>
      <p>พิมพ์คำถามของคุณ แล้วเลือกไพ่ 1–5 ใบ ให้ถามจันทร์บอกคำตอบตรง ๆ พร้อมเหตุผลจากไพ่ · สมัครฟรี ถามฟรี 1 ข้อ</p>
      <a class="m-btn" href="/#oracle">ถามไพ่ทาโรต์ที่ foolmoon.lol</a>
    </section>
"""


def _breadcrumb(items: list[tuple[str, str]]) -> dict[str, Any]:
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": name, "item": SITE + path}
        for i, (name, path) in enumerate(items)]}


def render_index(lang: str = "th") -> bytes:
    lang = _norm_lang(lang)
    if lang == "en":
        title = "All 78 Tarot Card Meanings in English | Ask the Moon"
        desc = ("English meanings for all 78 tarot cards: upright, reversed, and notes for love, work, "
                "and money. Gypsy cards and tarot are the same deck. Ask the Moon.")
        path = "/en/tarot"
        home, home_name, here = "/?lang=en", "Home", "Tarot meanings"
        h1 = "Tarot card meanings for all 78 cards"
        lede = ("Every Rider-Waite-Smith card, in English: what it means upright, what it means reversed, "
                "and a practical note for love, work, and money. On this site, gypsy cards and tarot are "
                "the same 78-card deck. Tap a card to read it.")
        cta = "Want to know what the cards say about your question?"
        publisher = "Ask the Moon"
        suits = EN_SUIT_ORDER
    else:
        title = "ความหมายไพ่ทาโรต์และไพ่ยิปซีทั้ง 78 ใบ ภาษาไทย | ถามจันทร์"
        desc = ("รวมความหมายไพ่ทาโรต์และไพ่ยิปซีครบ 78 ใบ ภาษาไทย ทั้งไพ่ปกติและกลับหัว "
                "ด้านความรัก การงาน การเงิน พร้อมถามไพ่ออนไลน์ที่ถามจันทร์ สมัครฟรี ถามฟรี 1 ข้อ")
        path = "/tarot"
        home, home_name, here = "/", "หน้าแรก", "ความหมายไพ่ทาโรต์"
        h1 = "ความหมายไพ่ทาโรต์และไพ่ยิปซีทั้ง 78 ใบ"
        lede = ("ความหมายไพ่ทาโรต์สำรับ Rider-Waite-Smith ภาษาไทย ครบทุกใบ ทั้งความหมายเมื่อไพ่ปกติและไพ่กลับหัว "
                "พร้อมแนวทางเรื่องความรัก การงาน และการเงิน บนเว็บนี้ไพ่ยิปซีกับไพ่ทาโรต์หมายถึงสำรับเดียวกันทั้ง 78 ใบ "
                "แตะที่ไพ่เพื่ออ่านความหมายเต็ม")
        cta = "อยากรู้ว่าไพ่จะตอบคำถามของคุณว่าอย่างไร?"
        publisher = "ถามจันทร์"
        suits = SUIT_ORDER
    ld = [_breadcrumb([(home_name, home if lang == "th" else "/"), (here, path)]),
          {"@context": "https://schema.org", "@type": "CollectionPage", "name": title, "description": desc,
           "url": SITE + path, "inLanguage": lang}]
    # Breadcrumb schema for the Thai home stays the public homepage, even when the visible link carries ?lang=en.
    if lang == "en":
        ld[0] = _breadcrumb([("Home", "/"), ("Tarot meanings", path)])
    out = [_head(title, desc, path, "/og-image.jpg", ld, lang)]
    out.append(f"""    <nav class="m-crumb"><a href="{home}">{home_name}</a> › <span>{here}</span></nav>
    <h1>{h1}</h1>
    <p class="m-lede">{lede}</p>
""")
    out.append('    <nav class="m-jump">' + " ".join(
        f'<a href="#{key}">{_e(label.split(" (")[0])}</a>' for key, label, _ in suits) + "</nav>\n")
    for key, label, blurb in suits:
        cards = [c for c in CARDS if group_of(c) == key]
        out.append(f'    <section class="m-suit" id="{key}">\n      <h2>{_e(label)}</h2>\n      <p class="m-blurb">{_e(blurb)}</p>\n      <ul class="m-grid">\n')
        for c in cards:
            s = slugify(c["nameEn"])
            iw, ih = card_image_size(c["id"])
            thumb_h = max(1, round(150 * ih / iw)) if iw else 259
            href = f"/en/tarot/{s}" if lang == "en" else f"/tarot/{s}"
            if lang == "en":
                alt = f"{c['nameEn']} ({short_th(c)})"
                primary, secondary = c["nameEn"], short_th(c)
            else:
                alt = f"ไพ่{short_th(c)} ({c['nameEn']})"
                primary, secondary = short_th(c), c["nameEn"]
            out.append(
                f'        <li><a href="{href}"><img src="{tarot.thumb_path(c["id"])}" alt="{_e(alt)}" '
                f'width="150" height="{thumb_h}" loading="lazy" /><b>{_e(primary)}</b><small>{_e(secondary)}</small></a></li>\n'
            )
        out.append("      </ul>\n    </section>\n")
    out.append(_cta(cta, lang))
    out.append(_foot(lang))
    return "".join(out).encode("utf-8")


def render_card(slug: str, lang: str = "th") -> bytes | None:
    lang = _norm_lang(lang)
    card = BY_SLUG.get(slug)
    if card is None:
        return None
    th = short_th(card)
    en = card["nameEn"]
    img = tarot.image_path(card["id"])
    art_w, art_h = card_image_size(card["id"])
    i = SLUGS.index(slug)
    prev_c, next_c = CARDS[i - 1], CARDS[(i + 1) % len(CARDS)]
    suits = EN_SUIT_ORDER if lang == "en" else SUIT_ORDER
    group_label = next(label for key, label, _ in suits if key == group_of(card))
    if lang == "en":
        up, rev, love, work, money = MEANINGS_EN[card["id"]]
        title = card_title_en(en)
        desc = card_description_en(en)
        path = f"/en/tarot/{slug}"
        org = "Ask the Moon"
        ld = [_breadcrumb([("Home", "/"), ("Tarot meanings", "/en/tarot"), (en, path)]),
              {"@context": "https://schema.org", "@type": "Article", "headline": title,
               "description": desc, "inLanguage": "en", "image": SITE + img, "url": SITE + path,
               "author": {"@type": "Organization", "name": org},
               "publisher": {"@type": "Organization", "name": "Ask the Moon · foolmoon.lol",
                             "logo": {"@type": "ImageObject", "url": SITE + "/icon-512.png"}}}]
        prev_s, next_s = slugify(prev_c["nameEn"]), slugify(next_c["nameEn"])
        body = f"""    <nav class="m-crumb"><a href="/?lang=en">Home</a> › <a href="/en/tarot">Tarot meanings</a> › <span>{_e(en)}</span></nav>
    <article class="m-card">
      <div class="m-hero">
        <img class="m-art" src="{img}" alt="{_e(en)} tarot card, Rider-Waite-Smith" width="{art_w}" height="{art_h}" />
        <div class="m-intro">
          <p class="m-kicker">{_e(group_label)}</p>
          <h1>{_e(en)}<small>{_e(th)}</small></h1>
          <dl class="m-keys">
            <div><dt>Upright</dt><dd>{_e(card['upEn'])}</dd></div>
            <div><dt>Reversed</dt><dd>{_e(card['revEn'])}</dd></div>
          </dl>
        </div>
      </div>
      <section><h2>Upright</h2><p>{_e(up)}</p></section>
      <section><h2>Reversed</h2><p>{_e(rev)}</p></section>
      <div class="m-topics">
        <section><h3>💗 Love</h3><p>{_e(love)}</p></section>
        <section><h3>💼 Work</h3><p>{_e(work)}</p></section>
        <section><h3>💰 Money</h3><p>{_e(money)}</p></section>
      </div>
    </article>
"""
        cta = f"Drawn {en} and wondering what it means for you?"
        pager = f"""    <nav class="m-pager">
      <a href="/en/tarot/{prev_s}">‹ {_e(prev_c['nameEn'])}</a>
      <a href="/en/tarot">All cards</a>
      <a href="/en/tarot/{next_s}">{_e(next_c['nameEn'])} ›</a>
    </nav>
"""
    else:
        up, rev, love, work, money = MEANINGS[card["id"]]
        title = card_title(th, en)
        desc = card_description(th, en)
        path = f"/tarot/{slug}"
        ld = [_breadcrumb([("หน้าแรก", "/"), ("ความหมายไพ่ทาโรต์", "/tarot"), (f"ไพ่{th}", path)]),
              {"@context": "https://schema.org", "@type": "Article", "headline": f"ความหมายไพ่{th} ({en})",
               "description": desc, "inLanguage": "th", "image": SITE + img, "url": SITE + path,
               "author": {"@type": "Organization", "name": "ถามจันทร์"},
               "publisher": {"@type": "Organization", "name": "ถามจันทร์ · foolmoon.lol",
                             "logo": {"@type": "ImageObject", "url": SITE + "/icon-512.png"}}}]
        body = f"""    <nav class="m-crumb"><a href="/">หน้าแรก</a> › <a href="/tarot">ความหมายไพ่ทาโรต์</a> › <span>ไพ่{_e(th)}</span></nav>
    <article class="m-card">
      <div class="m-hero">
        <img class="m-art" src="{img}" alt="ไพ่ทาโรต์{_e(th)} ({_e(en)}) สำรับ Rider-Waite-Smith" width="{art_w}" height="{art_h}" />
        <div class="m-intro">
          <p class="m-kicker">{_e(group_label)}</p>
          <h1>ความหมายไพ่{_e(th)}<small>{_e(en)}</small></h1>
          <dl class="m-keys">
            <div><dt>ไพ่ปกติ</dt><dd>{_e(card['upTh'])}</dd></div>
            <div><dt>ไพ่กลับหัว</dt><dd>{_e(card['revTh'])}</dd></div>
          </dl>
        </div>
      </div>
      <section><h2>ความหมายไพ่{_e(th)} (ไพ่ปกติ)</h2><p>{_e(up)}</p></section>
      <section><h2>ความหมายไพ่{_e(th)} กลับหัว</h2><p>{_e(rev)}</p></section>
      <div class="m-topics">
        <section><h3>💗 ความรัก</h3><p>{_e(love)}</p></section>
        <section><h3>💼 การงาน</h3><p>{_e(work)}</p></section>
        <section><h3>💰 การเงิน</h3><p>{_e(money)}</p></section>
      </div>
    </article>
"""
        cta = f"ได้ไพ่{th}แล้วสงสัยว่าหมายถึงอะไรกับเรื่องของคุณ?"
        pager = f"""    <nav class="m-pager">
      <a href="/tarot/{slugify(prev_c['nameEn'])}">‹ ไพ่{_e(short_th(prev_c))}</a>
      <a href="/tarot">ไพ่ทั้งหมด</a>
      <a href="/tarot/{slugify(next_c['nameEn'])}">ไพ่{_e(short_th(next_c))} ›</a>
    </nav>
"""
    out = [_head(title, desc, path, img, ld, lang), body, _cta(cta, lang), pager, _foot(lang)]
    return "".join(out).encode("utf-8")
