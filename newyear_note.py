"""Temporary New Year 2570 post-it note, rendered only during its server-side window."""

from __future__ import annotations

import html
import json
from urllib.parse import parse_qs, urlencode, urlsplit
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
    "ทางทีมงานถามจันทร์ขอถือโอกาสขอบพระคุณทุกท่านที่ให้ทั้งกำลังใจและคำแนะนำที่ดีเสมอมา",
    "ขอขอบคุณอีกครั้งที่ร่วมเดินทางมากับเรา…",
    "ถามจันทร์ Ask The Moon…",
)


EN_LINES = (
    ("Welcome to 2027",),
    ("Wishing you all good health and a happy heart.",
     "May everything you hope for come true,",
     "and may this be a year of luck, wealth,",
     "and plenty."),
    ("From all of us at Ask the Moon,",
     "thank you for your support",
     "and all the kind advice along the way."),
    ("Thanks again for being on this journey with us…",),
    ("Ask The Moon…",),
)


def language_from_request(path: str, accept_language: str | None) -> str:
    """Follow the URL language or browser languages; the client applies saved preferences."""
    param = parse_qs(urlsplit(path).query).get("lang", [""])[0].strip().lower()
    if param in ("th", "en"):
        return param
    if not accept_language:
        return "th"
    for item in accept_language.split(","):
        code, *options = item.strip().split(";")
        if any(option.strip().lower() in ("q=0", "q=0.0", "q=0.00", "q=0.000") for option in options):
            continue
        if code.strip().lower().startswith("th"):
            return "th"
    return "en"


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
  width: 132px;
  margin: 0;
  padding: 0;
  color: #30213f;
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
  gap: 2px;
  width: 100%;
  min-width: 0;
  margin: 0;
  padding: 2px 4px 3px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  box-shadow: none;
  color: #f3e2a8;
  font-family: "Trirong", "Noto Serif Thai", serif;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.7;
  letter-spacing: 0;
  text-align: center;
  white-space: nowrap;
  cursor: pointer;
  transition: transform .18s ease;
}
#newyear-note .newyear-note-art {
  display: block;
  width: 112px;
  height: 71px;
  overflow: visible;
  filter: drop-shadow(0 5px 7px rgba(5, 1, 13, .48));
}
#newyear-note .newyear-note-label {
  display: block;
  padding: 2px 8px 3px;
  border-bottom: 1px solid rgba(212, 175, 55, .38);
  line-height: 1.6;
  color: #f3e2a8;
}
#newyear-note .newyear-note-open:hover { transform: translateY(-2px); }
#newyear-note .newyear-note-open:hover .newyear-note-label { border-bottom-color: #f3e2a8; }

#newyear-note.is-open {
  position: fixed;
  width: 366px;
  max-width: calc(100vw - 24px);
  max-height: calc(100vh - 24px);
  max-height: calc(100dvh - 24px);
  padding: 0 7px;
  transform: none;
  background: none;
  box-shadow: 0 0 0 0 transparent;
  --ny-backdrop: rgba(10, 6, 20, .72);
}
#newyear-note.is-open::before {
  content: "";
  position: absolute;
  inset: 10px 7px 10px 7px;
  z-index: -1;
  background:
    radial-gradient(ellipse at 50% 45%, #fff7dc 0%, #f9ebc9 62%, #e8cc9e 100%),
    linear-gradient(#f9ebc9, #f9ebc9);
  border: 1px solid #be914d;
  box-shadow:
    inset 0 12px 14px -12px rgba(93, 57, 29, .45),
    inset 0 -12px 14px -12px rgba(93, 57, 29, .45),
    0 0 0 100vmax var(--ny-backdrop),
    0 16px 36px rgba(4, 1, 12, .5);
}
#newyear-note.is-open {
  isolation: isolate;
}
#newyear-note.is-open::after {
  content: "";
  position: absolute;
  inset: 23px 16px 23px 16px;
  border: 1px solid rgba(153, 111, 50, .32);
  pointer-events: none;
  z-index: 0;
}
#newyear-note .newyear-note-roll {
  position: relative;
  z-index: 2;
  flex: none;
  height: 22px;
  margin: 0 -7px;
  border-radius: 11px;
  background: linear-gradient(180deg,
    #9c7141 0%, #d8b77f 15%, #fff1ce 35%, #f1dbaf 52%, #d5b17a 76%, #a87e49 91%, #825c32 100%);
  border: 1px solid #8f6739;
  box-shadow: 0 3px 7px rgba(21, 8, 29, .38);
  box-sizing: border-box;
  pointer-events: none;
}
#newyear-note .newyear-note-roll::before,
#newyear-note .newyear-note-roll::after {
  content: "";
  position: absolute;
  top: -1px;
  bottom: -1px;
  width: 10px;
  border-radius: 50%;
  background: radial-gradient(ellipse at center,
    #8d6537 0 12%, #e8cc98 13% 28%, #a77c48 29% 43%, #f5e2b9 44% 66%, #b68c53 67% 82%, #f0d8aa 83%);
  border: 1px solid #d4af37;
  box-sizing: border-box;
}
#newyear-note .newyear-note-roll::before { left: -1px; }
#newyear-note .newyear-note-roll::after { right: -1px; }
#newyear-note .newyear-note-roll[hidden] { display: none !important; }

