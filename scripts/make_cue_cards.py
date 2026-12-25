#!/usr/bin/env python3
"""Generate The Cue card faces, thumbnails and card back.

Approved design (minimal_dark_sans.png): ultra-dark midnight pine-green matte
background, warm champagne-gold (#e6d3a3) Montserrat text, only the uppercase
cue title centered and the card number underneath. No frame, pattern or label.

To switch to the serif option (Roboto Slab 900), set FONT = SERIF_FONT below.

Usage:  python3 scripts/make_cue_cards.py [--preview out.png]
Needs Pillow, numpy and Playwright with Google Chrome.
"""
from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "static" / "oracle"
G = "/usr/share/fonts/truetype/sand-box/google"

SANS_FONT = {"family": "CueFace", "file": f"{G}/Montserrat/Montserrat-VariableFont_wght.ttf",
             "title_weight": 900, "number_weight": 700, "spacing": 0.06, "lh2": 1.08,
             "one": 340.0, "two": 280.0}
SERIF_FONT = {"family": "CueFace", "file": f"{G}/Roboto Slab/RobotoSlab-VariableFont_wght.ttf",
              "title_weight": 900, "number_weight": 700, "spacing": 0.06, "lh2": 1.14,
              "one": 330.0, "two": 270.0}

# ---- font switch: set FONT = SERIF_FONT to use the serif option -------------
FONT = SANS_FONT
# ---------------------------------------------------------------------------

W, H = 1440, 1962            # master render size (3x the 480x654 card)
FACE = (480, 654)
THUMB = (220, 300)
GOLD = "#e6d3a3"
MAX_TEXT_W = 1120            # widest allowed title line

CUES = [
    "Not Yet", "Wait", "Pause", "Later", "Hold On", "Soon", "Slow Down", "Timing",
    "Stand By", "Sleep On It", "Ask Again", "Reconsider", "Look Closer", "Trust Gut",
    "Let Go", "Reframe", "Check Ego", "Space", "Listen", "Unlearn", "Maybe",
    "Go For It", "Green Light", "Surprise", "Up To You", "Take A Shot", "Better Way",
    "Protect", "Align", "New Door",
]

# Balanced line breaks for the 3-word cues.
LINES = {
    "Sleep On It": ["SLEEP", "ON IT"],
    "Go For It": ["GO", "FOR IT"],
    "Up To You": ["UP", "TO YOU"],
    "Take A Shot": ["TAKE", "A SHOT"],
}


def lines_for(cue: str) -> list[str]:
    if cue in LINES:
        return LINES[cue]
    return cue.upper().split()


def background(base=(5, 22, 20)) -> Image.Image:
    """Same matte background as the approved sample: median about #051715."""
    rng = np.random.default_rng(7)
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    lift = np.exp(-(d ** 2) / 0.9)
    edge = np.clip(d - 0.6, 0, None)
    f = (1.0 + 0.22 * lift - 0.22 * edge)[..., None]
    img = np.array(base, float)[None, None, :] * f
    n = rng.normal(0, 1, (H, W))
    n = np.asarray(Image.fromarray(((n * 40) + 128).clip(0, 255).astype(np.uint8))
                   .filter(ImageFilter.GaussianBlur(0.6))).astype(float)
    n = (n - n.mean()) / 40
    img = img + n[..., None] * 1.3
    return Image.fromarray(img.clip(0, 255).astype(np.uint8))


BG: list[Image.Image] = []


