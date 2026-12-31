"""Temporary New Year 2570 post-it note, rendered only during its server-side window."""

from __future__ import annotations

import html
from urllib.parse import urlencode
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
.hero:has(#newyear-note) { position: relative; }
#newyear-note {
  position: absolute;
  top: 0;
  right: 0;
  z-index: 15;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  width: 164px;
  margin: 0;
  padding: 0;
  color: #30213f;
  background:
    linear-gradient(180deg, rgba(107, 63, 160, 0.10) 0, rgba(107, 63, 160, 0.06) 7px, transparent 8px),
    linear-gradient(155deg, #fff6da 0%, #f8edcc 70%, #f1e1b9 100%);
  border: 1px solid rgba(212, 175, 55, 0.50);
  border-radius: 1px 1px 7px 1px;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.25), 0 5px 12px rgba(4, 1, 12, 0.38);
  transform: rotate(2.5deg);
  font-family: "Sarabun", "Noto Serif Thai", serif;
  font-size: 16px;
  font-weight: 400;
  line-height: 1.7;
  letter-spacing: 0;
  text-align: center;
  overflow: visible;
}
#newyear-note[hidden], #newyear-note [hidden] { display: none !important; }
#newyear-note .newyear-note-open {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-width: 0;
  margin: 0;
  padding: 8px 12px 7px;
  border: 0;
  border-radius: inherit;
  background: transparent;
  box-shadow: none;
  color: #492a6b;
  font-family: "Trirong", "Noto Serif Thai", serif;
  font-size: 15px;
  font-weight: 500;
  line-height: 1.55;
  letter-spacing: 0;
  text-align: center;
  white-space: nowrap;
  cursor: pointer;
}
#newyear-note .newyear-note-open span {
  display: block;
  padding: 1px 0 1px;
  overflow: visible;
}
#newyear-note .newyear-note-open:hover { background: rgba(81, 52, 113, 0.05); }
#newyear-note.is-open {
  position: fixed;
  width: 350px;
  max-width: calc(100vw - 24px);
  max-height: calc(100vh - 24px);
  max-height: calc(100dvh - 24px);
  transform: rotate(-0.8deg);
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.28), 0 0 0 100vmax rgba(10, 6, 20, 0.42), 0 14px 32px rgba(4, 1, 12, 0.52);
}
#newyear-note .newyear-note-content {
  box-sizing: border-box;
  min-height: 0;
  padding: 22px 20px 18px;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: thin;
  scrollbar-color: rgba(107, 63, 160, 0.4) transparent;
  text-align: center;
}
#newyear-note .newyear-note-content p {
  box-sizing: border-box;
  margin: 0 0 11px;
  padding: 2px 0;
  color: inherit;
  font: inherit;
  line-height: 1.65;
  letter-spacing: 0;
  overflow: visible;
  overflow-wrap: break-word;
  text-wrap: balance;
}
#newyear-note .newyear-note-content .newyear-note-title {
  padding: 3px 0 4px;
  margin-bottom: 10px;
  font-family: "Trirong", "Noto Serif Thai", serif;
  font-size: 20px;
  font-weight: 500;
  line-height: 1.6;
  color: #492a6b;
}
#newyear-note .newyear-note-content .newyear-note-thanks { margin-bottom: 5px; }
#newyear-note .newyear-note-content .newyear-note-sign {
  margin-bottom: 0;
  text-align: right;
  font-family: "Trirong", "Noto Serif Thai", serif;
  font-size: 16px;
  font-weight: 500;
  line-height: 1.65;
  color: #492a6b;
}
#newyear-note .newyear-note-closebar {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  height: 20px;
  flex: none;
  padding: 1px 2px 0 0;
}
#newyear-note .newyear-note-close {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 23px;
  height: 21px;
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 3px;
  background: transparent;
  box-shadow: none;
  color: #594766;
  font: 400 16px/1 "Sarabun", sans-serif;
  cursor: pointer;
}
#newyear-note .newyear-note-close:hover { background: rgba(81, 52, 113, 0.1); }
#newyear-note :focus-visible { outline: 2px solid #6b3fa0; outline-offset: -2px; }
#newyear-note.is-open .newyear-note-closebar {
  position: absolute;
  top: 5px;
  right: 5px;
  height: 28px;
  z-index: 1;
}
#newyear-note.is-open .newyear-note-close {
  width: 28px;
  height: 28px;
  font-size: 21px;
}
#newyear-note.is-scrolled .newyear-note-close { background: #f6e9c8; }