#newyear-note .newyear-note-content {
  position: relative;
  z-index: 1;
  box-sizing: border-box;
  min-height: 0;
  padding: 25px 25px 22px;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: thin;
  scrollbar-color: rgba(107, 63, 160, .4) transparent;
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
  text-align: center;
  font-family: "Trirong", "Noto Serif Thai", serif;
  font-size: 16px;
  font-weight: 500;
  line-height: 1.65;
  color: #492a6b;
}
#newyear-note .newyear-note-closebar {
  position: absolute;
  top: -2px;
  right: -2px;
  z-index: 3;
  display: flex;
  justify-content: center;
  align-items: center;
  height: 24px;
}
#newyear-note .newyear-note-close {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 1px solid rgba(212, 175, 55, .38);
  border-radius: 50%;
  background: rgba(20, 10, 36, .88);
  box-shadow: none;
  color: #f3e2a8;
  font: 400 16px/1 "Sarabun", sans-serif;
  cursor: pointer;
}
#newyear-note .newyear-note-close:hover { background: rgba(107, 63, 160, .65); }
#newyear-note :focus-visible { outline: 2px solid #f3e2a8; outline-offset: 2px; }
#newyear-note.is-open :focus-visible { outline-color: #6b3fa0; outline-offset: -2px; }
#newyear-note.is-open .newyear-note-closebar {
  top: 25px;
  right: 18px;
  height: 28px;
}
#newyear-note.is-open .newyear-note-close {
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: #594766;
  font-size: 21px;
}
#newyear-note.is-open .newyear-note-close:hover { background: rgba(81, 52, 113, .1); }
#newyear-note.is-open.is-scrolled .newyear-note-close { background: #f5e7c7; }

#newyear-note.is-mobile:not(.is-open) {
  display: flex;
  flex-direction: row;
  align-items: center;
  width: 198px;
  max-width: calc(100vw - 24px);
}
#newyear-note.is-mobile:not(.is-open) .newyear-note-closebar {
  position: static;
  flex: none;
  order: 2;
  margin-left: 3px;
}
#newyear-note.is-mobile:not(.is-open) .newyear-note-open {
  flex: 1;
  width: auto;
  flex-direction: row;
  justify-content: flex-end;
  gap: 7px;
  padding: 1px 7px 1px 0;
}
#newyear-note.is-mobile .newyear-note-art {
  width: 76px;
  height: 48px;
  flex: none;
}
#newyear-note.is-mobile .newyear-note-label { padding-left: 0; padding-right: 0; font-size: 14px; }

@media (max-width: 600px) {
  #newyear-note.is-open { width: min(366px, calc(100vw - 24px)); }
  #newyear-note .newyear-note-content { padding: 27px 18px 19px; }
}
#newyear-note.is-unrolling { overflow: hidden; }

#newyear-note[lang="en"],
#newyear-note[lang="en"] .newyear-note-open,
#newyear-note[lang="en"] .newyear-note-content .newyear-note-title,
#newyear-note[lang="en"] .newyear-note-content .newyear-note-sign,
#newyear-note[lang="en"] .newyear-note-close {
  font-family: "Cormorant Garamond", "Trirong", serif;
}
#newyear-note[lang="en"] .newyear-note-content {
  font-size: 18px;
  font-weight: 500;
  line-height: 1.4;
}
#newyear-note[lang="en"] .newyear-note-content p {
  line-height: 1.4;
  text-wrap: initial;
}
#newyear-note[lang="en"] .newyear-note-content .newyear-note-title {
  font-size: 27px;
  font-weight: 600;
  line-height: 1.3;
}
#newyear-note[lang="en"] .newyear-note-content .newyear-note-sign {
  font-size: 19px;
  font-weight: 500;
  line-height: 1.4;
  text-align: center;
}
#newyear-note[lang="en"] .newyear-note-label {
  font-family: "Cormorant Garamond", "Trirong", serif;
  font-size: 17px;
  font-weight: 600;
}
#newyear-note[lang="en"]:not(.is-open):not(.is-mobile) {
  width: 156px;
}
#newyear-note[lang="en"].is-open {
  width: min(480px, calc(100vw - 24px));
}
#newyear-note[lang="en"].is-mobile .newyear-note-label {
  font-size: 17px;
}
#newyear-note[lang="en"] .newyear-note-en-line {
  display: block;
  text-align: center;
  text-wrap: balance;
  overflow-wrap: normal;
}
#newyear-note[lang="en"] .newyear-note-en-phrase {
  display: inline-block;
  max-width: 100%;
  text-wrap: balance;
}