def page_html(lines, number, size, lh, back=False) -> str:
    f = FONT
    body = "<br>".join(lines)
    num = "" if number is None else f'<div class="num">{number}</div>'
    cls = "back" if back else "word"
    sp = f["spacing"]
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{{font-family:'{f["family"]}';src:url('file://{f["file"]}');font-weight:100 900}}
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{W}px;height:{H}px;overflow:hidden}}
.card{{position:relative;width:{W}px;height:{H}px}}
.bg{{position:absolute;inset:0;width:{W}px;height:{H}px}}
.word{{position:absolute;left:0;right:0;top:0;height:{H}px;display:flex;flex-direction:column;align-items:center;justify-content:center;
  font-family:'{f["family"]}';font-weight:{f["title_weight"]};font-size:{size}px;letter-spacing:{sp}em;padding-left:{sp}em;
  color:{GOLD};line-height:{lh};text-align:center;white-space:nowrap}}
.back{{position:absolute;left:0;right:0;top:0;height:{H}px;display:flex;flex-direction:column;align-items:center;justify-content:center;
  font-family:'{f["family"]}';font-weight:700;font-size:{size}px;letter-spacing:.42em;padding-left:.42em;color:{GOLD};line-height:1;white-space:nowrap}}
.num{{position:absolute;left:0;right:0;top:1500px;text-align:center;font-family:'{f["family"]}';font-weight:{f["number_weight"]};
  font-size:66px;letter-spacing:.22em;padding-left:.22em;color:{GOLD};line-height:1}}
