/* The Cue: pick one face-down card; the server draws and enforces 3 free draws per Bangkok day. */
(function () {
  "use strict";
  const FAN = 18;
  const COPY = {
    th: {
      title: "เลือกไพ่ 1 ใบ",
      prompt: "ตั้งคำถามในใจ แล้วเลือกไพ่ 1 ใบ",
      left: (remaining, limit) => "ฟรีวันนี้ " + remaining + "/" + limit + " ครั้ง",
      shuffle: "สับไพ่ใหม่",
      again: "เปิดใบใหม่",
      done: "วันนี้เปิดไพ่ครบ 3 ครั้งแล้ว พรุ่งนี้กลับมาเปิดใหม่ได้นะ",
      fan: "เลือกไพ่ 1 ใบ",
      pick: (n) => "เลือกไพ่ใบที่ " + n,
      fail: "เปิดไพ่ไม่สำเร็จ ลองใหม่อีกครั้งนะ",
      loadFail: "โหลดไม่สำเร็จ ลองรีเฟรชอีกครั้งนะ",
      alt: (cue) => "ไพ่ The Cue: " + cue,
      home: "กลับหน้าแรก",
    },
    en: {
      title: "Pick 1 card",
      prompt: "Ask your question in your mind, then pick 1 card",
      left: (remaining, limit) => remaining + "/" + limit + " free draws left today",
      shuffle: "Shuffle",
      again: "Draw another",
      done: "You've used today's 3 Cue draws. Come back tomorrow.",
      fan: "Pick 1 card",
      pick: (n) => "Pick card " + n,
      fail: "Could not open a card. Please try again.",
      loadFail: "Could not load. Please refresh and try again.",
      alt: (cue) => "The Cue card: " + cue,
      home: "Back to home",
    },
  };
  const $ = (id) => document.getElementById(id);
  const pick = $("cue-pick"), fan = $("cue-fan"), result = $("cue-result");
  const inner = $("cue-flip-inner"), faceImg = $("cue-face-img"), backImg = $("cue-back-img");
  const meaning = $("cue-meaning"), actions = $("cue-actions"), again = $("cue-again");
  const done = $("cue-done"), limitBox = $("cue-limit"), left = $("cue-left"), errorBox = $("cue-error");
  const title = $("cue-title"), prompt = $("cue-prompt"), limitDone = $("cue-limit-done");
  const shuffle = $("cue-shuffle");
  const homeLink = document.querySelector(".cue-home a");
  if (!pick || !fan || !result) return;

  let state = { remaining: 3, limit: 3 };
  let busy = false;
  let started = false;
  let lastCard = null;
  const standalone = document.body.classList.contains("cue-page");

  function lang() {
    const htmlLang = String(document.documentElement.lang || "").toLowerCase();
    if (htmlLang === "en" || htmlLang === "th") return htmlLang;
    if (document.documentElement.getAttribute("data-boot-lang") === "en") return "en";
    try {
      const saved = localStorage.getItem("duang-lang");
      if (saved === "en" || saved === "th") return saved;
    } catch (e) {}
    return "th";
  }

  function t() {
    return COPY[lang()] || COPY.th;
  }

  function applyCopy() {
    const dict = t();
    if (title) title.textContent = dict.title;
    if (prompt) prompt.textContent = dict.prompt;
    if (shuffle) shuffle.textContent = dict.shuffle;
    if (again) again.textContent = dict.again;
    if (done) done.textContent = dict.done;
    if (limitDone) limitDone.textContent = dict.done;
    if (fan) fan.setAttribute("aria-label", dict.fan);
    if (homeLink) homeLink.textContent = dict.home;
    if (faceImg && lastCard) faceImg.alt = dict.alt(lastCard.cue);
    showLeft();
    fan.querySelectorAll(".cue-card").forEach((btn, i) => {
      btn.setAttribute("aria-label", dict.pick(i + 1));
    });
  }

  function showError(msg) {
    errorBox.textContent = msg || "";
    errorBox.hidden = !msg;
  }

  function showLeft() {
    if (!left) return;
    left.textContent = t().left(state.remaining, state.limit);
  }

  function showShuffle(on) {
    if (shuffle) shuffle.hidden = !on;
  }

  async function api(path, options) {
    const res = await fetch(path, Object.assign({ credentials: "same-origin", cache: "no-store" }, options || {}));
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    return { res, data };
  }

  function buildFan() {
    const dict = t();
    fan.innerHTML = "";
    fan.classList.remove("is-busy");
    for (let i = 0; i < FAN; i++) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "cue-card";
      b.style.setProperty("--n", String(i));
      b.style.zIndex = String(i + 1);
      b.setAttribute("aria-label", dict.pick(i + 1));
      const img = document.createElement("img");
      img.src = state.back || "/oracle/card-back-cue.webp?v=1";
      img.alt = "";
      img.width = 480;
      img.height = 654;
      b.appendChild(img);
      b.addEventListener("click", () => choose(b));
      fan.appendChild(b);
    }
  }

  function showPick() {
    result.hidden = true;
    limitBox.hidden = true;
    pick.hidden = false;
    showShuffle(true);
    buildFan();
  }

  function showLimit() {
    pick.hidden = true;
    result.hidden = true;
    limitBox.hidden = false;
    showShuffle(false);
  }

  function applyQuota(data) {
    if (typeof data.remaining === "number") state.remaining = data.remaining;
    if (typeof data.limit === "number") state.limit = data.limit;
    if (data.back) {
      state.back = data.back;
      if (backImg) backImg.src = data.back;
    }
    showLeft();
  }

  function preload(src) {
    return new Promise((resolve) => {
      const im = new Image();
      im.onload = resolve;
      im.onerror = resolve;
      im.src = src;
    });
  }

  async function choose(button) {
    if (busy) return;
    busy = true;
    showError("");
    fan.classList.add("is-busy");
    button.classList.add("is-chosen");
    try {
      const { res, data } = await api("/api/cue/draw", { method: "POST" });
      if (res.status === 429 && data.code === "cue_limit") {
        applyQuota(data);
        showLimit();
        return;
      }
      if (!res.ok || !data.card) throw new Error(data.error || t().fail);
      await preload(data.card.image);
      await new Promise((r) => setTimeout(r, 380));
      inner.classList.remove("is-flipped");
      meaning.classList.remove("is-shown");
      lastCard = data.card;
      faceImg.src = data.card.image;
      faceImg.alt = t().alt(data.card.cue);
      meaning.textContent = data.card.meaningTh;
      applyQuota(data);
      pick.hidden = true;
      limitBox.hidden = true;
      result.hidden = false;
      showShuffle(false);
      actions.hidden = state.remaining <= 0;
      done.hidden = state.remaining > 0;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        inner.classList.add("is-flipped");
        meaning.classList.add("is-shown");
      }));
    } catch (e) {
      showError(e && e.message ? e.message : t().fail);
      fan.classList.remove("is-busy");
      button.classList.remove("is-chosen");
    } finally {
      busy = false;
    }
  }

  async function loadState() {
    applyCopy();
    try {
      const { res, data } = await api("/api/cue/state");
      if (!res.ok) throw new Error(t().loadFail);
      applyQuota(data);
      if (state.remaining <= 0) showLimit();
      else showPick();
    } catch (e) {
      showError(t().loadFail);
    }
  }

  if (shuffle) {
    shuffle.addEventListener("click", () => {
      if (busy) return;
      if (state.remaining <= 0) { showLimit(); return; }
      showPick();
    });
  }

  again.addEventListener("click", () => {
    if (state.remaining <= 0) { showLimit(); return; }
    showPick();
  });

  window.MoonCue = {
    open() {
      applyCopy();
      if (!started) {
        started = true;
        loadState();
      }
    },
    close() {},
    applyLang() {
      applyCopy();
    },
  };

  if (standalone) window.MoonCue.open();
})();
