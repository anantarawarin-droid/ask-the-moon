/* เซียมซี — press and hold, release, a stick falls out; the backend draws a fortune. */
(function () {
  "use strict";

  var TOTAL = 2;
  var scene = document.getElementById("bw-scene");
  var layer = document.getElementById("fx-layer");
  var lede = document.getElementById("ss-lede");
  var heartsBox = document.getElementById("ss-hearts");
  var hearts = Array.prototype.slice.call(heartsBox.querySelectorAll(".ss-heart"));
  var result = document.getElementById("ss-result");
  var resultLeaf = document.getElementById("ss-result-leaf");
  var fortuneEl = document.getElementById("ss-fortune");
  var againBtn = document.getElementById("ss-again");
  var shareBtn = document.getElementById("ss-share");
  var note = document.getElementById("ss-note");

  var state = "idle"; // idle | busy | result
  var left = TOTAL;
  // billing state from the server (1 credit = 2 draws; the 2nd draw is kept server-side)
  var billing = { loaded: false, loggedIn: false, credits: 0, pendingDraw: false };
  var finishedPair = false; // right after the free 2nd draw: show 0 hearts until back at the willow
  var current = null; // { fortune, leaf }
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---- ambient motes ----
  var MOTES = [[18,22,2.6,.8],[31,14,2.0,.65],[62,18,2.4,.75],[74,30,1.9,.6],[12,48,2.2,.65],[86,52,2.6,.75],[22,66,1.9,.55],[80,70,2.1,.6],[45,12,1.8,.55],[68,60,1.7,.5],[9,33,1.8,.5],[90,40,2.0,.55]];
  document.getElementById("fx-motes").innerHTML = MOTES.map(function (m, i) {
    var d = 7 + (i % 5) * 1.3, dl = -(i * 0.9), dx = (i % 2 ? -1 : 1) * (4 + (i % 3) * 2);
    return '<i style="left:' + m[0] + '%;top:' + m[1] + '%;width:' + m[2] + 'px;height:' + m[2] + 'px;--o:' + m[3] + ';--d:' + d + 's;--dl:' + dl + 's;--dx:' + dx + 'px;opacity:' + m[3] + '"></i>';
  }).join("");

  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function renderHearts() {
    // On the willow with no paid draw waiting, the next tap starts a new credit: show the 2 draws it gives.
    var shown = left;
    if (state !== "result" && !finishedPair && billing.loaded && !billing.pendingDraw) shown = TOTAL;
    if (state !== "result" && billing.pendingDraw) shown = 1;
    hearts.forEach(function (h, i) {
      var lit = i < shown;
      h.classList.toggle("lit", lit);
      h.classList.toggle("dark", !lit);
    });
    heartsBox.setAttribute("aria-label", "สิทธิ์เสี่ยงทาย " + shown + " ครั้ง");
    renderCost();
  }

  function renderCost() {
    // Quiet line under the hearts, only on the willow when the next tap costs a credit.
    var cost = document.getElementById("ss-cost");
    if (!cost) return;
    var idleWillow = state === "idle";
    if (!idleWillow || !billing.loaded) { cost.hidden = true; return; }
    if (billing.pendingDraw) { cost.hidden = true; return; }
    if (!billing.loggedIn) cost.textContent = "เข้าสู่ระบบเพื่อเสี่ยงทาย · 1 เครดิต = 2 ครั้ง";
    else if (billing.credits < 1) cost.textContent = "เครดิตของคุณหมดแล้ว · เติมเครดิตเพื่อเสี่ยงทายต่อ";
    else cost.textContent = "เสี่ยงทาย 2 ครั้ง ใช้ 1 เครดิต";
    cost.hidden = false;
  }

  function loadState() {
    return fetch("/api/siamsee/state", { cache: "no-store", credentials: "same-origin" })
      .then(function (res) { return res.json(); })
      .then(function (d) {
        if (d && d.ok) {
          billing = { loaded: true, loggedIn: !!d.loggedIn, credits: Number(d.credits) || 0, pendingDraw: !!d.pendingDraw };
        }
        renderHearts();
      })
      .catch(function () { billing.loaded = true; renderHearts(); });
  }

  function showNote(text) {
    note.textContent = text || "";
    note.hidden = !text;
  }

  function drawError(status, data) {
    var err = new Error("draw failed " + status);
    err.status = status;
    err.code = data && data.code;
    return err;
  }

  function drawFromServer() {
    return fetch("/api/siamsee/draw", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", cache: "no-store", credentials: "same-origin" })
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (data) {
          if (!res.ok) throw drawError(res.status, data);
          return data;
        });
      })
      .then(function (data) {
        if (!data || typeof data.fortune !== "string" || (data.leaf !== "gold" && data.leaf !== "silver")) throw new Error("bad draw");
        if (typeof data.drawsLeft === "number") {
          left = data.drawsLeft;
          finishedPair = !data.charged;
          billing.loaded = true;
          billing.loggedIn = true;
          billing.credits = Number(data.credits) || 0;
          billing.pendingDraw = !!data.pendingDraw;
        }
        return { fortune: data.fortune, leaf: data.leaf };
      });
  }

  function preload(src) {
    return new Promise(function (resolve) {
      var img = new Image();
      img.onload = img.onerror = function () { resolve(); };
      img.src = src;
    });
  }


  // ---- เซียมซี: press and hold; sticks pop up one at a time; release drops the raised stick ----
  var holdBtn = document.getElementById("ss-hold");
  var cupWrap = document.getElementById("ss-cupwrap");
  var sepSticks = Array.prototype.slice.call(document.querySelectorAll("#ss-cup .ss-stick.ss-sep"));
  var holding = false;
  var cycleTimer = null;
  var cycleIdx = -1;
  var raised = null;

  var STICK_SVG = '<svg viewBox="0 0 16 120" aria-hidden="true"><defs>' +
    '<linearGradient id="fsStick" x1="0" x2="1" y1="0" y2="0"><stop offset="0%" stop-color="#56070d"/><stop offset="26%" stop-color="#a3161f"/><stop offset="45%" stop-color="#cc2f36"/><stop offset="60%" stop-color="#a81720"/><stop offset="84%" stop-color="#7a0d15"/><stop offset="100%" stop-color="#440509"/></linearGradient>' +
    '<linearGradient id="fsGold" x1="0" x2="1" y1="0" y2="0"><stop offset="0%" stop-color="#8a6a22"/><stop offset="40%" stop-color="#f4e0a0"/><stop offset="65%" stop-color="#d4af52"/><stop offset="100%" stop-color="#7a5a1a"/></linearGradient></defs>' +
    '<rect x="3" y="3" width="10" height="114" rx="3" fill="url(#fsStick)"/><rect x="3" y="3" width="10" height="13" rx="3" fill="url(#fsGold)"/><rect x="3" y="13" width="10" height="3" fill="url(#fsGold)"/></svg>';

  function clearFx() {
    layer.querySelectorAll(".ss-fallen").forEach(function (el) { el.remove(); });
    sepSticks.forEach(function (s) { s.classList.remove("up"); s.style.opacity = ""; });
    raised = null;
  }

  function stepCycle() {
    if (raised) raised.classList.remove("up");
    cycleIdx = (cycleIdx + 1) % sepSticks.length;
    raised = sepSticks[cycleIdx];
    raised.classList.add("up");
  }

  function beginHold() {
    if (state !== "idle" || holding) return;
    holding = true;
    holdBtn.classList.add("is-held");
    scene.classList.add("is-shaking");
    showNote("");
    if (!sepSticks.length) return;
    stepCycle();
    if (!reduceMotion) cycleTimer = setInterval(stepCycle, 230);
  }

  // The raised stick jumps out of the cylinder, tumbles and lands in front of it.
  function dropStick() {
    var stick = raised;
    if (cycleTimer) { clearInterval(cycleTimer); cycleTimer = null; }
    scene.classList.remove("is-shaking");
    var sr = scene.getBoundingClientRect();
    var x0 = sr.width * 0.5, y0 = sr.height * 0.22;
    if (stick) {
      var br = stick.getBoundingClientRect();
      x0 = br.left + br.width / 2 - sr.left;
      y0 = br.top - sr.top;
    }
    var el = document.createElement("div");
    el.className = "ss-fallen";
    el.innerHTML = STICK_SVG;
    layer.appendChild(el);
    if (stick) stick.style.opacity = "0";
    var dir = x0 > sr.width * 0.5 ? 1 : -1;
    var landX = sr.width * 0.5 + dir * sr.width * 0.2;
    var landY = sr.height * 0.62;
    if (reduceMotion) {
      el.style.opacity = "1";
      el.style.transform = "translate(" + landX + "px," + landY + "px) translate(-50%,-50%) rotate(" + (dir * 64) + "deg)";
      return wait(250).then(function () { return el; });
    }
    return new Promise(function (resolve) {
      var DUR = 1050, start = null;
      function frame(now) {
        if (start === null) start = now;
        var t = Math.min((now - start) / DUR, 1);
        var x, y, rot;
        if (t < 0.42) {
          // rise out of the mouth
          var u = t / 0.42, e = 1 - Math.pow(1 - u, 2);
          x = x0 + dir * 10 * e;
          y = y0 - 70 * e;
          rot = dir * 12 * e;
        } else {
          // tumble down and settle
          var u = (t - 0.42) / 0.58, e = u * u;
          x = x0 + dir * 10 + (landX - x0 - dir * 10) * u;
          y = y0 - 70 + (landY - (y0 - 70)) * e - Math.sin(u * Math.PI) * 10;
          rot = dir * (12 + 52 * u + Math.sin(u * Math.PI * 2) * 10 * (1 - u));
        }
        el.style.opacity = String(Math.min(t / 0.08, 1));
        el.style.transform = "translate(" + x.toFixed(1) + "px," + y.toFixed(1) + "px) translate(-50%,-50%) rotate(" + rot.toFixed(2) + "deg)";
        if (t < 1) requestAnimationFrame(frame);
        else resolve(el);
      }
      requestAnimationFrame(frame);
    });
  }

  function showResult(draw, fallen) {
    current = draw;
    fortuneEl.textContent = draw.fortune;
    result.classList.remove("show", "leaf-in", "text-in", "out");
    result.hidden = true;
    scene.classList.add("fx-veil");
    var ms = reduceMotion ? 200 : 480;
    if (fallen) {
      fallen.style.transition = "opacity " + ms + "ms ease-out";
      fallen.style.opacity = "0";
    }
    return wait(ms + 40).then(function () {
      if (fallen) fallen.remove();
      result.hidden = false;
      return new Promise(function (resolve) {
        requestAnimationFrame(function () {
          requestAnimationFrame(function () { result.classList.add("show", "leaf-in"); resolve(); });
        });
      });
    }).then(function () {
      return wait(reduceMotion ? 200 : 520);
    }).then(function () {
      result.classList.add("text-in");
      renderHearts();
      return wait(reduceMotion ? 300 : 900);
    }).then(function () {
      state = "result";
      scene.classList.add("is-result");
      scene.classList.remove("is-busy");
    });
  }

  function releaseHold() {
    if (!holding) return;
    holding = false;
    holdBtn.classList.remove("is-held");
    if (state !== "idle") return;
    state = "busy";
    scene.classList.add("is-busy");
    holdBtn.hidden = true;
    // the backend picks the fortune when released; how long it was held plays no part
    var drawP = drawFromServer();
    drawP.catch(function () {});
    dropStick().then(function (fallen) {
      return drawP.then(function (draw) {
        return wait(reduceMotion ? 100 : 380).then(function () { return showResult(draw, fallen); });
      });
    }).catch(function (err) {
      layer.innerHTML = "";
      clearFx();
      scene.classList.remove("is-busy", "is-shaking", "fx-veil");
      state = "idle";
      holdBtn.hidden = false;
      if (err && err.status === 401 && err.code === "login_required") {
        window.location.href = "/?login=1";
        return;
      }
      if (err && err.status === 402) {
        billing.credits = 0;
        billing.pendingDraw = false;
        renderHearts();
        window.location.href = "/#pricing";
        return;
      }
      showNote("แสงจันทร์ยังไม่ตอบกลับ ลองกดค้างไว้อีกครั้งนะ");
    });
  }

  function resetToCylinder() {
    result.classList.add("out");
    scene.classList.add("fx-clearing");
    scene.classList.remove("fx-veil");
    var fade = reduceMotion ? 250 : 350;
    var clear = reduceMotion ? 300 : 450;
    return wait(fade).then(function () {
      result.hidden = true;
      result.classList.remove("show", "leaf-in", "text-in", "out");
      fortuneEl.textContent = "";
      current = null;
      clearFx();
      return wait(Math.max(0, clear - fade));
    }).then(function () {
      scene.classList.remove("fx-clearing", "is-result");
      state = "idle";
      finishedPair = false;
      holdBtn.hidden = false;
      renderHearts();
    });
  }

  holdBtn.addEventListener("pointerdown", function (ev) {
    if (ev.button !== undefined && ev.button !== 0) return;
    ev.preventDefault();
    try { holdBtn.setPointerCapture(ev.pointerId); } catch (e) {}
    beginHold();
  });
  holdBtn.addEventListener("pointerup", function (ev) { ev.preventDefault(); releaseHold(); });
  holdBtn.addEventListener("pointercancel", function () { releaseHold(); });
  holdBtn.addEventListener("contextmenu", function (ev) { ev.preventDefault(); });
  holdBtn.addEventListener("keydown", function (ev) {
    if (ev.key !== " " && ev.key !== "Enter") return;
    ev.preventDefault();
    if (!ev.repeat) beginHold();
  });
  holdBtn.addEventListener("keyup", function (ev) {
    if (ev.key !== " " && ev.key !== "Enter") return;
    ev.preventDefault();
    releaseHold();
  });
  holdBtn.addEventListener("click", function (ev) { ev.preventDefault(); });

  loadState();
  window.addEventListener("pageshow", function (ev) { if (ev.persisted) loadState(); });

  againBtn.addEventListener("click", function (ev) {
    ev.stopPropagation();
    if (state !== "result") return;
    state = "busy";
    resetToCylinder();
  });

  // ---- share as image: clean canvas card in the site's dark-luxury look ----
  function loadImg(src) {
    return new Promise(function (resolve, reject) {
      var img = new Image();
      img.onload = function () { resolve(img); };
      img.onerror = reject;
      img.src = src;
    });
  }

  function wrapThai(ctx, text, maxWidth) {
    // Prefer Intl.Segmenter (word boundaries); fall back to spaces.
    var units;
    if (window.Intl && Intl.Segmenter) {
      var seg = new Intl.Segmenter("th", { granularity: "word" });
      units = Array.from(seg.segment(text), function (s) { return s.segment; });
    } else {
      units = text.split(/(\s+)/);
    }
    var lines = [], line = "";
    units.forEach(function (u) {
      var test = line + u;
      if (ctx.measureText(test).width > maxWidth && line.trim()) {
        lines.push(line.trim());
        line = u.replace(/^\s+/, "");
      } else {
        line = test;
      }
    });
    if (line.trim()) lines.push(line.trim());
    return lines;
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function renderCard(draw) {
    var W = 1080, H = 1350;
    var c = document.createElement("canvas");
    c.width = W; c.height = H;
    var ctx = c.getContext("2d");
    var fontsReady = (document.fonts && document.fonts.load)
      ? Promise.all([
          document.fonts.load('600 64px "Noto Serif Thai"'),
          document.fonts.load('400 40px "Noto Serif Thai"'),
          document.fonts.load('500 30px "Noto Serif Thai"')
        ]).catch(function () {})
      : Promise.resolve();
    return fontsReady.then(function () {
      // background
      var bg = ctx.createLinearGradient(0, 0, 0, H);
      bg.addColorStop(0, "#1b0f33");
      bg.addColorStop(0.55, "#120a24");
      bg.addColorStop(1, "#0a0614");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, W, H);
      var glow = ctx.createRadialGradient(W / 2, H * 0.36, 60, W / 2, H * 0.42, H * 0.6);
      glow.addColorStop(0, "rgba(120, 86, 190, 0.16)");
      glow.addColorStop(1, "rgba(120, 86, 190, 0)");
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, W, H);
      var veil = ctx.createRadialGradient(W / 2, H * 0.4, 80, W / 2, H * 0.45, H * 0.75);
      veil.addColorStop(0, "rgba(18, 10, 36, 0.2)");
      veil.addColorStop(1, "rgba(8, 4, 18, 0.7)");
      ctx.fillStyle = veil;
      ctx.fillRect(0, 0, W, H);
      // thin gold frame
      ctx.strokeStyle = "rgba(212, 175, 55, 0.38)";
      ctx.lineWidth = 2;
      roundRect(ctx, 44, 44, W - 88, H - 88, 34);
      ctx.stroke();
      ctx.strokeStyle = "rgba(212, 175, 55, 0.14)";
      ctx.lineWidth = 1;
      roundRect(ctx, 58, 58, W - 116, H - 116, 26);
      ctx.stroke();

      // title
      ctx.textAlign = "center";
      ctx.textBaseline = "alphabetic";
      var tg = ctx.createLinearGradient(0, 96, 0, 176);
      tg.addColorStop(0, "#fff6d6"); tg.addColorStop(0.6, "#d4af37"); tg.addColorStop(1, "#a8842c");
      ctx.fillStyle = tg;
      ctx.font = '600 62px "Noto Serif Thai", serif';
      ctx.fillText("เซียมซี", W / 2, 168);

      // halo + one plain stick (no number)
      var stH = 250, stW = 24;
      var stTop = 226;
      var halo = ctx.createRadialGradient(W / 2, stTop + stH * 0.45, 10, W / 2, stTop + stH * 0.45, 230);
      halo.addColorStop(0, "rgba(255, 232, 170, 0.22)"); halo.addColorStop(0.5, "rgba(220, 190, 255, 0.07)");
      halo.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = halo;
      ctx.fillRect(W / 2 - 260, stTop - 80, 520, 420);
      ctx.save();
      ctx.shadowColor = "rgba(255, 226, 150, 0.3)";
      ctx.shadowBlur = 26;
      var sg = ctx.createLinearGradient(W / 2 - stW / 2, 0, W / 2 + stW / 2, 0);
      sg.addColorStop(0, "#56070d"); sg.addColorStop(0.26, "#a3161f"); sg.addColorStop(0.45, "#cc2f36");
      sg.addColorStop(0.6, "#a81720"); sg.addColorStop(0.84, "#7a0d15"); sg.addColorStop(1, "#440509");
      ctx.fillStyle = sg;
      roundRect(ctx, W / 2 - stW / 2, stTop, stW, stH, 7);
      ctx.fill();
      ctx.restore();
      var gg = ctx.createLinearGradient(W / 2 - stW / 2, 0, W / 2 + stW / 2, 0);
      gg.addColorStop(0, "#8a6a22"); gg.addColorStop(0.4, "#f4e0a0"); gg.addColorStop(0.65, "#d4af52"); gg.addColorStop(1, "#7a5a1a");
      ctx.fillStyle = gg;
      roundRect(ctx, W / 2 - stW / 2, stTop, stW, 34, 7);
      ctx.fill();
      ctx.fillRect(W / 2 - stW / 2, stTop + 26, stW, 8);

      // divider
      var dy = stTop + stH + 62;
      var dl = ctx.createLinearGradient(W / 2 - 170, 0, W / 2 - 22, 0);
      dl.addColorStop(0, "rgba(212,175,55,0)"); dl.addColorStop(1, "rgba(212,175,55,0.65)");
      ctx.strokeStyle = dl; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(W / 2 - 170, dy); ctx.lineTo(W / 2 - 22, dy); ctx.stroke();
      var dr = ctx.createLinearGradient(W / 2 + 22, 0, W / 2 + 170, 0);
      dr.addColorStop(0, "rgba(212,175,55,0.65)"); dr.addColorStop(1, "rgba(212,175,55,0)");
      ctx.strokeStyle = dr;
      ctx.beginPath(); ctx.moveTo(W / 2 + 22, dy); ctx.lineTo(W / 2 + 170, dy); ctx.stroke();
      ctx.save();
      ctx.translate(W / 2, dy); ctx.rotate(Math.PI / 4);
      ctx.strokeStyle = "rgba(226, 196, 120, 0.8)"; ctx.lineWidth = 1.6;
      ctx.strokeRect(-7, -7, 14, 14);
      ctx.restore();

      // fortune text, sized to fit
      var top = dy + 78, bottom = H - 190, maxW = W - 250;
      var size = 40, lines, lh;
      do {
        ctx.font = '400 ' + size + 'px "Noto Serif Thai", serif';
        lines = wrapThai(ctx, draw.fortune, maxW);
        lh = size * 1.9;
        if (top + lines.length * lh <= bottom || size <= 28) break;
        size -= 2;
      } while (true);
      ctx.fillStyle = "#f6f0e6";
      ctx.textAlign = "left";
      var blockH = lines.length * lh;
      var y0 = top + Math.max(0, (bottom - top - blockH) / 2) + size * 1.25;
      lines.forEach(function (ln, i) {
        var w = ctx.measureText(ln).width;
        ctx.fillText(ln, (W - w) / 2, y0 + i * lh);
      });

      // footer brand
      ctx.textAlign = "center";
      ctx.fillStyle = "rgba(217, 203, 168, 0.75)";
      ctx.font = '500 30px "Noto Serif Thai", serif';
      ctx.fillText("ถามจันทร์ · Ask the Moon", W / 2, H - 108);

      return new Promise(function (resolve) { c.toBlob(resolve, "image/png"); });
    });
  }

  function downloadBlob(blob, name) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }

  shareBtn.addEventListener("click", function (ev) {
    ev.stopPropagation();
    if (!current) return;
    var draw = current;
    shareBtn.disabled = true;
    renderCard(draw).then(function (blob) {
      if (!blob) throw new Error("no blob");
      var file = null;
      try { file = new File([blob], "siamsee.png", { type: "image/png" }); } catch (e) { file = null; }
      if (file && navigator.canShare && navigator.share && navigator.canShare({ files: [file] })) {
        return navigator.share({ files: [file] }).catch(function (err) {
          if (err && err.name === "AbortError") return;
          downloadBlob(blob, "siamsee.png");
        });
      }
      downloadBlob(blob, "siamsee.png");
    }).catch(function () {
      showNote("สร้างภาพไม่สำเร็จ ลองอีกครั้งนะ");
    }).then(function () { shareBtn.disabled = false; });
  });

  renderHearts();

  // Debug/testing hook (read-only state)
  window.__siamsee = { get state() { return state; }, get left() { return left; }, get current() { return current; }, renderCard: function () { return current ? renderCard(current) : null; } };
})();