@media (max-width: 600px) {
  #newyear-note[lang="en"].is-open {
    width: min(480px, calc(100vw - 24px));
  }
  #newyear-note[lang="en"].is-mobile:not(.is-open) {
    width: 222px;
  }
  #newyear-note[lang="en"] .newyear-note-content {
    padding-left: 16px;
    padding-right: 16px;
    font-size: 18px;
  }
}

@media (prefers-reduced-motion: reduce) {
  #newyear-note .newyear-note-open { transition: none; }
  #newyear-note .newyear-note-open:hover { transform: none; }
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
    if(unrollAnimation){unrollAnimation.cancel();unrollAnimation=null;}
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
  var unrollAnimation = null;
  function setMode(value) {
    note.classList.toggle("is-open", value);
    openButton.hidden = value;
    openButton.setAttribute("aria-expanded", value ? "true" : "false");
    content.hidden = !value;
    Array.prototype.forEach.call(note.querySelectorAll(".newyear-note-roll"), function(roll) {
      roll.hidden = !value;
    });
  }
  function startUnrolling(elapsed) {
    if(unrollAnimation) { unrollAnimation.cancel(); unrollAnimation=null; }
    note.classList.remove("is-unrolling");
    if(!open || !note.animate) return;
    if(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var full=note.getBoundingClientRect().height;
    note.classList.add("is-unrolling");
    var animation=note.animate([
      {height:"44px",opacity:.65},
      {height:full+"px",opacity:1}
    ],{duration:520,easing:"cubic-bezier(.22,.72,.25,1)",fill:"none"});
    unrollAnimation=animation;
    if(elapsed) animation.currentTime=elapsed;
    animation.onfinish=function(){
      if(unrollAnimation===animation){
        unrollAnimation=null;
        note.classList.remove("is-unrolling");
      }
    };
  }

  var unrollElapsed = 0;
  function position() {
    if (!note.isConnected || !hero) return;
    var resume = unrollAnimation && unrollAnimation.playState === "running";
    unrollElapsed = resume ? Number(unrollAnimation.currentTime || 0) : 0;
    if(unrollAnimation){unrollAnimation.cancel();unrollAnimation=null;}
    note.classList.remove("is-unrolling");
    positionNote();
    if(resume && open) startUnrolling(unrollElapsed);
  }
  function positionNote() {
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
    if(value) {
      startUnrolling(0);
      closeButton.focus({preventScroll:true});
    }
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
    mutations=new MutationObserver(function(){
      if(note.isConnected) applyLanguage(currentLanguage(),false);
      schedule();
    });
    mutations.observe(document.body,{attributes:true,attributeFilter:["data-lang"]});
    if(offer) mutations.observe(offer,{attributes:true,attributeFilter:["hidden"]});
  }
  var translations=__NEWYEAR_TRANSLATIONS__;
  function applyLanguage(lang, reposition) {
    lang=lang==="en"?"en":"th";
    if(note.getAttribute("lang")===lang) return;
    var t=translations[lang];
    note.setAttribute("lang",lang);
    note.querySelector(".newyear-note-label").textContent=t.label;
    closeButton.setAttribute("aria-label",t.close);
    Array.prototype.forEach.call(content.querySelectorAll("p"),function(p,i){
      p.innerHTML=t.paragraphs[i];
    });
    if(lang==="th" && !document.getElementById("newyear-note-font")) {
      var thaiFont=document.createElement("link");
      thaiFont.id="newyear-note-font";
      thaiFont.rel="stylesheet";
      thaiFont.href=t.font;
      document.body.appendChild(thaiFont);
      thaiFont.addEventListener("load",schedule);
    }
    if(document.fonts && document.fonts.load) {
      if(lang==="en") document.fonts.load('500 18px "Cormorant Garamond"').then(schedule).catch(function(){});
    }
    if(reposition) position();
  }
  function currentLanguage() {
    var lang=document.body.dataset.lang;
    if(lang==="en" || lang==="th") return lang;
    if(document.documentElement.getAttribute("data-boot-lang")==="en") return "en";
    return document.documentElement.lang==="en"?"en":(note.getAttribute("lang") || "th");
  }
  note._newyearLanguage=function(lang){applyLanguage(lang,true);};
  applyLanguage(currentLanguage(),false);
  position();
  check();
  if(document.fonts && document.fonts.ready) document.fonts.ready.then(schedule);
})();
"""


def render(lang: str = "th") -> str:
    now = _now()
    if not is_visible(now):
        return ""
    remaining_ms = max(1, int((NEWYEAR_NOTE_END - now.astimezone(BANGKOK)).total_seconds() * 1000))
    classes = {0: "newyear-note-title", 3: "newyear-note-thanks", 4: "newyear-note-sign"}
    breaks = {
        1: ("คิดหวังสิ่งใด", "ขอให้เป็นปีแห่งโชค", "ปีแห่งความอุดมสมบูรณ์"),
        2: ("ขอบพระคุณ", "และคำแนะนำ"),
    }
    parts = []
    for i, text in enumerate(PARAGRAPHS):
        escaped = html.escape(text)
        for phrase in breaks.get(i, ()):
            if i == 2:
                escaped = escaped.replace(phrase, "<br>" + phrase, 1)
            else:
                escaped = escaped.replace(" " + phrase, " <br>" + phrase, 1)
        cls = f' class="{classes[i]}"' if i in classes else ""
        ident = ' id="newyear-note-title"' if i == 0 else ""
        parts.append(f"<p{cls}{ident}>{escaped}</p>")

    lang = "en" if lang == "en" else "th"
    label = "ข้อความจากเรา"
    characters = "".join(sorted(set(" ".join(PARAGRAPHS) + "×" + label)))
    font_url = "https://fonts.googleapis.com/css2?" + urlencode(
        [("family", "Trirong:wght@500"), ("family", "Sarabun:wght@400"), ("display", "swap"), ("text", characters)]
    )
    phrase_breaks = {
        "Wishing you all good health and a happy heart.": " and a happy heart.",
        "May everything you hope for come true,": " come true,",
        "and may this be a year of luck, wealth,": " of luck, wealth,",
        "Thanks again for being on this journey with us…": " on this journey with us…",
    }

    def english_content(i, lines):
        if i in (1, 2, 3):
            rendered = []
            for line in lines:
                content = html.escape(line)
                split = phrase_breaks.get(line)
                if split:
                    first = line[:-len(split)]
                    # Keep the original single line unless the available width requires wrapping.
                    content = (
                        f'<span class="newyear-note-en-phrase">{html.escape(first)}</span> '
                        f'<span class="newyear-note-en-phrase">{html.escape(split[1:])}</span>'
                    )
                rendered.append(f'<span class="newyear-note-en-line">{content}</span>')
            return "".join(rendered)
        return "<br>".join(html.escape(line) for line in lines)

    english_parts = []
    for i, lines in enumerate(EN_LINES):
        cls = f' class="{classes[i]}"' if i in classes else ""
        ident = ' id="newyear-note-title"' if i == 0 else ""
        english_parts.append(f"<p{cls}{ident}>{english_content(i, lines)}</p>")

    def inner(parts_list):
        return [part[part.index(">") + 1:-len("</p>")] for part in parts_list]

    translations = {
        "th": {"label": label, "close": "ปิดข้อความ", "paragraphs": inner(parts), "font": font_url},
        "en": {"label": "A message from us", "close": "Close message", "paragraphs": inner(english_parts)},
    }
    script = JS.replace("__NEWYEAR_TRANSLATIONS__", json.dumps(translations, ensure_ascii=False).replace("<", "\\u003c"))
    close_label = "Close message" if lang == "en" else "ปิดข้อความ"
    font_link = f'<link id="newyear-note-font" rel="stylesheet" href="{html.escape(font_url, quote=True)}">' if lang == "th" else ""
    if lang == "en":
        # Cormorant Garamond is already provided by the site's stylesheet.
        label = translations["en"]["label"]
        parts = english_parts
    return (
        font_link +
        f'<style id="newyear-note-style">{CSS}</style>'
        f'<aside id="newyear-note" lang="{lang}" aria-labelledby="newyear-note-title" '
        f'data-remaining-ms="{remaining_ms}">'
        f'<div class="newyear-note-closebar"><button type="button" class="newyear-note-close" aria-label="{close_label}">×</button></div>'
        '<button type="button" class="newyear-note-open" aria-expanded="false" aria-controls="newyear-note-content">'
        '<svg class="newyear-note-art" viewBox="0 0 120 76" aria-hidden="true" focusable="false">'
        '<defs>'
        '<linearGradient id="ny-scroll-body" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#a77d48"/><stop offset=".16" stop-color="#e9d0a2"/>'
        '<stop offset=".4" stop-color="#fff2d0"/><stop offset=".72" stop-color="#ecd3a6"/>'
        '<stop offset="1" stop-color="#a77b45"/></linearGradient>'
        '<linearGradient id="ny-scroll-ribbon" x1="0" x2="1">'
        '<stop offset="0" stop-color="#321849"/><stop offset=".5" stop-color="#6c3e85"/>'
        '<stop offset="1" stop-color="#38204f"/></linearGradient>'
        '<radialGradient id="ny-scroll-seal" cx=".35" cy=".3" r=".75">'
        '<stop offset="0" stop-color="#87506f"/><stop offset=".58" stop-color="#60304f"/>'
        '<stop offset="1" stop-color="#3e1d3d"/></radialGradient>'
        '</defs>'
        '<path d="M53 42 L47 69 L54 65 L58 72 L62 46 Z" fill="#452450" stroke="#c9a85c" stroke-width=".7"/>'
        '<path d="M65 43 L72 69 L65 66 L61 72 L57 46 Z" fill="#59315f" stroke="#c9a85c" stroke-width=".7"/>'
        '<path d="M17 17 C43 14 80 14 103 17 L105 53 C79 57 41 57 17 53 Z" fill="url(#ny-scroll-body)" stroke="#d4af37" stroke-width="1.1"/>'
        '<path d="M19 21 C45 18 78 18 101 21" fill="none" stroke="#fff6dd" stroke-width=".8" opacity=".7"/>'
        '<ellipse cx="17" cy="35" rx="9" ry="18" fill="#e8d0a3" stroke="#d4af37" stroke-width="1.2"/>'
        '<path d="M17 21 C10 21 10 47 17 49 C24 50 25 27 18 26 C13 26 13 42 17 43 C21 43 21 32 17.5 32" fill="none" stroke="#8e6538" stroke-width="1.3" stroke-linecap="round"/>'
        '<ellipse cx="104" cy="35" rx="5.5" ry="18" fill="#cdaa75" stroke="#d4af37" stroke-width="1.2"/>'
        '<path d="M104 21 C100 26 100 44 104 49 C108 46 108 28 104 28" fill="none" stroke="#7e5833" stroke-width="1.1"/>'
        '<path d="M53 15.5 L66 15.5 L67 55 L54 55.5 Z" fill="url(#ny-scroll-ribbon)" stroke="#c9a85c" stroke-width=".65"/>'
        '<path d="M60 23 C63 22 65 24 67 25 C70 25 72 28 72 30 C75 32 74 35 73 37 C74 40 71 43 69 44 C67 47 64 47 62 48 C59 50 56 47 54 46 C51 46 49 43 48 41 C46 38 47 35 47 33 C46 30 49 27 51 26 C54 23 57 24 60 23 Z" fill="url(#ny-scroll-seal)" stroke="#d4af37" stroke-width=".9"/>'
        '<circle cx="60" cy="35.5" r="8.6" fill="none" stroke="#e3c681" stroke-width=".65" opacity=".8"/>'
        '<path d="M63.5 29.6 C57.2 29.3 53.9 35.8 57.2 40 C59.2 42.4 63.2 42.2 65.1 39.7 C59.6 40.4 57.9 32.9 63.5 29.6 Z" fill="#f3dfaa"/>'
        '</svg>'
        f'<span class="newyear-note-label">{label}</span></button>'
        '<div class="newyear-note-roll" aria-hidden="true" hidden></div>'
        '<div class="newyear-note-content" id="newyear-note-content" tabindex="0" hidden>'
        + " ".join(parts)
        + '</div><div class="newyear-note-roll" aria-hidden="true" hidden></div></aside>'
        + "<script>" + script + "<" + "/script>"
    )


def inject(body: bytes, lang: str = "th") -> bytes:
    note = render(lang)
    if not note:
        return body
    page = body.decode("utf-8")
    index = page.rfind("</body>")
    if index < 0:
        return body
    return (page[:index] + note + page[index:]).encode("utf-8")