#newyear-note.is-mobile:not(.is-open) {
  width: 226px;
  max-width: calc(100vw - 24px);
  transform: rotate(1.5deg);
}
#newyear-note.is-mobile:not(.is-open) .newyear-note-closebar {
  position: absolute;
  top: 0;
  bottom: 0;
  right: 3px;
  height: auto;
}
#newyear-note.is-mobile:not(.is-open) .newyear-note-open {
  flex-direction: row;
  gap: 5px;
  padding: 7px 30px 7px 12px;
  font-size: 14px;
  line-height: 1.7;
}
@media (max-width: 600px) {
  #newyear-note.is-open { width: min(350px, calc(100vw - 28px)); }
  #newyear-note .newyear-note-content { padding: 30px 15px 14px; }
}
#newyear-note.is-open .newyear-note-content { padding-top: 30px; }
@media print {
  #newyear-note { display: none; }
}
"""

JS = """
(function () {
  var note = document.getElementById("newyear-note");
  if (!note) return;
  var key = "moon-newyear-2570-dismissed";
  var hero = document.querySelector(".hero");
  var offer = document.getElementById("hero-offer");
  var links = document.querySelector(".hero-links");
  var remaining = Number(note.getAttribute("data-remaining-ms"));
  var deadline = Date.now() + remaining;
  var started = performance.now();
  var timer, observer, mutations;
  var openButton = note.querySelector(".newyear-note-open");
  var closeButton = note.querySelector(".newyear-note-close");
  var content = note.querySelector(".newyear-note-content");
  var open = false, frame = 0;
  var originalHeroPadding = hero ? hero.style.paddingBottom : "";
  var originalOfferMargin = offer ? offer.style.marginTop : "";

  function restoreSpace() {
    if (hero) hero.style.paddingBottom = originalHeroPadding;
    if (offer) offer.style.marginTop = originalOfferMargin;
  }
  function cleanup() {
    clearTimeout(timer);
    if (frame) cancelAnimationFrame(frame);
    if (observer) observer.disconnect();
    if (mutations) mutations.disconnect();
    window.removeEventListener("resize", schedule);
    window.removeEventListener("pageshow", pageshow);
    document.removeEventListener("pointerdown", outside);
    document.removeEventListener("keydown", keydown);
    document.removeEventListener("visibilitychange", visibility);
    restoreSpace();
    var style = document.getElementById("newyear-note-style");
    if (style) style.remove();
    var font = document.getElementById("newyear-note-font");
    if (font) font.remove();
  }
  note._newyearCleanup = cleanup;
  function remove() { cleanup(); note.remove(); }
  try {
    if (localStorage.getItem(key) === "1") { remove(); return; }
  } catch (e) {}

  if (hero) hero.appendChild(note);

  function rect(el) { return el.getBoundingClientRect(); }
  function visible(el) {
    return !!el && !el.hidden && el.getClientRects().length > 0;
  }
  function setMode(value) {
    note.classList.toggle("is-open", value);
    openButton.hidden = value;
    openButton.setAttribute("aria-expanded", value ? "true" : "false");
    content.hidden = !value;
  }

  function position() {
    if (!note.isConnected || !hero) return;
    restoreSpace();
    setMode(false);
    note.classList.remove("is-mobile");
    var vw = document.documentElement.clientWidth;
    var vh = window.innerHeight;
    var obstacles = [];
    function add(r, pad) {
      if (r && r.width && r.height) obstacles.push({l:r.left-pad,t:r.top-pad,r:r.right+pad,b:r.bottom+pad});
    }
    function collect() {
      obstacles = [];
      var title = hero.querySelector("h1");
      if (title) {
        var range = document.createRange();
        range.selectNodeContents(title);
        Array.prototype.forEach.call(range.getClientRects(), function (r) { add(r, 5); });
      }
      if (links) Array.prototype.forEach.call(links.querySelectorAll("a,button"), function (el) { add(rect(el), 6); });
      var pill = offer && offer.querySelector("button");
      if (visible(pill)) add(rect(pill), 6);
      var header = document.querySelector("header.top");
      if (header) add(rect(header), 3);
      var daily = document.querySelector("#daily");
      if (visible(daily)) add(rect(daily), 4);
    }
    function free(x, y, w, h) {
      if (x < 4 || y < -window.scrollY || x+w > vw-4) return false;
      return !obstacles.some(function (o) {
        return x < o.r && x+w > o.l && y < o.b && y+h > o.t;
      });
    }

    collect();
    var hr = rect(hero);
    var lr = links ? rect(links) : hr;
    var right = vw >= 1100 ? Math.min(vw-28, hr.right+65) : vw-12;
    var best = null;
    var w = note.offsetWidth, h = note.offsetHeight;

    // Find free space on the right side of the hero, close to its navigation row.
    if (vw > 600) {
      for (var y=Math.round(hr.top); y<=Math.round(hr.bottom); y+=3) {
        for (var offset=0; offset<= (vw>=1100 ? 80 : 160); offset+=10) {
          var x=right-w-offset;
          if (!free(x-4,y-4,w+8,h+8)) continue;
          var score=Math.abs(y+h/2-(lr.top+lr.bottom)/2)+offset*0.4;
          if (!best || score<best.score) best={x:x,y:y,score:score};
        }
      }
    }

    if (!best) {
      // On narrow screens, reserve a compact row directly below the hero links.
      note.classList.add("is-mobile");
      w=note.offsetWidth; h=note.offsetHeight;
      var gap=h+12;
      if (visible(offer)) {
        offer.style.marginTop=(parseFloat(getComputedStyle(offer).marginTop)+gap)+"px";
      } else {
        hero.style.paddingBottom=(parseFloat(getComputedStyle(hero).paddingBottom)+gap)+"px";
      }
      hr=rect(hero);
      lr=links ? rect(links) : hr;
      var anchorBottom=visible(offer) ? lr.bottom : hr.bottom-parseFloat(getComputedStyle(hero).paddingBottom);
      best={x:vw-w-13,y:anchorBottom+7};
      if (!links) best.y=hr.bottom-h-8;
    }

    note.style.left=(best.x-hr.left)+"px";
    note.style.top=(best.y-hr.top)+"px";
    note.style.right="auto";

    if (open) {
      setMode(true);
      var ow=note.offsetWidth, oh=note.offsetHeight;
      var ox, oy;
      if (vw<=600) {
        ox=(vw-ow)/2;
        oy=Math.max(12,(vh-oh)/2);
      } else {
        ox=Math.max(12,Math.min(vw-ow-16,best.x+w-ow));
        oy=Math.max(12,Math.min(vh-oh-12,best.y));
        // Avoid the hero's title, links and offer when there is room nearby.
        var dailyIndex=obstacles.length-1;
        var critical=obstacles.slice(0,visible(document.querySelector("#daily")) ? dailyIndex : obstacles.length);
        Array.prototype.forEach.call(document.querySelectorAll("main a, main button"),function(el){
          if(note.contains(el) || !visible(el)) return;
          var r=rect(el);
          if(r.bottom>0 && r.top<vh) critical.push({l:r.left,t:r.top,r:r.right,b:r.bottom});
        });
        var bestScore=Infinity, chosenX=ox, chosenY=oy;
        for(var cy=12;cy<=Math.max(12,vh-oh-12);cy+=12) {
          for(var cx=12;cx<=vw-ow-12;cx+=12) {
            var penalty=0;
            for(var k=0;k<critical.length;k++) {
              var o=critical[k];
              var iw=Math.max(0,Math.min(cx+ow,o.r)-Math.max(cx,o.l));
              var ih=Math.max(0,Math.min(cy+oh,o.b)-Math.max(cy,o.t));
              penalty+=iw*ih;
            }
            var sc=penalty+Math.abs(cx-ox)*0.5+Math.abs(cy-oy);
            if(sc<bestScore){bestScore=sc;chosenX=cx;chosenY=cy;}
          }
        }
        ox=chosenX; oy=chosenY;
      }
      note.style.left=ox+"px";
      note.style.top=oy+"px";
    }
  }

  function setOpen(value, restoreFocus) {
    open=value;
    if(!value) {
      content.scrollTop=0;
      note.classList.remove("is-scrolled");
    }
    position();
    if(value) closeButton.focus({preventScroll:true});
    else if(restoreFocus) openButton.focus({preventScroll:true});
  }
  function schedule() {
    if(frame) cancelAnimationFrame(frame);
    frame=requestAnimationFrame(function(){
      frame=0;
      if(note.isConnected) position(); else cleanup();
    });
  }
  function outside(e) {
    if(open && !note.contains(e.target)) setOpen(false,false);
  }
  function keydown(e) {
    if(open && e.key==="Escape") setOpen(false,true);
  }
  function check() {
    if(!note.isConnected){cleanup();return;}
    var left=Math.min(deadline-Date.now(),remaining-(performance.now()-started));
    if(left<=0) remove();
    else {
      clearTimeout(timer);
      timer=setTimeout(check,Math.min(left,2147483647));
    }
  }
  function visibility(){if(!document.hidden)check();}
  function pageshow(){check();}

  openButton.addEventListener("click",function(){setOpen(true,false);});
  closeButton.addEventListener("click",function(){
    if(open) setOpen(false,true);
    else {
      try{localStorage.setItem(key,"1");}catch(e){}
      remove();
    }
  });
  content.addEventListener("scroll",function(){
    note.classList.toggle("is-scrolled",content.scrollTop>0);
  });
  document.addEventListener("pointerdown",outside);
  document.addEventListener("keydown",keydown);
  document.addEventListener("visibilitychange",visibility);
  window.addEventListener("pageshow",pageshow);
  window.addEventListener("resize",schedule);
  if(window.ResizeObserver && hero) {
    observer=new ResizeObserver(schedule);
    observer.observe(hero);
    observer.observe(document.body);
  }
  if(window.MutationObserver) {
    mutations=new MutationObserver(schedule);
    mutations.observe(document.body,{attributes:true,attributeFilter:["data-lang"]});
    if(offer) mutations.observe(offer,{attributes:true,attributeFilter:["hidden"]});
  }
  position();
  check();
  if(document.fonts && document.fonts.ready) document.fonts.ready.then(schedule);
})();
"""


def render() -> str:
    now = _now()
    if not is_visible(now):
        return ""
    remaining_ms = max(1, int((NEWYEAR_NOTE_END - now.astimezone(BANGKOK)).total_seconds() * 1000))
    classes = {0: "newyear-note-title", 3: "newyear-note-thanks", 4: "newyear-note-sign"}
    breaks = {
        1: ("คิดหวังสิ่งใด", "ขอให้เป็นปีแห่งโชค", "ปีแห่งความอุดมสมบูรณ์"),
        2: ("ขอบพระคุณ", "แนะนำแนวทาง", "และยังเลือกอยู่ตรงนี้"),
    }
    parts = []
    for i, text in enumerate(PARAGRAPHS):
        escaped = html.escape(text)
        for phrase in breaks.get(i, ()):
            escaped = escaped.replace(" " + phrase, " <br>" + phrase, 1)
        cls = f' class="{classes[i]}"' if i in classes else ""
        ident = ' id="newyear-note-title"' if i == 0 else ""
        parts.append(f"<p{cls}{ident}>{escaped}</p>")

    greeting, year = PARAGRAPHS[0].rsplit(" ", 1)
    characters = "".join(sorted(set(" ".join(PARAGRAPHS) + "×")))
    font_url = "https://fonts.googleapis.com/css2?" + urlencode(
        [("family", "Trirong:wght@500"), ("family", "Sarabun:wght@400"), ("display", "swap"), ("text", characters)]
    )
    return (
        f'<link id="newyear-note-font" rel="stylesheet" href="{html.escape(font_url, quote=True)}">'
        f'<style id="newyear-note-style">{CSS}</style>'
        '<aside id="newyear-note" lang="th" aria-labelledby="newyear-note-title" '
        f'data-remaining-ms="{remaining_ms}">'
        '<div class="newyear-note-closebar"><button type="button" class="newyear-note-close" aria-label="ปิดข้อความ">×</button></div>'
        '<button type="button" class="newyear-note-open" aria-expanded="false" aria-controls="newyear-note-content">'
        f"<span>{html.escape(greeting)}</span> <span>{html.escape(year)}</span></button>"
        '<div class="newyear-note-content" id="newyear-note-content" tabindex="0" hidden>'
        + " ".join(parts)
        + "</div></aside>"
        + "<script>" + JS + "<" + "/script>"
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