</style></head><body><div class="card"><img class="bg" src="BGURL">
<div class="{cls}">{body}</div>{num}
</div></body></html>'''


class Renderer:
    def __init__(self, bg_path: Path):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(executable_path="/usr/bin/google-chrome")
        self.page = self.browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        self.tmp = bg_path.parent / "_cue_render.html"
        self.bg_url = bg_path.resolve().as_uri()

    def close(self):
        self.browser.close()
        self.pw.stop()
        self.tmp.unlink(missing_ok=True)

    def render(self, html: str) -> Image.Image:
        self.tmp.write_text(html.replace("BGURL", self.bg_url), encoding="utf-8")
        self.page.goto(self.tmp.resolve().as_uri())
        self.page.evaluate("document.fonts.ready")
        self.page.wait_for_timeout(150)
        return Image.open(io.BytesIO(self.page.screenshot())).convert("RGB")

    def measure(self, lines, size) -> float:
        self.tmp.write_text(page_html(lines, None, size, 1.1).replace("BGURL", self.bg_url), encoding="utf-8")
        self.page.goto(self.tmp.resolve().as_uri())
        self.page.evaluate("document.fonts.ready")
        js = """(lines) => {
            const el = document.querySelector('.word');
            const cs = getComputedStyle(el);
            const ctx = document.createElement('canvas').getContext('2d');
            ctx.font = cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
            try { ctx.letterSpacing = cs.letterSpacing; } catch (e) {}
            return Math.max(...lines.map(l => ctx.measureText(l).width));
        }"""
        return self.page.evaluate(js, lines)


def ink_mask(img: Image.Image) -> np.ndarray:
    a = np.asarray(img).astype(int)
    return (a[..., 0] > 90) & (a[..., 0] - a[..., 2] > 35)


def segments(img: Image.Image, gap: int = 40) -> list[tuple[int, int]]:
    rows = np.where(ink_mask(img).any(1))[0]
    segs, start = [], rows[0]
    for a, b in zip(rows, rows[1:]):
        if b - a > gap:
            segs.append((int(start), int(a)))
            start = b
    segs.append((int(start), int(rows[-1])))
    return segs


def ink_center_x(img: Image.Image, r0: int, r1: int) -> float:
    cols = np.where(ink_mask(img)[r0:r1 + 1].any(0))[0]
    return (cols[0] + cols[-1] + 1) / 2


def shift_rows(img: Image.Image, r0: int, r1: int, dx: int) -> Image.Image:
    if dx == 0:
        return img
    arr = np.asarray(img).copy()
    bg = np.asarray(BG[0])
    band = arr[r0:r1 + 1]
    new = bg[r0:r1 + 1].copy()
    if dx > 0:
        new[:, dx:] = band[:, :-dx]
    else:
        new[:, :dx] = band[:, -dx:]
    arr[r0:r1 + 1] = new
    return Image.fromarray(arr)


def center_block(img: Image.Image, r0: int, r1: int) -> Image.Image:
    cx = ink_center_x(img, r0, r1)
    return shift_rows(img, r0, r1, int(round(W / 2 - cx)))


def move_number(img: Image.Image, target_top: int) -> Image.Image:
    segs = segments(img)
    n0, n1 = segs[-1]
    arr = np.asarray(img).copy()
    bg = np.asarray(BG[0])
    num = arr[n0:n1 + 1].copy()
    m = ink_mask(img)[n0:n1 + 1]
    arr[n0:n1 + 1] = bg[n0:n1 + 1]
    h = n1 - n0 + 1
    dst = arr[target_top:target_top + h]
    dst[m] = num[m]
    return Image.fromarray(arr)


def fit_size(r: Renderer, lines) -> tuple[float, float]:
    n = len(lines)
    base = FONT["one"] if n == 1 else FONT["two"]
    lh = 1.0 if n == 1 else FONT["lh2"]
    w = r.measure(lines, base)
    size = base if w <= MAX_TEXT_W else base * MAX_TEXT_W / w
    return round(size, 1), lh


def save_webp(img: Image.Image, path: Path, size) -> None:
    img.resize(size, Image.LANCZOS).save(path, "WEBP", quality=92, method=6)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", default=None)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    bg = background()
    BG.append(bg)
    bg_path = Path("/tmp/_cue_bg.png")
    bg.save(bg_path)
    r = Renderer(bg_path)
    faces = []
    try:
        for i, cue in enumerate(CUES, 1):
            lines = lines_for(cue)
            size, lh = fit_size(r, lines)
            img = r.render(page_html(lines, str(i), size, lh))
            segs = segments(img)
            assert len(segs) == len(lines) + 1, (cue, segs)
            t0, t1 = segs[0][0], segs[-2][1]
            img = center_block(img, t0 - 10, t1 + 10)
            # number: fixed gap under the title block; keep single-line cues balanced
            gap = 150 if len(lines) == 1 else 110
            img = move_number(img, t1 + 1 + gap)
            segs = segments(img)
            n0, n1 = segs[-1]
            img = center_block(img, n0 - 6, n1 + 6)
            faces.append(img)
            save_webp(img, OUT / f"cue-{i:02d}.webp", FACE)
            save_webp(img, OUT / f"cue-{i:02d}-thumb.webp", THUMB)
            segs = segments(img)
            cx_t = ink_center_x(img, segs[0][0], segs[-2][1])
            cx_n = ink_center_x(img, segs[-1][0], segs[-1][1])
            cols = np.where(ink_mask(img)[segs[0][0]:segs[-2][1] + 1].any(0))[0]
            print(f"{i:02d} {cue!r:15} size={size} lines={lines} title_y={segs[0][0]}-{segs[-2][1]} "
                  f"num_y={segs[-1]} cx_title={cx_t} cx_num={cx_n} width={cols[-1]-cols[0]}")
        back = r.render(page_html(["THE CUE"], None, 96, 1.0, back=True))
        back = center_block(back, 0, H - 1)
        save_webp(back, OUT / "card-back-cue.webp", FACE)
        save_webp(back, OUT / "card-back-cue-thumb.webp", THUMB)
    finally:
        r.close()
        bg_path.unlink(missing_ok=True)
    if args.preview:
        cols = 8
        tw, th = 220, 300
        items = faces + [back]
        rows = (len(items) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * (tw + 16) + 16, rows * (th + 16) + 16), (24, 20, 32))
        for k, im in enumerate(items):
            x = 16 + (k % cols) * (tw + 16)
            y = 16 + (k // cols) * (th + 16)
            sheet.paste(im.resize((tw, th), Image.LANCZOS), (x, y))
        sheet.save(args.preview)
    print("done")


if __name__ == "__main__":
    sys.exit(main())
