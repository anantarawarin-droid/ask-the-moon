/* โพธิ์เงิน โพธิ์ทอง — tap the willow, the backend draws a fortune + gold/silver bodhi leaf. */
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

  // ---- step 2: ripple at the tap point ----
  function ripple(x, y) {
    var rip = document.createElement("div");
    rip.className = "fx-ripple";
    rip.style.left = x + "px";
    rip.style.top = y + "px";
    rip.innerHTML = '<span class="r1"></span><span class="r2"></span><span class="core"></span>';
    layer.appendChild(rip);
    scene.classList.remove("fx-sway");
    void scene.offsetWidth;
    scene.classList.add("fx-sway");
    setTimeout(function () { rip.remove(); scene.classList.remove("fx-sway"); }, 1300);
  }

  // ---- step 3: spark + leaf drifting down a smooth curve ----
  function revealLeaf(leaf, x, y) {
    var rect = scene.getBoundingClientRect();
    var W = rect.width, H = rect.height;
    var sx = Math.min(Math.max(x, W * 0.22), W * 0.78);
    var sy = Math.min(Math.max(y, H * 0.18), H * 0.5);
    var silver = leaf === "silver";

    var spark = document.createElement("div");
    spark.className = "fx-spark" + (silver ? " silver" : "");
    spark.style.left = sx + "px";
    spark.style.top = sy + "px";
    layer.appendChild(spark);

    if (reduceMotion) {
      return wait(500).then(function () { spark.remove(); });
    }

    var ex = W * 0.5, ey = H * 0.66;
    var dir = sx > W * 0.5 ? -1 : 1;
    var bend = W * 0.07 * dir;
    var c1x = sx + bend * 0.4, c1y = sy + (ey - sy) * 0.35;
    var c2x = ex + bend, c2y = sy + (ey - sy) * 0.7;
    function bez(t) {
      var u = 1 - t;
      return {
        x: u*u*u*sx + 3*u*u*t*c1x + 3*u*t*t*c2x + t*t*t*ex,
        y: u*u*u*sy + 3*u*u*t*c1y + 3*u*t*t*c2y + t*t*t*ey
      };
    }

    var NS = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", "fx-trail");
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.setAttribute("preserveAspectRatio", "none");
    var gid = "fxTg" + Date.now();
    var col = silver ? "#e6edfb" : "#f6e2a0";
    var d = "M" + sx + " " + sy + " C" + c1x + " " + c1y + " " + c2x + " " + c2y + " " + ex + " " + ey;
    svg.innerHTML = '<defs><linearGradient id="' + gid + '" x1="0" y1="' + sy + '" x2="0" y2="' + ey + '" gradientUnits="userSpaceOnUse">' +
      '<stop offset="0" stop-color="' + col + '" stop-opacity="0"/><stop offset="0.5" stop-color="' + col + '" stop-opacity="0.7"/><stop offset="1" stop-color="' + col + '" stop-opacity="0.12"/></linearGradient></defs>' +
      '<path d="' + d + '" fill="none" stroke="url(#' + gid + ')" stroke-width="1.1" stroke-linecap="round"/>';
    layer.appendChild(svg);

    var dust = document.createElement("div");
    dust.className = "fx-dust" + (silver ? " silver" : "");
    var dh = "";
    for (var i = 1; i <= 11; i++) {
      var t = i / 12, p = bez(t);
      var off = ((i % 3) - 1) * 5;
      var s = 1.4 + ((i * 7) % 5) * 0.25;
      dh += '<i style="left:' + (p.x + off) + 'px;top:' + p.y + 'px;width:' + s + 'px;height:' + s + 'px;--o:' + (0.5 + ((i * 3) % 4) * 0.07) + ';--dl:' + (0.15 + t * 0.7) + 's"></i>';
    }
    dust.innerHTML = dh;
    layer.appendChild(dust);

    var img = document.createElement("img");
    img.className = "fx-leaf" + (silver ? " silver" : "");
    img.src = silver ? "/bodhi-silver.png" : "/bodhi-gold.png";
    img.alt = "";
    layer.appendChild(img);

    return new Promise(function (resolve) {
      var DUR = 1200, DELAY = 220;
      var start = null;
      function frame(now) {
        if (start === null) start = now;
        var e = now - start - DELAY;
        if (e < 0) { requestAnimationFrame(frame); return; }
        svg.classList.add("on");
        var t = Math.min(e / DUR, 1);
        var te = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2; // ease in-out
        var p = bez(te);
        var rot = 18 * Math.sin(te * Math.PI * 1.15) - 6 * te + 4 * Math.sin(te * Math.PI * 3);
        var sc = 0.7 + 0.3 * Math.min(te * 2.5, 1);
        var op = Math.min(e / 260, 1);
        img.style.opacity = String(op);
        img.style.transform = "translate(" + p.x + "px," + p.y + "px) translate(-50%,-50%) rotate(" + rot.toFixed(2) + "deg) scale(" + sc.toFixed(3) + ")";
        if (t < 1) requestAnimationFrame(frame);
        else resolve({ img: img, svg: svg, dust: dust, spark: spark, x: ex, y: ey });
      }
      requestAnimationFrame(frame);
    });
  }

  // ---- step 4: veil + fortune (single-leaf handoff) ----
  function clearFx() {
    layer.querySelectorAll(".fx-leaf, .fx-trail, .fx-dust, .fx-spark, .fx-ripple").forEach(function (el) { el.remove(); });
  }

  // Falling leaf dissolves into a soft glow; resolves only once it is fully gone and removed.
  function dissolveLeaf(falling) {
    if (!falling) return wait(reduceMotion ? 0 : 120);
    var els = [falling.img, falling.svg, falling.dust, falling.spark].filter(Boolean);
    var ms = reduceMotion ? 200 : 480;
    els.forEach(function (el) {
      el.style.transition = "opacity " + ms + "ms ease-out, filter " + ms + "ms ease-out";
    });
    if (falling.img) {
      var silver = falling.img.classList.contains("silver");
      falling.img.style.filter = silver
        ? "drop-shadow(0 0 18px rgba(230, 238, 255, 0.95)) brightness(1.35) blur(2px)"
        : "drop-shadow(0 0 18px rgba(255, 230, 160, 0.95)) brightness(1.35) blur(2px)";
    }
    els.forEach(function (el) { el.style.opacity = "0"; });
    return wait(ms + 40).then(function () {
      els.forEach(function (el) { el.remove(); });
      clearFx();
    });
  }

  function showResult(draw, falling) {
    current = draw;
    var silver = draw.leaf === "silver";
    resultLeaf.src = silver ? "/bodhi-silver.png" : "/bodhi-gold.png";
    fortuneEl.textContent = draw.fortune;
    result.classList.toggle("silver", silver);
    result.classList.remove("show", "leaf-in", "text-in", "out");
    result.hidden = true;
    // night veil dims/blurs in while the drifting leaf dissolves into glow
    scene.classList.add("fx-veil");
    return dissolveLeaf(falling).then(function () {
      // falling leaf is 100% gone: now bloom the result leaf in its halo
      result.hidden = false;
      return new Promise(function (resolve) {
        requestAnimationFrame(function () {
          requestAnimationFrame(function () { result.classList.add("show", "leaf-in"); resolve(); });
        });
      });
    }).then(function () {
      return wait(reduceMotion ? 200 : 520);
    }).then(function () {
      // then the gold divider, fortune text and buttons
      result.classList.add("text-in");
      renderHearts();
      return wait(reduceMotion ? 300 : 900);
    }).then(function () {
      state = "result";
      scene.classList.add("is-result");
      scene.classList.remove("is-busy");
    });
  }

  function startDraw(x, y) {
    if (state !== "idle") return;
    state = "busy";
    scene.classList.add("is-busy");
    clearFx(); // never carry a leaf over from a previous draw
    showNote("");
    ripple(x, y);

    var drawP = drawFromServer();
    var failed = false;
    drawP.catch(function () { failed = true; });

    wait(reduceMotion ? 250 : 450)
      .then(function () { return drawP; })
      .then(function (draw) {
        return preload(draw.leaf === "silver" ? "/bodhi-silver.png" : "/bodhi-gold.png").then(function () { return draw; });
      })
      .then(function (draw) {
        return Promise.resolve(revealLeaf(draw.leaf, x, y)).then(function (falling) {
          return wait(reduceMotion ? 0 : 120).then(function () { return showResult(draw, falling); });
        });
      })
      .catch(function (err) {
        layer.innerHTML = "";
        scene.classList.remove("is-busy", "fx-sway");
        state = "idle";
        if (err && err.status === 401 && err.code === "login_required") {
          // same account login as paid readings (the home page opens its login)
          window.location.href = "/?login=1";
          return;
        }
        if (err && err.status === 402) {
          // out of credits: the site's existing buy-credits section
          billing.credits = 0;
          billing.pendingDraw = false;
          renderHearts();
          window.location.href = "/#pricing";
          return;
        }
        showNote("แสงจันทร์ยังไม่ตอบกลับ ลองแตะที่ต้นหลิวอีกครั้งนะ");
      });
  }

  function resetToWillow() {
    // mist clears: fortune overlay fades out while the willow unblurs/brightens at the same time
    result.classList.add("out");
    scene.classList.add("fx-clearing");
    scene.classList.remove("fx-veil");
    var fade = reduceMotion ? 250 : 350;
    var clear = reduceMotion ? 300 : 450;
    return wait(fade).then(function () {
      result.hidden = true; // only after the fade has finished
      result.classList.remove("show", "leaf-in", "text-in", "out");
      fortuneEl.textContent = "";
      current = null;
      clearFx();
      return wait(Math.max(0, clear - fade));
    }).then(function () {
      scene.classList.remove("fx-clearing", "is-result");
      state = "idle";
      finishedPair = false;
      renderHearts();
    });
  }

  function pointFromEvent(ev) {
    var rect = scene.getBoundingClientRect();
    var x = (typeof ev.clientX === "number" && (ev.clientX || ev.clientY)) ? ev.clientX - rect.left : rect.width * 0.42;
    var y = (typeof ev.clientX === "number" && (ev.clientX || ev.clientY)) ? ev.clientY - rect.top : rect.height * 0.36;
    return { x: x, y: y };
  }

  scene.addEventListener("click", function (ev) {
    if (state !== "idle") return;
    var p = pointFromEvent(ev);
    startDraw(p.x, p.y);
  });
  scene.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" && ev.key !== " ") return;
    if (ev.target !== scene) return;
    ev.preventDefault();
    if (state !== "idle") return;
    var rect = scene.getBoundingClientRect();
    startDraw(rect.width * 0.42, rect.height * 0.36);
  });

  loadState();
  window.addEventListener("pageshow", function (ev) { if (ev.persisted) loadState(); });

  againBtn.addEventListener("click", function (ev) {
    ev.stopPropagation();
    if (state !== "result") return;
    state = "busy";
    resetToWillow();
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
    var silver = draw.leaf === "silver";
    var fontsReady = (document.fonts && document.fonts.load)
      ? Promise.all([
          document.fonts.load('600 64px "Noto Serif Thai"'),
          document.fonts.load('400 40px "Noto Serif Thai"'),
          document.fonts.load('500 30px "Noto Serif Thai"')
        ]).catch(function () {})
      : Promise.resolve();
    return Promise.all([fontsReady, loadImg(silver ? "/bodhi-silver.png" : "/bodhi-gold.png"), loadImg("/willow-night.jpg")]).then(function (r) {
      var leaf = r[1], willow = r[2];
      // background
      var bg = ctx.createLinearGradient(0, 0, 0, H);
      bg.addColorStop(0, "#1b0f33");
      bg.addColorStop(0.55, "#120a24");
      bg.addColorStop(1, "#0a0614");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, W, H);
      // faint willow, veiled
      ctx.save();
      ctx.globalAlpha = 0.16;
      var s = Math.max(W / willow.width, H / willow.height);
      ctx.drawImage(willow, (W - willow.width * s) / 2, (H - willow.height * s) / 2, willow.width * s, willow.height * s);
      ctx.restore();
      var veil = ctx.createRadialGradient(W / 2, H * 0.4, 80, W / 2, H * 0.45, H * 0.75);
      veil.addColorStop(0, "rgba(18, 10, 36, 0.35)");
      veil.addColorStop(1, "rgba(8, 4, 18, 0.85)");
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
      ctx.fillText("โพธิ์เงิน โพธิ์ทอง", W / 2, 168);

      // halo + leaf
      var leafH = 250, leafW = leaf.width * (leafH / leaf.height);
      var leafTop = 226;
      var halo = ctx.createRadialGradient(W / 2, leafTop + leafH * 0.45, 10, W / 2, leafTop + leafH * 0.45, 230);
      if (silver) {
        halo.addColorStop(0, "rgba(226, 234, 252, 0.26)"); halo.addColorStop(0.5, "rgba(200, 196, 255, 0.07)");
      } else {
        halo.addColorStop(0, "rgba(255, 232, 170, 0.26)"); halo.addColorStop(0.5, "rgba(220, 190, 255, 0.07)");
      }
      halo.addColorStop(1, "rgba(0, 0, 0, 0)");
      ctx.fillStyle = halo;
      ctx.fillRect(W / 2 - 260, leafTop - 80, 520, 420);
      ctx.save();
      ctx.shadowColor = silver ? "rgba(214, 226, 250, 0.35)" : "rgba(255, 226, 150, 0.35)";
      ctx.shadowBlur = 28;
      ctx.drawImage(leaf, W / 2 - leafW / 2, leafTop, leafW, leafH);
      ctx.restore();

      // divider
      var dy = leafTop + leafH + 62;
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
        // centre each line for a calm card look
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
      try { file = new File([blob], "pho-ngern-pho-thong.png", { type: "image/png" }); } catch (e) { file = null; }
      if (file && navigator.canShare && navigator.share && navigator.canShare({ files: [file] })) {
        return navigator.share({ files: [file] }).catch(function (err) {
          if (err && err.name === "AbortError") return;
          downloadBlob(blob, "pho-ngern-pho-thong.png");
        });
      }
      downloadBlob(blob, "pho-ngern-pho-thong.png");
    }).catch(function () {
      showNote("สร้างภาพไม่สำเร็จ ลองอีกครั้งนะ");
    }).then(function () { shareBtn.disabled = false; });
  });

  renderHearts();

  // Debug/testing hook (read-only state)
  window.__siamsee = { get state() { return state; }, get left() { return left; }, get current() { return current; }, renderCard: function () { return current ? renderCard(current) : null; } };
})();
