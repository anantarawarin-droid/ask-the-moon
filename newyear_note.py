"""Temporary New Year 2570 post-it note, rendered only during its server-side window."""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

# New Year note visibility window — Asia/Bangkok time.
# Visible from 31 Dec 2026 23:45:00 until (not including) 4 Jan 2027 00:00:00,
# i.e. through the whole of 3 Jan 2027 23:59:59.
BANGKOK = timezone(timedelta(hours=7), "Asia/Bangkok")
NEWYEAR_NOTE_START = datetime(2026, 12, 31, 23, 45, 0, tzinfo=BANGKOK)
NEWYEAR_NOTE_END = datetime(2027, 1, 4, 0, 0, 0, tzinfo=BANGKOK)

# The owner's message, verbatim. Paragraphs are joined by the original single spaces.
PARAGRAPHS = (
    "เปิดพุทธศักราชใหม่ ๒๕๗๐",
    "ขอให้ทุกๆท่านสุขกายสุขใจ คิดหวังสิ่งใดขอให้สมปรารถนาทุกประการ ขอให้เป็นปีแห่งโชค ปีแห่งทรัพย์ ปีแห่งความอุดมสมบูรณ์",
    "ทางทีมงานถามจันทร์ขอถือโอกาส ขอบพระคุณทุกๆท่านที่ให้กำลังใจ แนะนำแนวทางการแก้ไข และยังเลือกอยู่ตรงนี้เพื่อดูการเติบโตตลอดมา",
    "ขอขอบคุณอีกครั้งที่ร่วมเดินทางมากับพวกเรา",
    "ถามจันทร์ Ask The Moon…",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def is_visible(now: datetime | None = None) -> bool:
    current = _now() if now is None else now
    if current.tzinfo is None:
        current = current.replace(tzinfo=BANGKOK)
    current = current.astimezone(BANGKOK)
    return NEWYEAR_NOTE_START <= current < NEWYEAR_NOTE_END


CSS = """
#newyear-note {
  position: fixed;
  left: calc(28px + env(safe-area-inset-left, 0px));
  bottom: calc(28px + env(safe-area-inset-bottom, 0px));
  z-index: 15;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  width: 320px;
  max-width: calc(100vw - 32px);
  max-height: calc(100vh - 56px);
  max-height: calc(100dvh - 56px);
  margin: 0;
  padding: 0;
  color: #30213f;
  background:
    linear-gradient(180deg, rgba(107, 63, 160, 0.09) 0, rgba(107, 63, 160, 0.055) 15px, transparent 16px),
    linear-gradient(155deg, #fff6da 0%, #f8ebc8 68%, #f1e1b9 100%);
  border: 1px solid rgba(212, 175, 55, 0.45);
  border-radius: 2px 2px 10px 2px;
  box-shadow: 0 2px 3px rgba(0, 0, 0, 0.22), 0 12px 28px rgba(4, 1, 12, 0.48);
  transform: rotate(-1.4deg);
  transform-origin: center;
  font-family: "Noto Sans Thai", "IBM Plex Sans Thai", sans-serif;
  font-size: 14px;
  font-weight: 400;
  line-height: 1.8;
  letter-spacing: 0;
  text-align: left;
  overflow: visible;
}
#newyear-note[hidden] { display: none; }
#newyear-note .newyear-note-content {
  box-sizing: border-box;
  min-height: 0;
  padding: 20px 22px 18px;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: thin;
  scrollbar-color: rgba(107, 63, 160, 0.4) transparent;
}
#newyear-note .newyear-note-content p {
  box-sizing: border-box;
  margin: 0 0 10px;
  padding: 2px 0;
  color: inherit;
  font: inherit;
  line-height: 1.8;
  letter-spacing: 0;
  overflow: visible;
  overflow-wrap: break-word;
  text-wrap: pretty;
}
#newyear-note .newyear-note-content .newyear-note-title {
  padding-right: 28px;
  font-family: "Noto Serif Thai", "Noto Sans Thai", serif;
  font-size: 16px;
  font-weight: 600;
  line-height: 1.8;
  color: #492a6b;
}
#newyear-note .newyear-note-content .newyear-note-thanks { margin-bottom: 6px; }
#newyear-note .newyear-note-content .newyear-note-sign {
  margin-bottom: 0;
  text-align: right;
  font-weight: 500;
  color: #492a6b;
}
#newyear-note .newyear-note-close {
  position: absolute;
  top: 14px;
  right: 9px;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  box-shadow: none;
  color: #594766;
  font: 400 22px/1 "Noto Sans Thai", sans-serif;
  cursor: pointer;
}
#newyear-note.is-scrolled .newyear-note-close { background: #f6e9c8; }
#newyear-note .newyear-note-close:hover { background: rgba(81, 52, 113, 0.1); }
#newyear-note :focus-visible { outline: 2px solid #6b3fa0; outline-offset: -2px; }
@media (max-width: 860px) {
  #newyear-note {
    left: calc(16px + env(safe-area-inset-left, 0px));
    bottom: calc(16px + env(safe-area-inset-bottom, 0px));
    width: min(340px, calc(100vw - 36px));
    max-height: 44vh;
    max-height: 44dvh;
    transform: rotate(-1deg);
    font-size: 13px;
  }
  #newyear-note .newyear-note-content { padding: 15px 17px 14px; }
  #newyear-note .newyear-note-content p { margin-bottom: 7px; line-height: 1.75; }
  #newyear-note .newyear-note-content .newyear-note-title {
    font-size: 14.5px;
    padding-right: 28px;
  }
  #newyear-note .newyear-note-content .newyear-note-sign { margin-bottom: 0; }
  #newyear-note .newyear-note-close { top: 10px; right: 6px; width: 34px; height: 34px; }
}
@media (max-width: 860px) and (max-height: 650px) {
  #newyear-note { max-height: 56vh; max-height: 56dvh; }
  #newyear-note .newyear-note-content { padding: 12px 14px 10px; }
  #newyear-note .newyear-note-content p { margin-bottom: 4px; padding: 1px 0; }
  #newyear-note .newyear-note-content .newyear-note-sign { margin-bottom: 0; }
}
@media (max-height: 500px) {
  #newyear-note { max-height: 65vh; max-height: 65dvh; }
}
@media print {
  #newyear-note { display: none; }
}
"""

JS = """
(function () {
  var note = document.getElementById("newyear-note");
  if (!note) return;
  var key = "moon-newyear-2570-dismissed";
  var remaining = Number(note.getAttribute("data-remaining-ms"));
  var deadline = Date.now() + remaining;
  var started = performance.now();
  function remove() {
    clearTimeout(timer);
    note.remove();
    var style = document.getElementById("newyear-note-style");
    if (style) style.remove();
  }
  function check() {
    var left = Math.min(deadline - Date.now(), remaining - (performance.now() - started));
    if (left <= 0) {
      remove();
    } else if (note.isConnected) {
      clearTimeout(timer);
      timer = setTimeout(check, Math.min(left, 2147483647));
    }
  }
  var timer;
  try {
    if (localStorage.getItem(key) === "1") {
      remove();
      return;
    }
  } catch (e) {}
  note.querySelector(".newyear-note-close").addEventListener("click", function () {
    try { localStorage.setItem(key, "1"); } catch (e) {}
    remove();
  });
  var content = note.querySelector(".newyear-note-content");
  content.addEventListener("scroll", function () {
    note.classList.toggle("is-scrolled", content.scrollTop > 0);
  });
  check();
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && note.isConnected) check();
  });
  window.addEventListener("pageshow", function () {
    if (note.isConnected) check();
  });
})();
"""


def render() -> str:
    now = _now()
    if not is_visible(now):
        return ""
    remaining_ms = max(1, int((NEWYEAR_NOTE_END - now.astimezone(BANGKOK)).total_seconds() * 1000))
    classes = {0: "newyear-note-title", 3: "newyear-note-thanks", 4: "newyear-note-sign"}
    body = " ".join(
        (f'<p class="{classes[i]}">' if i in classes else "<p>") + html.escape(text) + "</p>"
        for i, text in enumerate(PARAGRAPHS)
    )
    return (
        f'<style id="newyear-note-style">{CSS}</style>'
        '<aside id="newyear-note" lang="th" aria-labelledby="newyear-note-title" '
        f'data-remaining-ms="{remaining_ms}">'
        '<button type="button" class="newyear-note-close" aria-label="ปิดข้อความ">×</button>'
        '<div class="newyear-note-content" tabindex="0">'
        + body.replace('<p class="newyear-note-title">', '<p class="newyear-note-title" id="newyear-note-title">', 1)
        + "</div></aside>"
        + f"<script>{JS}</script>"
    )


def inject(body: bytes) -> bytes:
    note = render()
    if not note:
        return body
    page = body.decode("utf-8")
    index = page.rfind("</body>")
    if index < 0:
        return body
    return (page[:index] + note + page[index:]).encode("utf-8")
