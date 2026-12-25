/* The Cue: pick one face-down card; the server draws and enforces 3 free draws per Bangkok day. */
(function () {
  "use strict";
  const FAN = 9;
  const $ = (id) => document.getElementById(id);
  const pick = $("cue-pick"), fan = $("cue-fan"), result = $("cue-result");
  const inner = $("cue-flip-inner"), faceImg = $("cue-face-img"), backImg = $("cue-back-img");
  const meaning = $("cue-meaning"), actions = $("cue-actions"), again = $("cue-again");
  const done = $("cue-done"), limitBox = $("cue-limit"), left = $("cue-left"), errorBox = $("cue-error");
  let state = { remaining: 3, limit: 3 };
  let busy = false;

  function showError(msg) {
    errorBox.textContent = msg || "";
    errorBox.hidden = !msg;
  }

  function showLeft() {
    left.textContent = "ฟรีวันนี้ " + state.remaining + "/" + state.limit + " ครั้ง";
  }

  async function api(path, options) {
    const res = await fetch(path, Object.assign({ credentials: "same-origin", cache: "no-store" }, options || {}));
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    return { res, data };
  }

  function buildFan() {
    fan.innerHTML = "";
    fan.classList.remove("is-busy");
    for (let i = 0; i < FAN; i++) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "cue-card";
      b.style.setProperty("--n", String(i));
      b.style.zIndex = String(i + 1);
      b.setAttribute("aria-label", "เลือกไพ่ใบที่ " + (i + 1));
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
    buildFan();
  }

  function showLimit() {
    pick.hidden = true;
    result.hidden = true;
    limitBox.hidden = false;
  }

  function applyQuota(data) {
    if (typeof data.remaining === "number") state.remaining = data.remaining;
    if (typeof data.limit === "number") state.limit = data.limit;
    if (data.back) {
      state.back = data.back;
      backImg.src = data.back;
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
      if (!res.ok || !data.card) throw new Error(data.error || "เปิดไพ่ไม่สำเร็จ ลองใหม่อีกครั้งนะ");
      await preload(data.card.image);
      await new Promise((r) => setTimeout(r, 380));
      inner.classList.remove("is-flipped");
      meaning.classList.remove("is-shown");
      faceImg.src = data.card.image;
      faceImg.alt = "ไพ่ The Cue: " + data.card.cue;
      meaning.textContent = data.card.meaningTh;
      applyQuota(data);
      pick.hidden = true;
      limitBox.hidden = true;
      result.hidden = false;
      actions.hidden = state.remaining <= 0;
      done.hidden = state.remaining > 0;
      result.scrollIntoView({ block: "nearest", behavior: "smooth" });
      requestAnimationFrame(() => requestAnimationFrame(() => {
        inner.classList.add("is-flipped");
        meaning.classList.add("is-shown");
      }));
    } catch (e) {
      showError(e && e.message ? e.message : "เปิดไพ่ไม่สำเร็จ ลองใหม่อีกครั้งนะ");
      fan.classList.remove("is-busy");
      button.classList.remove("is-chosen");
    } finally {
      busy = false;
    }
  }

  again.addEventListener("click", () => {
    if (state.remaining <= 0) { showLimit(); return; }
    showPick();
    pick.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });

  (async function init() {
    try {
      const { res, data } = await api("/api/cue/state");
      if (!res.ok) throw new Error("โหลดไม่สำเร็จ ลองรีเฟรชอีกครั้งนะ");
      applyQuota(data);
      if (state.remaining <= 0) showLimit();
      else showPick();
    } catch (e) {
      showError("โหลดไม่สำเร็จ ลองรีเฟรชอีกครั้งนะ");
    }
  })();
})();
