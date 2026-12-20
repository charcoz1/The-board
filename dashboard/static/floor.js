/* 16-bit pixel-art trading floor renderer */

(function () {
  const canvas = document.getElementById("floor-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const wrap = document.getElementById("floor-canvas-wrap");
  const inspector = document.getElementById("review-inspector");
  const inspectorTitle = document.getElementById("inspector-title");
  const inspectorBody = document.getElementById("inspector-body");

  const W = 1024;
  const H = 640;
  canvas.width = W;
  canvas.height = H;

  const desks = {
    scan: { x: 70, y: 318, role: "SCAN", color: "#ff6b6b", agent: "volume_scanner" },
    news: { x: 390, y: 318, role: "NEWS", color: "#3dff9a", agent: "news_catalyst" },
    size: { x: 70, y: 478, role: "SIZE", color: "#4cc9ff", agent: "tactician" },
    brain: { x: 390, y: 478, role: "BRAIN", color: "#d4a5ff", agent: "brain" },
    chief: { x: 760, y: 248, role: "CHIEF", color: "#ffb347", agent: "skeptic" },
  };

  let t0 = performance.now();
  let packets = [];
  let inspecting = null;
  let latest = window.deskState || {};

  function reduced() {
    return Boolean(window.floorReducedMotion);
  }

  function px(n) { return Math.round(n); }

  function fill(x, y, w, h, color) {
    ctx.fillStyle = color;
    ctx.fillRect(px(x), px(y), px(w), px(h));
  }

  function text(str, x, y, color, size) {
    ctx.fillStyle = color || "#e8eefc";
    ctx.font = (size || 10) + "px 'Share Tech Mono', monospace";
    ctx.fillText(String(str), px(x), px(y));
  }

  function screenState() {
    return (latest && latest.market_screen) || {};
  }

  function deskData(id) {
    const desksPayload = screenState().desks || {};
    return desksPayload[id] || {};
  }

  function barsFor(id) {
    const data = deskData(id);
    if (data.bars && data.bars.length) return data.bars;
    const screen = screenState();
    const symbol = data.symbol || screen.active_symbol;
    return ((screen.bars || {})[symbol] || screen.active_bars || latest.candles || []);
  }

  function drawRoom() {
    fill(0, 0, W, H, "#0b1020");
    // Ribbed navy wall
    for (let x = 0; x < W; x += 16) {
      fill(x, 0, 16, 228, x % 32 === 0 ? "#1a2744" : "#152038");
      fill(x + 14, 0, 2, 228, "#243656");
    }
    // Neon trim
    fill(0, 226, W, 4, "#ff4fd8");
    fill(0, 230, W, 3, "#3df0ff");
    // Floor tiles
    for (let y = 233; y < H; y += 18) {
      for (let x = 0; x < W; x += 18) {
        const shade = ((x + y) / 18) % 2 === 0 ? "#3a2a4a" : "#433254";
        fill(x, y, 18, 18, shade);
        fill(x, y, 18, 1, "#2a1e38");
      }
    }
    // Banner
    fill(900, 28, 70, 86, "#2a1840");
    fill(904, 32, 62, 78, "#3b2160");
    fill(918, 46, 34, 34, "#ff4fd8");
    fill(926, 54, 18, 18, "#3df0ff");
    text("DESK", 918, 100, "#f4d7ff", 10);
    // Plant
    fill(978, 168, 18, 28, "#6b3f24");
    fill(970, 132, 34, 40, "#1f8a4c");
    fill(976, 118, 22, 22, "#39c46a");
    fill(984, 108, 12, 16, "#7dffb0");
  }

  function drawCandles(bars, x, y, w, h, opts) {
    opts = opts || {};
    fill(x, y, w, h, "#071018");
    fill(x, y, w, 1, "#1d3a4a");
    if (!bars || !bars.length) {
      text("NO BARS", x + 6, y + h / 2, "#89a", 9);
      return;
    }
    const highs = bars.map((b) => Number(b.high));
    const lows = bars.map((b) => Number(b.low));
    let minP = Math.min.apply(null, lows);
    let maxP = Math.max.apply(null, highs);
    if (opts.sl) minP = Math.min(minP, Number(opts.sl));
    if (opts.tp) maxP = Math.max(maxP, Number(opts.tp));
    const span = Math.max(0.01, maxP - minP);
    const n = bars.length;
    const step = w / Math.max(n, 1);
    const closes = [];
    bars.forEach((b, i) => {
      const cx = x + i * step + step / 2;
      const yH = y + 4 + (1 - (Number(b.high) - minP) / span) * (h - 8);
      const yL = y + 4 + (1 - (Number(b.low) - minP) / span) * (h - 8);
      const yO = y + 4 + (1 - (Number(b.open) - minP) / span) * (h - 8);
      const yC = y + 4 + (1 - (Number(b.close) - minP) / span) * (h - 8);
      const up = Number(b.close) >= Number(b.open);
      ctx.strokeStyle = up ? "#39ff88" : "#ff4d6d";
      ctx.beginPath();
      ctx.moveTo(cx, yH);
      ctx.lineTo(cx, yL);
      ctx.stroke();
      fill(cx - Math.max(1, step * 0.28), Math.min(yO, yC), Math.max(2, step * 0.56), Math.max(1, Math.abs(yC - yO)), up ? "#39ff88" : "#ff4d6d");
      closes.push({ x: cx, y: yC, c: Number(b.close) });
    });
    if (opts.ma !== false && closes.length > 2) {
      ctx.strokeStyle = "#3df0ff";
      ctx.beginPath();
      closes.forEach((p, i) => {
        const slice = closes.slice(Math.max(0, i - 4), i + 1);
        const avg = slice.reduce((s, q) => s + q.y, 0) / slice.length;
        if (i === 0) ctx.moveTo(p.x, avg);
        else ctx.lineTo(p.x, avg);
      });
      ctx.stroke();
    }
    if (opts.level) {
      const ly = y + 4 + (1 - (Number(opts.level) - minP) / span) * (h - 8);
      ctx.strokeStyle = "rgba(255,191,60,0.8)";
      ctx.beginPath();
      ctx.moveTo(x + 2, ly);
      ctx.lineTo(x + w - 2, ly);
      ctx.stroke();
    }
    if (opts.tp) {
      const ty = y + 4 + (1 - (Number(opts.tp) - minP) / span) * (h - 8);
      ctx.strokeStyle = "#39ff88";
      ctx.beginPath();
      ctx.moveTo(x + 2, ty);
      ctx.lineTo(x + w - 2, ty);
      ctx.stroke();
    }
    if (opts.sl) {
      const sy = y + 4 + (1 - (Number(opts.sl) - minP) / span) * (h - 8);
      ctx.strokeStyle = "#ff4d6d";
      ctx.beginPath();
      ctx.moveTo(x + 2, sy);
      ctx.lineTo(x + w - 2, sy);
      ctx.stroke();
    }
  }

  function drawLine(bars, x, y, w, h, color) {
    fill(x, y, w, h, "#071018");
    if (!bars || bars.length < 2) return;
    const closes = bars.map((b) => Number(b.close));
    const minP = Math.min.apply(null, closes);
    const maxP = Math.max.apply(null, closes);
    const span = Math.max(0.01, maxP - minP);
    ctx.strokeStyle = color || "#3df0ff";
    ctx.beginPath();
    closes.forEach((c, i) => {
      const pxX = x + (i / (closes.length - 1)) * (w - 4) + 2;
      const pxY = y + 3 + (1 - (c - minP) / span) * (h - 6);
      if (i === 0) ctx.moveTo(pxX, pxY);
      else ctx.lineTo(pxX, pxY);
    });
    ctx.stroke();
  }

  function drawBars(values, x, y, w, h, color) {
    fill(x, y, w, h, "#071018");
    if (!values || !values.length) return;
    const maxV = Math.max.apply(null, values.concat([1]));
    const step = w / values.length;
    values.forEach((v, i) => {
      const bh = Math.max(2, (v / maxV) * (h - 4));
      fill(x + i * step + 1, y + h - bh - 2, Math.max(2, step - 2), bh, color || "#ffbf3c");
    });
  }

  function drawGiantScreen() {
    const screen = screenState();
    const big = (screen.desks && screen.desks.big_screen) || {};
    const symbol = big.symbol || screen.active_symbol || "NVDA";
    const bars = big.bars || screen.active_bars || [];
    const price = Number(big.price || (bars.length ? bars[bars.length - 1].close : 0));
    fill(248, 22, 430, 176, "#0a0f18");
    fill(254, 28, 418, 164, "#05080f");
    fill(258, 32, 410, 18, "#101826");
    text(symbol + " · " + (screen.interval || "15M") + " · ACTIVE SETUP", 264, 45, "#9fffe0", 11);
    text((screen.source_label || "REAL DATA"), 560, 45, screen.real_data ? "#39ff88" : "#ffbf3c", 10);
    drawCandles(bars, 262, 54, 348, 128, { ma: true, level: price });
    fill(612, 54, 54, 128, "#081018");
    const tagY = 108;
    fill(614, tagY, 50, 18, price >= Number((bars[0] || {}).open || price) ? "#0f3d28" : "#3d1520");
    text(price ? price.toFixed(2) : "--", 616, tagY + 13, "#ffbf3c", 11);
  }

  function drawMonitor(x, y, w, h, glow) {
    fill(x - 2, y - 2, w + 4, h + 4, "#1a2233");
    fill(x, y, w, h, "#071018");
    ctx.strokeStyle = glow || "#3df0ff";
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
  }

  function drawBot(x, y, color, bob) {
    const dy = reduced() ? 0 : Math.round(Math.sin(bob) * 1);
    fill(x + 10, y + 18 + dy, 18, 16, color); // body
    fill(x + 12, y + 8 + dy, 14, 12, "#f2d2b6"); // head
    fill(x + 14, y + 12 + dy, 3, 3, "#1a1a1a");
    fill(x + 21, y + 12 + dy, 3, 3, "#1a1a1a");
    fill(x + 8, y + 34, 22, 8, "#2a3348"); // chair
    fill(x + 6, y + 40, 4, 10, "#1b2233");
    fill(x + 28, y + 40, 4, 10, "#1b2233");
  }

  function drawDesk(id) {
    const spec = desks[id];
    const data = deskData(id);
    const bars = barsFor(id);
    const bob = (performance.now() - t0) / 180 + spec.x;
    // shadow
    fill(spec.x + 8, spec.y + 78, 150, 10, "rgba(0,0,0,0.28)");
    // triple monitors
    drawMonitor(spec.x, spec.y, 58, 46, spec.color);
    drawMonitor(spec.x + 62, spec.y - 8, 64, 54, spec.color);
    drawMonitor(spec.x + 130, spec.y, 58, 46, spec.color);

    if (id === "scan") {
      drawLine(bars, spec.x + 2, spec.y + 2, 54, 42, "#ffd0d0");
      const rvol = Number(data.rvol || 1);
      drawBars([rvol * 0.4, rvol * 0.7, rvol, rvol * 0.8, rvol * 1.1], spec.x + 64, spec.y - 6, 60, 38, "#ff6b6b");
      text("SCAN", spec.x + 76, spec.y + 40, "#ffd0d0", 11);
      const vols = bars.slice(-8).map((b) => Number(b.volume || 1));
      drawBars(vols, spec.x + 132, spec.y + 2, 54, 42, "#ffbf3c");
    } else if (id === "news") {
      drawCandles(bars, spec.x + 2, spec.y + 2, 54, 42, { ma: false });
      fill(spec.x + 64, spec.y - 6, 60, 50, "#071018");
      text("NEWS", spec.x + 76, spec.y + 10, "#b8ffd4", 11);
      const headlines = data.headlines || [];
      text((headlines[0] || data.symbol || "NEWS").slice(0, 11), spec.x + 66, spec.y + 26, "#d7ffe8", 8);
      text((headlines[1] || "LIVE FEED").slice(0, 11), spec.x + 66, spec.y + 38, "#9ad7b8", 8);
      const sent = Number(data.sentiment || 0);
      fill(spec.x + 134, spec.y + 18, 50, 12, "#1a2233");
      fill(spec.x + 134, spec.y + 18, Math.max(2, ((sent + 1) / 2) * 50), 12, sent >= 0 ? "#39ff88" : "#ff4d6d");
    } else if (id === "size") {
      drawCandles(bars, spec.x + 2, spec.y + 2, 54, 42, { ma: false, tp: data.take_profit, sl: data.stop_loss });
      fill(spec.x + 64, spec.y - 6, 60, 50, "#071018");
      text("SIZE", spec.x + 78, spec.y + 10, "#c8f1ff", 11);
      text("1% $" + Number(data.dollar_risk || 0).toFixed(0), spec.x + 66, spec.y + 26, "#9fe7ff", 9);
      text("R:R " + Number(data.risk_reward || 0).toFixed(2), spec.x + 66, spec.y + 38, "#9fe7ff", 9);
      drawBars([1, 2, 3, 4, Math.max(1, Number(data.shares || 1) / 20)], spec.x + 132, spec.y + 2, 54, 42, "#4cc9ff");
    } else if (id === "brain") {
      const wr = Number(data.win_rate_pct || 0);
      drawLine(bars.length ? bars : [{ close: 40 }, { close: 42 }, { close: wr || 45 }, { close: (wr || 45) + 2 }, { close: wr || 48 }], spec.x + 2, spec.y + 2, 54, 42, "#d4a5ff");
      fill(spec.x + 64, spec.y - 6, 60, 50, "#071018");
      text("BRAIN", spec.x + 72, spec.y + 10, "#f0ddff", 11);
      text(String(data.regime || "QUIET"), spec.x + 68, spec.y + 28, "#e6ccff", 10);
      const tops = (data.top_tickers || []).slice(0, 5).map((t) => Number(t.win_rate_pct || t.trades || 1));
      drawBars(tops.length ? tops : [2, 3, 1, 4, 2], spec.x + 132, spec.y + 2, 54, 42, "#ffbf3c");
    }

    // desk + bot
    fill(spec.x + 8, spec.y + 54, 172, 18, "#6b3f24");
    fill(spec.x + 8, spec.y + 52, 172, 4, "#8a5530");
    drawBot(spec.x + 70, spec.y + 56, spec.color, bob);
    const labelPrice = Number(data.price || 0);
    text((data.symbol || screenState().active_symbol || "NVDA") + " $" + (labelPrice ? labelPrice.toFixed(2) : "--"), spec.x + 8, spec.y + 104, "#e8eefc", 12);
  }

  function drawChief() {
    const spec = desks.chief;
    const data = deskData("chief");
    const bob = (performance.now() - t0) / 220;
    fill(spec.x + 10, spec.y + 92, 170, 12, "rgba(0,0,0,0.28)");
    // orange executive chair
    fill(spec.x + 70, spec.y + 28, 46, 40, "#e07a2f");
    fill(spec.x + 76, spec.y + 18, 34, 16, "#f0a050");
    // chief character
    const dy = reduced() ? 0 : Math.round(Math.sin(bob) * 1);
    fill(spec.x + 84, spec.y + 34 + dy, 20, 18, "#1d2a4a");
    fill(spec.x + 86, spec.y + 22 + dy, 16, 14, "#f2d2b6");
    fill(spec.x + 89, spec.y + 27 + dy, 3, 3, "#111");
    fill(spec.x + 96, spec.y + 27 + dy, 3, 3, "#111");
    fill(spec.x + 80, spec.y + 8, 40, 12, "#ffb347");
    text("CHIEF", spec.x + 84, spec.y + 18, "#2a1808", 9);
    // mahogany desk
    fill(spec.x + 18, spec.y + 68, 180, 22, "#6b3a22");
    fill(spec.x + 18, spec.y + 66, 180, 4, "#8a4e2c");
    // phone
    fill(spec.x + 28, spec.y + 58, 16, 10, "#222");
    fill(spec.x + 32, spec.y + 54, 8, 6, "#444");
    // papers
    fill(spec.x + 70, spec.y + 56, 28, 12, "#f4f0d8");
    fill(spec.x + 74, spec.y + 52, 28, 12, "#fff7c2");
    // lamp
    fill(spec.x + 168, spec.y + 40, 6, 26, "#c9a227");
    fill(spec.x + 158, spec.y + 34, 26, 10, "#ffe08a");
    fill(spec.x + 150, spec.y + 44, 42, 28, "rgba(255, 210, 90, 0.12)");

    const stage = (latest.active_pipeline && latest.active_pipeline.stage) || "IDLE";
    let pill = data.summary || "STANDING BY";
    if (data.command) pill = data.command + " " + (data.symbol || "") + " " + (data.confidence || "") + "%";
    else if (stage && stage !== "IDLE") pill = "VETTING " + ((latest.active_pipeline && latest.active_pipeline.symbol) || data.symbol || "NVDA") + "...";
    fill(spec.x + 24, spec.y - 8, 176, 16, "#1a1208");
    text(String(pill).slice(0, 26), spec.x + 28, spec.y + 4, "#ffe7b0", 10);
  }

  function drawPackets() {
    if (reduced()) return;
    packets.forEach((p) => {
      fill(p.x, p.y, 6, 6, p.color);
    });
  }

  function spawnPipeline(pipeline) {
    if (reduced()) return;
    const path = [
      { x: 150, y: 360, color: "#ff6b6b" },
      { x: 470, y: 360, color: "#3dff9a" },
      { x: 150, y: 520, color: "#4cc9ff" },
      { x: 840, y: 300, color: "#ffb347" },
      { x: 460, y: 120, color: "#39ff88" },
    ];
    packets.push({
      i: 0,
      x: path[0].x,
      y: path[0].y,
      color: "#fff",
      path: path,
      symbol: pipeline && pipeline.symbol,
    });
  }

  function stepPackets() {
    packets.forEach((p) => {
      const next = p.path[Math.min(p.i + 1, p.path.length - 1)];
      p.x += (next.x - p.x) * 0.08;
      p.y += (next.y - p.y) * 0.08;
      if (Math.hypot(next.x - p.x, next.y - p.y) < 6) p.i += 1;
    });
    packets = packets.filter((p) => p.i < p.path.length - 1);
  }

  function hitTest(mx, my) {
    const ids = ["scan", "news", "size", "brain", "chief"];
    for (const id of ids) {
      const d = desks[id];
      const w = id === "chief" ? 210 : 196;
      const h = id === "chief" ? 120 : 108;
      if (mx >= d.x && mx <= d.x + w && my >= d.y - 10 && my <= d.y + h) return id;
    }
    if (mx >= 248 && mx <= 678 && my >= 22 && my <= 198) return "screen";
    return null;
  }

  function canvasPoint(ev) {
    const rect = canvas.getBoundingClientRect();
    return {
      x: ((ev.clientX - rect.left) / rect.width) * W,
      y: ((ev.clientY - rect.top) / rect.height) * H,
    };
  }

  function inspect(id) {
    inspecting = id;
    const data = deskData(id === "screen" ? "big_screen" : id);
    const screen = screenState();
    inspector.hidden = false;
    const titles = {
      scan: "SCAN · Volume Scanner",
      news: "NEWS · Catalyst Desk",
      size: "SIZE · Risk Tactician",
      brain: "BRAIN · Adaptive Memory",
      chief: "CHIEF · Final Verdict",
      screen: "GIANT WALL SCREEN",
    };
    inspectorTitle.textContent = titles[id] || "Live Review Inspector";
    const bars = data.bars || screen.active_bars || [];
    const last = bars.length ? bars[bars.length - 1] : {};
    let html = `<p><strong>${data.symbol || screen.active_symbol || "NVDA"}</strong> · ${screen.source_label || ""}</p>`;
    html += `<p>Last $${Number(data.price || last.close || 0).toFixed(2)} · ${Number(data.change_pct || 0).toFixed(2)}%</p>`;
    if (id === "scan") {
      html += `<p>RVOL ${Number(data.rvol || 0).toFixed(2)}x · flow ${data.flow || "NEUTRAL"}</p><p>${data.summary || ""}</p>`;
    } else if (id === "news") {
      html += `<p>Sentiment ${Number(data.sentiment || 0).toFixed(2)}</p><ul>${(data.headlines || []).map((h) => "<li>" + h + "</li>").join("")}</ul>`;
    } else if (id === "size") {
      html += `<p>Entry $${Number(data.entry || 0).toFixed(2)} · SL $${Number(data.stop_loss || 0).toFixed(2)} · TP $${Number(data.take_profit || 0).toFixed(2)}</p>`;
      html += `<p>1% risk $${Number(data.dollar_risk || 0).toFixed(0)} · ${data.shares || 0} sh · R:R ${Number(data.risk_reward || 0).toFixed(2)} · ATR ${Number(data.atr || 0).toFixed(2)}</p>`;
    } else if (id === "brain") {
      html += `<p>Regime ${data.regime || "QUIET"} · win ${Number(data.win_rate_pct || 0).toFixed(1)}%</p>`;
      html += `<ul>${(data.lessons || []).map((h) => "<li>" + h + "</li>").join("")}</ul>`;
    } else if (id === "chief") {
      html += `<p>${data.command || "REVIEW"} ${data.confidence || ""}%</p><p>${data.reasoning || data.summary || ""}</p>`;
    } else {
      html += `<p>${bars.length} real candles on the wall screen.</p>`;
    }
    inspectorBody.innerHTML = html;
  }

  function closeInspector() {
    inspecting = null;
    inspector.hidden = true;
  }

  function resize() {
    // Keep internal pixel buffer; CSS scales with nearest-neighbor.
    canvas.width = W;
    canvas.height = H;
  }

  function frame(now) {
    latest = window.deskState || latest;
    ctx.imageSmoothingEnabled = false;
    drawRoom();
    drawGiantScreen();
    drawChief();
    drawDesk("scan");
    drawDesk("news");
    drawDesk("size");
    drawDesk("brain");
    stepPackets();
    drawPackets();
    requestAnimationFrame(frame);
  }

  canvas.addEventListener("click", (ev) => {
    const p = canvasPoint(ev);
    const id = hitTest(p.x, p.y);
    if (id) inspect(id);
  });
  document.getElementById("inspector-close").addEventListener("click", closeInspector);
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") closeInspector();
  });

  document.getElementById("sim-trade-btn").addEventListener("click", () => {
    const badge = document.getElementById("sim-badge");
    badge.hidden = false;
    spawnPipeline({ symbol: screenState().active_symbol || "NVDA", stage: "SIM" });
    inspect("chief");
  });

  function renderMobileLabels(st) {
    const box = document.getElementById("floor-mobile-labels");
    if (!box) return;
    const desksPayload = ((st && st.market_screen) || {}).desks || {};
    const rows = [
      ["SCAN", desksPayload.scan],
      ["NEWS", desksPayload.news],
      ["SIZE", desksPayload.size],
      ["BRAIN", desksPayload.brain],
    ];
    box.innerHTML = rows.map(([role, desk]) => {
      const price = Number((desk && desk.price) || 0);
      return `<span>${role} ${(desk && desk.symbol) || "NVDA"} $${price ? price.toFixed(2) : "--"}</span>`;
    }).join("");
  }

  window.floorOnState = function (st) {
    latest = st || latest;
    renderMobileLabels(latest);
  };
  window.floorOnPipeline = function (pipeline) { spawnPipeline(pipeline); };
  window.floorInspect = inspect;

  window.addEventListener("resize", resize);
  resize();
  requestAnimationFrame(frame);
})();
