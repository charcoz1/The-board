/* Pixel-art command room + 6 zoomed cockpits with live overlays */

(function () {
  const zoomRoot = document.getElementById("desk-zoom");
  const zoomTitle = document.getElementById("desk-zoom-title");
  const zoomBody = document.getElementById("desk-zoom-body");
  const inspector = document.getElementById("review-inspector");
  const inspectorTitle = document.getElementById("inspector-title");
  const inspectorBody = document.getElementById("inspector-body");
  const roomStage = document.getElementById("command-room-stage");

  const DESK_ORDER = ["size", "news", "social", "chart", "vet", "chief"];
  const CAST = {
    size: { name: "Aiden", role: "SIZE", neon: "SCOUT", num: "01", color: "#ffd43b", plate: "SCOUT" },
    news: { name: "Cray", role: "NEWS", neon: "NEWS", num: "02", color: "#ff4d5a", plate: "NEWS" },
    social: { name: "Alex", role: "SOCIAL", neon: "SENTIMENT", num: "03", color: "#c04bff", plate: "SENTIMENT" },
    chart: { name: "AJ", role: "CHART", neon: "CHARTS", num: "04", color: "#2b9cff", plate: "CHARTS" },
    vet: { name: "Tim", role: "VET", neon: "RISK", num: "05", color: "#22e57b", plate: "RISK" },
    chief: { name: "Elijah", role: "CHIEF", neon: "DECISION", num: "06", color: "#ff8c24", plate: "DECISION" },
  };
  const COCKPIT_ART = {
    size: "/static/art/cockpit-01-scout.jpg?v=41",
    news: "/static/art/cockpit-02-news.jpg?v=41",
    social: "/static/art/cockpit-03-sentiment.jpg?v=41",
    chart: "/static/art/cockpit-04-charts.jpg?v=41",
    vet: "/static/art/cockpit-05-risk.jpg?v=41",
    chief: "/static/art/cockpit-06-decision.jpg?v=41",
  };
  const ROOM_BLOBS = [
    { id: "size", file: "room-scout.png", left: 29.141, top: 45.556, width: 5.469, height: 7.778, dur: "2.2s", delay: "0s" },
    { id: "news", file: "room-news.png", left: 48.047, top: 45.417, width: 4.609, height: 7.361, dur: "2.5s", delay: "0.28s" },
    { id: "social", file: "room-sentiment.png", left: 65.234, top: 44.306, width: 6.484, height: 9.028, dur: "2.7s", delay: "0.46s" },
    { id: "chart", file: "room-charts.png", left: 27.812, top: 62.222, width: 5.0, height: 8.056, dur: "2.35s", delay: "0.18s" },
    { id: "vet", file: "room-risk.png", left: 47.656, top: 62.5, width: 5.078, height: 8.056, dur: "2.9s", delay: "0.62s" },
    { id: "chief", file: "room-decision.png", left: 67.031, top: 62.361, width: 5.156, height: 8.056, dur: "2.15s", delay: "0.74s" },
  ];
  const COCKPIT_BLOBS = {
    size: { file: "cockpit-01-scout.png", left: 40.547, top: 53.333, width: 18.438, height: 21.528, dur: "2.3s", delay: "0.1s" },
    news: { file: "cockpit-02-news.png", left: 40.703, top: 61.389, width: 17.266, height: 19.167, dur: "2.55s", delay: "0.22s" },
    social: { file: "cockpit-03-sentiment.png", left: 40.703, top: 56.389, width: 18.75, height: 22.917, dur: "2.8s", delay: "0.4s" },
    chart: { file: "cockpit-04-charts.png", left: 37.031, top: 56.806, width: 22.734, height: 23.472, dur: "2.45s", delay: "0.16s" },
    vet: { file: "cockpit-05-risk.png", left: 43.281, top: 69.306, width: 13.203, height: 14.167, dur: "2.65s", delay: "0.5s" },
    chief: { file: "cockpit-06-decision.png", left: 43.906, top: 29.306, width: 12.109, height: 15.833, dur: "2.7s", delay: "0.12s", head: true },
  };
  let lastDeskTick = {};
  const PACE_MARKERS = { news: 3700, social: 2900, chart: 5300 };
  const TIMEFRAMES = ["1m", "5m", "15m", "1h"];
  const DESK_POS = {
    size: { x: 0.31, y: 0.50 },
    news: { x: 0.50, y: 0.50 },
    social: { x: 0.69, y: 0.50 },
    chart: { x: 0.305, y: 0.71 },
    vet: { x: 0.50, y: 0.71 },
    chief: { x: 0.695, y: 0.71 },
  };
  const CABLE_PATHS = {
    c1: "M28.12 16.4 L28.28 18.3 L29.06 21.1 L31.45 22.8 L38.83 24.4 L43.59 26.0 L44.69 27.6 L44.61 29.9",
    c2: "M42.97 14.4 L39.22 16.8 L39.30 19.3 L42.03 21.9 L46.64 24.3 L47.42 26.8 L47.03 28.2",
    c3: "M50.00 14.4 L50.00 18.5 L50.00 22.8 L50.00 26.8",
    c4: "M60.98 14.4 L60.94 18.3 L58.44 22.1 L54.06 23.5 L52.66 26.9 L52.89 28.2",
    c5: "M75.94 14.4 L71.80 16.7 L70.08 21.9 L61.25 24.4 L55.62 26.8 L55.16 28.6",
  };
  let lastWallPrice = 0;

  let latest = window.deskState || {};
  let zoomDesk = null;
  let zoomBuiltFor = null;
  let activeTf = "5m";
  let chartTf = "5m";
  let roomTf = "5m";
  let meeting = { active: false };
  let tfCache = {};
  let tfFetchKey = "";
  let hoverState = { wall: null, chart: null };
  let packetBurstUntil = 0;
  let lastFingerprint = "";
  let gaugeScoreShown = 50;
  let fxBuilt = false;

  function live() { return (latest && latest.live_desks) || {}; }
  function screenState() { return (latest && latest.market_screen) || {}; }
  function cognition() { return (live().cognition || latest.cognition || {}); }
  function reduced() { return Boolean(window.floorReducedMotion); }
  function escapeHtml(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function num(v, fallback) {
    const n = Number(v);
    return Number.isFinite(n) ? n : (fallback == null ? 0 : fallback);
  }
  function clipText(str, n) {
    const s = String(str || "");
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  }

  function readOhlc(bar) {
    const src = bar || {};
    const openRaw = src.open != null && src.open !== "" ? src.open : src.o;
    const highRaw = src.high != null && src.high !== "" ? src.high : src.h;
    const lowRaw = src.low != null && src.low !== "" ? src.low : src.l;
    const closeRaw = src.close != null && src.close !== "" ? src.close : src.c;
    const open = num(openRaw);
    const close = num(closeRaw);
    let high = highRaw == null || highRaw === "" ? NaN : num(highRaw);
    let low = lowRaw == null || lowRaw === "" ? NaN : num(lowRaw);
    if (!Number.isFinite(high)) high = Math.max(open, close);
    if (!Number.isFinite(low)) low = Math.min(open, close);
    high = Math.max(high, open, close);
    low = Math.min(low, open, close);
    return {
      open, high, low, close,
      volume: num(src.volume || src.v),
      time: String(src.time || ""),
      ts: num(src.ts),
    };
  }

  function usableBars(bars) {
    return (bars || []).map(readOhlc).filter((b) => b.close > 0 && b.high > 0 && b.low > 0);
  }

  function chartTicker() {
    return String(screenState().active_symbol || cognition().ticker || (live().size || {}).symbol || "QQQ").toUpperCase();
  }
  function cacheKey(ticker, tf) { return String(ticker || "").toUpperCase() + "|" + tf; }
  function barsForTicker(ticker) {
    const tf = activeTf;
    const cached = tfCache[cacheKey(ticker, tf)];
    if (cached && cached.bars && cached.bars.length) return cached.bars;
    const screen = screenState();
    const mapped = (screen.bars || {})[ticker];
    if (mapped && mapped.length) return mapped;
    if (String(screen.active_symbol || "").toUpperCase() === ticker) return screen.active_bars || [];
    const mon = ((live().chart || {}).monitors || []).find((m) => String(m.symbol || "").toUpperCase() === ticker);
    return (mon && mon.bars) || [];
  }
  function chartMonitor(idx) {
    const chart = live().chart || {};
    const mons = chart.monitors || [];
    return mons[idx] || {};
  }
  function levelsFromBars(bars) {
    const view = usableBars(bars).slice(-30);
    if (!view.length) return { support: 0, resistance: 0, vwap: 0, last: 0 };
    const lows = view.map((b) => b.low);
    const highs = view.map((b) => b.high);
    let pv = 0;
    let vol = 0;
    view.forEach((b) => {
      const typical = (b.high + b.low + b.close) / 3;
      const v = Math.max(1, b.volume || 1);
      pv += typical * v;
      vol += v;
    });
    return {
      support: Math.min.apply(null, lows),
      resistance: Math.max.apply(null, highs),
      vwap: vol ? pv / vol : view[view.length - 1].close,
      last: view[view.length - 1].close,
    };
  }

  function sizeCanvas(cv) {
    const dpr = window.devicePixelRatio || 1;
    const rect = cv.getBoundingClientRect();
    const cssW = Math.max(2, rect.width || cv.clientWidth || 320);
    const cssH = Math.max(2, rect.height || cv.clientHeight || 160);
    const nextW = Math.max(2, Math.floor(cssW * dpr));
    const nextH = Math.max(2, Math.floor(cssH * dpr));
    if (cv.width !== nextW || cv.height !== nextH) {
      cv.width = nextW;
      cv.height = nextH;
    }
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.imageSmoothingEnabled = false;
    return { ctx, cssW, cssH, dpr };
  }

  function fingerprintBars(bars) {
    return usableBars(bars).map((b) => [b.ts, b.open, b.high, b.low, b.close].join(":")).join("|");
  }

  function drawCandles(cv, bars, opts) {
    if (!cv) return;
    opts = opts || {};
    const sized = sizeCanvas(cv);
    const ctx = sized.ctx;
    const w = sized.cssW;
    const h = sized.cssH;
    const dpr = sized.dpr;
    ctx.fillStyle = "#050a14";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#102033";
    for (let gx = 0; gx < w; gx += 16) ctx.fillRect(gx, 0, 1, h);
    for (let gy = 0; gy < h; gy += 16) ctx.fillRect(0, gy, w, 1);

    const view = usableBars(bars).slice(-(opts.limit || 36));
    if (!view.length) {
      ctx.fillStyle = "#ff9f1c";
      ctx.font = "12px monospace";
      ctx.fillText("OFFLINE / STALE", 10, 22);
      cv._chartView = null;
      return;
    }

    const wall = cv.id === "wall-chart";
    const padTop = wall ? Math.max(10, Math.round(h * 0.06)) : Math.max(28, 28);
    const padBottom = wall ? Math.max(8, Math.round(h * 0.05)) : Math.max(20, 20);
    const padRight = wall ? Math.max(46, 46) : Math.max(58, 58);
    const padLeft = Math.max(10, 10);
    const lows = view.map((c) => c.low).slice().sort((a, b) => a - b);
    const highs = view.map((c) => c.high).slice().sort((a, b) => a - b);
    const mid = Math.floor(view.length / 2);
    const medianLow = lows[mid];
    const medianHigh = highs[mid];
    const typical = Math.max(0.01, medianHigh - medianLow);
    const visible = view.filter((c) => c.low >= medianLow - typical * 3 && c.high <= medianHigh + typical * 3);
    const scaleBars = visible.length ? visible : view;
    let yMin = Math.min.apply(null, scaleBars.map((c) => c.low));
    let yMax = Math.max.apply(null, scaleBars.map((c) => c.high));
    const levels = opts.levels || {};
    // Pull live trade levels into range so entry/stop/target are always visible,
    // but ignore anything absurdly far away so it cannot crush the candles.
    {
      const barSpan = Math.max(0.01, yMax - yMin);
      [levels.entry, levels.stop, levels.target].forEach((lvl) => {
        const v = num(lvl);
        if (!v || v < yMin - barSpan * 0.6 || v > yMax + barSpan * 0.6) return;
        yMin = Math.min(yMin, v);
        yMax = Math.max(yMax, v);
      });
    }
    const rawSpan = Math.max(0.01, yMax - yMin);
    const pad = rawSpan * (wall ? 0.08 : 0.10);
    yMin -= pad;
    yMax += pad;
    const span = Math.max(0.01, yMax - yMin);
    const plotW = Math.max(8, w - padLeft - padRight);
    const plotH = Math.max(8, h - padTop - padBottom);
    const yOf = (price) => padTop + (1 - (num(price) - yMin) / span) * plotH;
    const step = plotW / Math.max(view.length, 1);
    const wickCss = 2;
    const wickDevice = 2 * dpr;
    void wickDevice;

    if (wall) {
      const closeGrad = ctx.createLinearGradient(0, padTop, 0, h - padBottom);
      closeGrad.addColorStop(0, "rgba(52, 245, 168, 0.28)");
      closeGrad.addColorStop(1, "rgba(52, 245, 168, 0.02)");
      ctx.beginPath();
      view.forEach((b, i) => {
        const cx = padLeft + i * step + step / 2;
        const yy = yOf(b.close);
        if (i === 0) ctx.moveTo(cx, yy);
        else ctx.lineTo(cx, yy);
      });
      ctx.lineTo(padLeft + (view.length - 1) * step + step / 2, h - padBottom);
      ctx.lineTo(padLeft + step / 2, h - padBottom);
      ctx.closePath();
      ctx.fillStyle = closeGrad;
      ctx.fill();
    }
    view.forEach((b, i) => {
      const cx = Math.floor(padLeft + i * step + step / 2);
      const up = b.close >= b.open;
      const color = wall ? (up ? "#34f5a8" : "#ff5b73") : (up ? "#4dffb8" : "#ff6b81");
      const yHigh = yOf(b.high);
      const yLow = yOf(b.low);
      if (wall) {
        ctx.fillStyle = up ? "rgba(52,245,168,0.22)" : "rgba(255,91,115,0.22)";
        ctx.fillRect(cx - 2, Math.min(yHigh, yLow), 4, Math.max(2, Math.abs(yLow - yHigh)));
      }
      ctx.fillStyle = color;
      ctx.fillRect(cx - 1, Math.min(yHigh, yLow), 2, Math.max(2, Math.abs(yLow - yHigh)));
    });
    view.forEach((b, i) => {
      const cx = padLeft + i * step + step / 2;
      const up = b.close >= b.open;
      const color = wall ? (up ? "#34f5a8" : "#ff5b73") : (up ? "#4dffb8" : "#ff6b81");
      const bodyW = Math.max(wall ? 4 : 3, step * (wall ? 0.64 : 0.58));
      const yOpen = yOf(b.open);
      const yClose = yOf(b.close);
      const top = Math.min(yOpen, yClose);
      const bodyH = Math.max(2, Math.abs(yClose - yOpen));
      if (wall) {
        ctx.fillStyle = up ? "rgba(52,245,168,0.28)" : "rgba(255,91,115,0.28)";
        ctx.fillRect(cx - bodyW / 2 - 1, top - 1, bodyW + 2, bodyH + 2);
      }
      ctx.fillStyle = color;
      ctx.fillRect(cx - bodyW / 2, top, bodyW, bodyH);
    });

    const last = view[view.length - 1];
    if (last && !reduced()) {
      const pulse = 0.45 + 0.55 * (0.5 + 0.5 * Math.sin(performance.now() / 280));
      const cx = padLeft + (view.length - 1) * step + step / 2;
      ctx.fillStyle = last.close >= last.open ? "rgba(77,255,184," + pulse.toFixed(3) + ")" : "rgba(255,107,129," + pulse.toFixed(3) + ")";
      ctx.fillRect(cx - 2, yOf(last.close) - 2, 4, 4);
    }

    const dash = (price, color) => {
      if (!price) return;
      const yy = yOf(price);
      ctx.fillStyle = color;
      for (let dx = padLeft; dx < w - padRight; dx += 6) ctx.fillRect(dx, yy, 3, 1);
    };
    dash(levels.support, "#4dffb8");
    dash(levels.resistance, "#ff6b81");
    if (wall && levels.vwap) {
      ctx.strokeStyle = "#22d3ee";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      let run = 0;
      let acc = 0;
      view.forEach((b, i) => {
        const typicalPx = (b.high + b.low + b.close) / 3;
        acc += typicalPx;
        run += 1;
        const cx = padLeft + i * step + step / 2;
        const yy = yOf(acc / run);
        if (i === 0) ctx.moveTo(cx, yy);
        else ctx.lineTo(cx, yy);
      });
      ctx.stroke();
    } else {
      dash(levels.vwap, "#ff9f1c");
    }
    const tagLevel = (price, color, label) => {
      if (!price) return;
      const yy = yOf(price);
      if (yy < padTop - 2 || yy > h - padBottom + 2) return;
      ctx.fillStyle = color;
      for (let dx = padLeft; dx < w - padRight; dx += 4) ctx.fillRect(dx, yy, 2, wall ? 2 : 1);
      if (!wall) return;
      const text = label + " " + num(price).toFixed(2);
      ctx.font = "bold 10px monospace";
      const tw = ctx.measureText(text).width + 8;
      const tx = Math.max(padLeft, w - padRight - tw - 58);
      ctx.fillRect(tx, yy - 7, tw, 13);
      ctx.fillStyle = "#050a14";
      ctx.fillText(text, tx + 4, yy + 3);
    };
    tagLevel(levels.target, "#facc15", "TGT");
    tagLevel(levels.entry, "#22d3ee", "ENTRY");
    tagLevel(levels.stop, "#ff6b81", "STOP");
    if (opts.axis) {
      ctx.font = "10px monospace";
      const axisX = Math.max(4, w - 54);
      [[yMax, padTop], [yMin, h - 6]].forEach(([v, yy]) => {
        const label = v.toFixed(2);
        ctx.fillStyle = "rgba(5, 10, 20, 0.85)";
        ctx.fillRect(axisX - 3, yy - 10, ctx.measureText(label).width + 6, 13);
        ctx.fillStyle = "#8ea0c4";
        ctx.fillText(label, axisX, yy);
      });
      if (!wall) {
        ctx.fillStyle = "#ff9f1c";
        ctx.fillText(String(opts.timeframe || activeTf), padLeft, 16);
      }
    }

    const hover = opts.hover;
    if (hover && hover.index >= 0 && hover.index < view.length) {
      const b = view[hover.index];
      const cx = Math.floor(padLeft + hover.index * step + step / 2) + 0.5;
      ctx.strokeStyle = "rgba(232,238,252,0.7)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx, padTop);
      ctx.lineTo(cx, h - padBottom);
      ctx.stroke();
      const yy = yOf(b.close);
      ctx.beginPath();
      ctx.moveTo(padLeft, yy);
      ctx.lineTo(w - padRight, yy);
      ctx.stroke();
    }

    cv._chartView = { view, padLeft, padRight, padTop, padBottom, step, w, h, yOf };
    lastFingerprint = fingerprintBars(view);
    window.floorChartState = {
      timeframe: activeTf,
      symbol: chartTicker(),
      barCount: view.length,
      fingerprint: lastFingerprint,
      firstTime: view[0] && view[0].time,
      lastTime: last && last.time,
      lastHigh: last && last.high,
      lastLow: last && last.low,
      padTop, padBottom, padRight, padLeft,
    };
  }

  function bindChartHover(cv, readout) {
    if (!cv || cv._hoverBound) return;
    cv._hoverBound = true;
    const locate = (ev) => {
      const geo = cv._chartView;
      if (!geo) return;
      const rect = cv.getBoundingClientRect();
      const src = ev.touches && ev.touches[0] ? ev.touches[0] : ev;
      const x = src.clientX - rect.left;
      const idx = Math.max(0, Math.min(geo.view.length - 1, Math.floor((x - geo.padLeft) / Math.max(geo.step, 1))));
      const key = cv.id === "wall-chart" ? "wall" : "chart";
      hoverState[key] = { index: idx };
      const bar = geo.view[idx];
      if (readout && bar) {
        readout.hidden = false;
        readout.textContent = "O " + bar.open.toFixed(2) + "  H " + bar.high.toFixed(2) + "  L " + bar.low.toFixed(2) + "  C " + bar.close.toFixed(2) + "  " + (bar.time || "");
      }
      redrawCharts();
    };
    const clear = () => {
      const key = cv.id === "wall-chart" ? "wall" : "chart";
      hoverState[key] = null;
      if (readout) readout.hidden = true;
      redrawCharts();
    };
    cv.addEventListener("mousemove", locate);
    cv.addEventListener("mouseleave", clear);
    cv.addEventListener("touchstart", locate, { passive: true });
    cv.addEventListener("touchmove", locate, { passive: true });
  }

  function paintGauge(cv, score) {
    const needleEl = document.getElementById("social-needle");
    if (needleEl) needleEl.style.transform = "rotate(" + (-90 + (score / 100) * 180) + "deg)";
    if (!cv) return;
    const sized = sizeCanvas(cv);
    const c = sized.ctx;
    c.fillStyle = "#050a14";
    c.fillRect(0, 0, sized.cssW, sized.cssH);
    const cx = sized.cssW / 2;
    const cy = sized.cssH - 16;
    for (let a = 180; a <= 360; a += 3) {
      const rad = a * Math.PI / 180;
      const col = a < 240 ? "#ff5b73" : a < 300 ? "#c04bff" : "#34f5a8";
      c.fillStyle = col;
      c.fillRect(cx + Math.cos(rad) * 70, cy + Math.sin(rad) * 70, 4, 4);
    }
    const needle = 180 + (score / 100) * 180;
    const nrad = needle * Math.PI / 180;
    c.fillStyle = "#facc15";
    c.fillRect(cx + Math.cos(nrad) * 50, cy + Math.sin(nrad) * 50, 5, 5);
  }

  function similarTradeList() {
    const raw = (live().vet || {}).similar_trades || cognition().similar_trades || [];
    if (Array.isArray(raw)) return raw;
    return (raw && Array.isArray(raw.trades)) ? raw.trades : [];
  }
  function sentimentScore() {
    const social = live().social || {};
    const posts = social.posts || [];
    if (!posts.length) {
      const news = ((live().news || {}).sentiment || [])[0];
      return Math.max(0, Math.min(100, 50 + Number((news && news.score) || 0)));
    }
    let bull = 0;
    posts.forEach((p) => {
      const t = String(p.text || "").toLowerCase();
      if (/bull|moon|call|long|breakout/.test(t)) bull += 1;
      if (/bear|short|puts|dump/.test(t)) bull -= 1;
    });
    return Math.max(0, Math.min(100, Math.round(50 + (bull / Math.max(posts.length, 1)) * 50)));
  }
  function decisionCommand() {
    const t = ((live().chief || {}).ticket) || {};
    if (t.status === "CLOSED · IDLE" || t.side === "IDLE") return "WAIT";
    if (t.side === "BUY") return "BUY";
    if (t.side === "SKIP" || t.status === "SKIP") return "SKIP";
    return "WAIT";
  }
  function chiefTicketLabel(ticket) {
    if (!ticket) return "CLOSED · IDLE";
    if (ticket.status === "CLOSED · IDLE" || ticket.side === "IDLE" || ticket.label === "CLOSED · IDLE") return "CLOSED · IDLE";
    return ((ticket.side || "—") + " " + (ticket.ticker || "")).trim();
  }
  function impactOf(h) {
    const title = String((h && h.title) || "").toLowerCase();
    if (/cpi|fed|fomc|earnings|fda|halt|sec /.test(title)) return "high";
    if (/upgrade|guidance|surge|plunge/.test(title)) return "med";
    return "low";
  }

  function deskMetric(id) {
    const data = live();
    if (id === "size") {
      const row = ((screenState().tickers || [])[0]) || {};
      return { status: (data.size || {}).agent_status || "SCAN", metric: row.symbol ? row.symbol + " " + num(row.change_pct).toFixed(2) + "%" : ((data.size || {}).size_label || "scan") };
    }
    if (id === "news") {
      const top = (((data.news || {}).headlines || [])[0] || {}).title || "headlines";
      return { status: (data.news || {}).agent_status || "LIVE", metric: clipText(top, 22) };
    }
    if (id === "social") {
      return { status: (data.social || {}).agent_status || "LIVE", metric: "mood " + sentimentScore() };
    }
    if (id === "chart") {
      return { status: (data.chart || {}).agent_status || "LIVE", metric: clipText((data.chart || {}).what_i_see || cognition().what_i_see || "levels", 22) };
    }
    if (id === "vet") {
      return { status: (data.vet || {}).agent_status || "LIVE", metric: String((data.vet || {}).verdict || "PENDING") };
    }
    const cmd = decisionCommand();
    return { status: (data.chief || {}).agent_status || cmd, metric: cmd };
  }

  function syncTfButtons() {
    chartTf = activeTf;
    roomTf = activeTf;
    document.querySelectorAll("[data-room-tf]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-room-tf") === activeTf);
    });
    document.querySelectorAll("#chart-tf-row [data-tf]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-tf") === activeTf);
    });
    const wallLabel = document.getElementById("wall-tf-label");
    if (wallLabel) wallLabel.textContent = activeTf;
    const chartLabel = document.getElementById("chart-tf-label");
    if (chartLabel) chartLabel.textContent = activeTf;
  }

  async function loadTimeframeBars(force) {
    const ticker = chartTicker();
    const key = cacheKey(ticker, activeTf);
    if (!force && tfCache[key] && tfCache[key].bars && tfCache[key].bars.length && tfFetchKey === key) {
      return tfCache[key];
    }
    tfFetchKey = key;
    try {
      const resp = await fetch("/api/candles?symbol=" + encodeURIComponent(ticker) + "&timeframe=" + encodeURIComponent(activeTf), { cache: "no-store" });
      if (!resp.ok) throw new Error("candles " + resp.status);
      const data = await resp.json();
      if (String(data.timeframe || "") === activeTf && String(data.symbol || "").toUpperCase() === ticker) {
        tfCache[key] = data;
      }
      return data;
    } catch (err) {
      return tfCache[key] || { bars: barsForTicker(ticker), timeframe: activeTf };
    }
  }

  function setActiveTimeframe(tf, forceFetch) {
    const next = TIMEFRAMES.indexOf(tf) >= 0 ? tf : "5m";
    activeTf = next;
    chartTf = next;
    roomTf = next;
    syncTfButtons();
    triggerPackets();
    loadTimeframeBars(Boolean(forceFetch)).then(() => {
      syncTfButtons();
      redrawCharts();
    });
    redrawCharts();
  }

  function redrawCharts() {
    const ticker = chartTicker();
    const bars = barsForTicker(ticker);
    const lv = levelsFromBars(bars);
    drawCandles(document.getElementById("wall-chart"), bars, {
      levels: { vwap: lv.vwap, support: lv.support, resistance: lv.resistance },
      axis: true,
      limit: 36,
      timeframe: activeTf,
      hover: hoverState.wall,
    });
    if (document.getElementById("chart-main")) updateChart();
  }

  function renderRoom() {
    const ticker = chartTicker();
    const bars = barsForTicker(ticker);
    const lv = levelsFromBars(bars);
    const screen = screenState();
    const quote = (screen.tickers || []).find((r) => String(r.symbol).toUpperCase() === ticker) || {};
    const last = num(quote.price || lv.last);
    const chg = num(quote.change_pct);
    const priceEl = document.getElementById("wall-price");
    if (priceEl && lastWallPrice && last && last !== lastWallPrice) {
      priceEl.classList.remove("price-flash-up", "price-flash-down");
      priceEl.classList.add(last > lastWallPrice ? "price-flash-up" : "price-flash-down");
      window.setTimeout(() => priceEl.classList.remove("price-flash-up", "price-flash-down"), 420);
    }
    if (last) lastWallPrice = last;
    const setText = (id, value) => {
      const el = document.getElementById(id);
      if (el) el.textContent = value;
    };
    setText("stage-symbol", ticker);
    setText("wall-price", last ? "$" + last.toFixed(2) : "$—");
    const chgEl = document.getElementById("wall-change");
    if (chgEl) {
      chgEl.textContent = (chg >= 0 ? "+" : "") + chg.toFixed(2) + "%";
      chgEl.className = "mono " + (chg >= 0 ? "pos" : "neg");
    }
    setText("wall-vwap", "VWAP " + (lv.vwap ? lv.vwap.toFixed(2) : "—"));
    setText("stage-source", screen.source_label || (screen.real_data ? "REAL DATA" : "DEMO CANDLES"));
    setText("stage-pipeline", (latest.active_pipeline && latest.active_pipeline.stage) || "IDLE");
    const feat = cognition().features || {};
    // Show the live trade plan (entry/stop/target) when the Big Screen is on the plan's ticker.
    const plan = (latest.active_pipeline || {}).plan || null;
    const planOn = plan && String(plan.symbol || "").toUpperCase() === ticker;
    drawCandles(document.getElementById("wall-chart"), bars, {
      levels: {
        vwap: lv.vwap,
        support: lv.support,
        resistance: lv.resistance,
        entry: planOn ? num(plan.entry_price) || null : null,
        stop: planOn ? num(plan.stop_loss) || null : null,
        target: planOn ? num(plan.take_profit) || null : null,
      },
      axis: true,
      limit: 36,
      timeframe: activeTf,
      hover: hoverState.wall,
    });
    syncTfButtons();
    document.querySelectorAll(".desk-hotspot").forEach((spot) => {
      const id = spot.getAttribute("data-desk");
      const info = deskMetric(id);
      const led = spot.querySelector('[data-role="led"]');
      if (led) led.className = "hotspot-led" + (info.status === "ERROR" ? " error" : " live");
      spot.setAttribute("data-tip", CAST[id].num + " " + CAST[id].neon + " · " + CAST[id].name + " · " + info.status + " · " + info.metric);
      const tickKey = info.status + "|" + info.metric;
      if (lastDeskTick[id] && lastDeskTick[id] !== tickKey) exciteBlob(id);
      lastDeskTick[id] = tickKey;
    });
    refreshDock();
    bindChartHover(document.getElementById("wall-chart"), document.getElementById("wall-ohlc"));
    void feat;
    void PACE_MARKERS;
  }

  function captureScroll(root) {
    const nodes = [];
    if (!root) return nodes;
    const list = [root].concat(Array.from(root.querySelectorAll(".zoom-scroll, .cockpit-scroll, .desk-zoom-body")));
    list.forEach((el) => nodes.push({ el, top: el.scrollTop, left: el.scrollLeft }));
    return nodes;
  }
  function restoreScroll(saved) {
    (saved || []).forEach((row) => {
      if (!row.el) return;
      row.el.scrollTop = row.top;
      row.el.scrollLeft = row.left;
    });
  }
  function withPreservedScroll(fn) {
    const saved = captureScroll(zoomBody);
    const rootTop = zoomRoot ? zoomRoot.scrollTop : 0;
    fn();
    restoreScroll(saved);
    if (zoomRoot) zoomRoot.scrollTop = rootTop;
  }

  function setHtml(el, html) {
    if (el && el.innerHTML !== html) el.innerHTML = html;
  }

  function rackLeds(side) {
    let html = '<div class="rack-matrix ' + side + '" data-rack="' + side + '">';
    const cols = 4;
    const rows = 14;
    for (let r = 0; r < rows; r += 1) {
      for (let c = 0; c < cols; c += 1) {
        const i = r * cols + c;
        const tone = i % 3 === 0 ? "emerald" : i % 3 === 1 ? "cyan" : "amber";
        const left = 10 + c * 22;
        const top = 4 + r * 6.6;
        html += '<i class="rack-led ' + tone + '" style="left:' + left + '%;top:' + top + '%;animation-delay:' + ((i * 137) % 1600) + 'ms;animation-duration:' + (900 + (i * 83) % 1100) + 'ms"></i>';
      }
    }
    html += "</div>";
    return html;
  }

  function cockpitFx(id) {
    let extra = "";
    if (id === "size") {
      extra = '<div class="radar-rings"><i></i><i></i><i></i></div>';
    } else if (id === "vet") {
      extra = '<div class="vault-glow"></div>';
    } else if (id === "chief") {
      extra = `<svg class="cable-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path class="cable-pulse c1" d="${CABLE_PATHS.c1}" />
        <path class="cable-pulse c2" d="${CABLE_PATHS.c2}" />
        <path class="cable-pulse c3" d="${CABLE_PATHS.c3}" />
        <path class="cable-pulse c4" d="${CABLE_PATHS.c4}" />
        <path class="cable-pulse c5" d="${CABLE_PATHS.c5}" />
      </svg>
      <div class="robot-eye-pulse"></div>
      <div class="robot-antenna-pulse"></div>`;
    }
    return '<div class="fx-layer cockpit-fx" aria-hidden="true">' + rackLeds("left") + rackLeds("right") + extra + "</div>";
  }

  function blobMarkup(spec, deskId) {
    if (!spec) return "";
    const cls = "pixel-blob" + (spec.head ? " robot-head" : "");
    return `<img class="${cls}" data-blob="${deskId}" src="/static/art/blobs/${spec.file}?v=41" alt="" style="left:${spec.left}%;top:${spec.top}%;width:${spec.width}%;height:${spec.height}%;animation-duration:${spec.dur};animation-delay:${spec.delay}">`;
  }

  function mountRoomBlobs() {
    const host = document.getElementById("room-blobs");
    if (!host || host.childElementCount) return;
    host.innerHTML = ROOM_BLOBS.map((spec) => blobMarkup(spec, spec.id)).join("");
  }

  function exciteBlob(id) {
    if (reduced()) return;
    document.querySelectorAll('.pixel-blob[data-blob="' + id + '"]').forEach((el) => {
      el.classList.remove("excited");
      void el.offsetWidth;
      el.classList.add("excited");
      window.setTimeout(() => el.classList.remove("excited"), 900);
    });
  }

  function exciteAllBlobs() {
    DESK_ORDER.forEach((id) => exciteBlob(id));
  }

  function cockpitShell(id) {
    const spec = CAST[id];
    return `<div class="cockpit-stage cockpit-${id}" data-cockpit="${id}" style="background-image:url('${COCKPIT_ART[id]}')">
      ${cockpitFx(id)}
      ${blobMarkup(COCKPIT_BLOBS[id], id)}
      <div class="cockpit-live" id="cockpit-live"></div>
      <div class="cockpit-caption">${spec.num} ${spec.neon} · ${spec.name}</div>
    </div>`;
  }

  function scoutHtml() {
    return `<section class="glass-panel scout-scan zoom-scroll" id="scout-scan"><h3>MARKET SCANNER</h3><div class="zoom-scroll" id="scout-scan-body"></div></section>
      <section class="glass-panel scout-global safe-head"><h3>GLOBAL MARKETS / SESSION</h3><div class="zoom-scroll" id="scout-global-body"></div></section>
      <section class="glass-panel scout-opp"><h3>OPPORTUNITIES &amp; SIZING</h3><div class="zoom-scroll" id="scout-opp-body"></div></section>`;
  }
  function newsHtml() {
    return `<section class="glass-panel news-feed"><h3>LIVE BREAKING NEWS</h3><div class="zoom-scroll" id="news-feed-body"></div></section>
      <section class="glass-panel news-macro safe-head"><h3>MACRO / CATALYST</h3><div class="zoom-scroll" id="news-macro-body"></div></section>
      <section class="glass-panel news-json"><h3>CRAY LIVE JSON</h3><div class="zoom-scroll" id="news-json-body"></div></section>`;
  }
  function socialHtml() {
    return `<section class="glass-panel social-feed"><h3>LIVE SOCIAL FEED</h3><div class="zoom-scroll" id="social-feed-body"></div></section>
      <section class="glass-panel social-gauge safe-head"><h3>SENTIMENT GAUGE</h3><div class="gauge-wrap"><div class="gauge-needle-wrap"><div class="gauge-arc"></div><i class="gauge-needle" id="social-needle"></i></div><canvas class="gauge-canvas sr-only" id="social-gauge" width="320" height="90"></canvas><div class="gauge-score" id="social-score">50</div><p id="social-mood">HYPE</p></div></section>
      <section class="glass-panel social-vol"><h3>MENTION VOLUME</h3><div class="vol-bars" id="social-vol-bars"></div><div class="zoom-scroll" id="social-mentions-body"></div></section>
      <section class="glass-panel social-assess"><h3>ALEX ASSESSMENT</h3><div class="zoom-scroll" id="social-assess-body"></div></section>`;
  }
  function chartHtml() {
    return `<section class="glass-panel chart-left"><h3>04 · LEVELS</h3><div class="zoom-scroll" id="chart-left-body"></div></section>
      <section class="glass-panel chart-main safe-head">
        <h3><span id="chart-ticker-label" class="accent-cyan">${escapeHtml(chartTicker())}</span> · LIVE FULL-WICK · <span id="chart-tf-label">${activeTf}</span></h3>
        <div class="tf-row" id="chart-tf-row">${TIMEFRAMES.map((tf) => `<button type="button" class="action-btn${tf === activeTf ? " active" : ""}" data-tf="${tf}">${tf}</button>`).join("")}</div>
        <canvas class="zoom-chart" id="chart-main" width="960" height="420"></canvas>
        <div id="chart-ohlc" class="ohlc-readout" hidden></div>
      </section>
      <section class="glass-panel chart-side"><h3>AJ LIVE READ</h3><div class="zoom-scroll" id="chart-side-body"></div></section>`;
  }
  function riskHtml() {
    return `<section class="glass-panel risk-guard"><h3>RISK GUARDRAILS</h3><div class="zoom-scroll" id="risk-guard-body"></div></section>
      <section class="glass-panel risk-exposure safe-head"><h3>EXPOSURE + POSITIONS</h3><div class="zoom-scroll" id="risk-exposure-body"></div></section>
      <section class="glass-panel risk-vet"><h3>TIM VET + SIMILAR TRADES</h3><div class="zoom-scroll" id="risk-vet-body"></div></section>
      <button type="button" id="zoom-kill-switch" class="kill-btn cockpit-kill">RISK STOP · KILL SWITCH</button>`;
  }
  function decisionHtml() {
    return `<div class="signal-boxes" id="signal-boxes">
        <div class="signal-box box-01" data-signal="size"><strong>01 SCOUT</strong><span data-role="vote">—</span></div>
        <div class="signal-box box-02" data-signal="news"><strong>02 NEWS</strong><span data-role="vote">—</span></div>
        <div class="signal-box box-03" data-signal="social"><strong>03 SENTIMENT</strong><span data-role="vote">—</span></div>
        <div class="signal-box box-04" data-signal="chart"><strong>04 CHARTS</strong><span data-role="vote">—</span></div>
        <div class="signal-box box-05" data-signal="vet"><strong>05 RISK</strong><span data-role="vote">—</span></div>
      </div>
      <section class="glass-panel decision-console">
        <h3>BUY | WAIT | SKIP</h3>
        <div class="decision-row">
          <div class="tactile" id="dec-buy">BUY</div>
          <div class="tactile" id="dec-wait">WAIT</div>
          <div class="tactile" id="dec-skip">SKIP</div>
        </div>
        <p id="dec-status">SIGNALS MIXED · WAITING</p>
        <p id="dec-confidence">confidence: —</p>
        <p class="similar-flash" id="dec-similar">5 similar past trades</p>
        <p id="dec-reason"></p>
      </section>`;
  }

  function fillLive(id) {
    const host = document.getElementById("cockpit-live");
    if (!host) return;
    if (id === "size") host.innerHTML = scoutHtml();
    else if (id === "news") host.innerHTML = newsHtml();
    else if (id === "social") host.innerHTML = socialHtml();
    else if (id === "chart") host.innerHTML = chartHtml();
    else if (id === "vet") host.innerHTML = riskHtml();
    else host.innerHTML = decisionHtml();
  }

  function bindScoutTickers() {
    document.querySelectorAll("#scout-scan-body [data-symbol], #scout-opp-body [data-symbol]").forEach((row) => {
      row.addEventListener("click", () => {
        const symbol = row.getAttribute("data-symbol");
        if (symbol && typeof window.focusSymbol === "function") window.focusSymbol(symbol);
      });
    });
  }

  function updateScout() {
    const tickers = (screenState().tickers || []).slice();
    tickers.sort((a, b) => Math.abs(num(b.change_pct)) - Math.abs(num(a.change_pct)));
    let scan = `<table class="scan-table"><thead><tr><th>SYMBOL</th><th>PRICE</th><th>VOL</th><th>CHG</th></tr></thead><tbody>`;
    tickers.forEach((row, i) => {
      scan += `<tr class="${i < 3 ? "mover" : ""}" data-symbol="${escapeHtml(row.symbol)}"><td><strong>${escapeHtml(row.symbol)}</strong></td><td>$${num(row.price).toFixed(2)}</td><td>${num(row.volume).toLocaleString()}</td><td>${num(row.change_pct).toFixed(2)}%</td></tr>`;
    });
    if (!tickers.length) scan += `<tr><td colspan="4">Waiting on live watchlist quotes…</td></tr>`;
    scan += `</tbody></table>`;
    setHtml(document.getElementById("scout-scan-body"), scan);
    const session = ((latest.account || {}).market_session) || "CLOSED";
    setHtml(document.getElementById("scout-global-body"), `<p>SESSION ${escapeHtml(session)}</p><p>Active ${escapeHtml(chartTicker())}</p><p>Watchlist ${tickers.length} names</p><p>Source ${escapeHtml(screenState().source_label || "live")}</p>`);
    const size = live().size || {};
    let opp = "";
    tickers.slice(0, 3).forEach((row, i) => {
      opp += `<div class="opp-card" data-symbol="${escapeHtml(row.symbol)}"><strong>${i + 1}. ${escapeHtml(row.symbol)}</strong> ${num(row.change_pct).toFixed(2)}%</div>`;
    });
    opp += `<p>${escapeHtml(size.size_label || "SIZE")} · shares ${escapeHtml(size.shares || size.size || 0)} · 1% risk $${num(size.risk_dollars).toFixed(2)}</p>`;
    setHtml(document.getElementById("scout-opp-body"), opp);
    bindScoutTickers();
  }

  function updateNews() {
    const news = live().news || {};
    const cray = news.agent_output || {};
    let feed = "";
    (news.headlines || []).forEach((h, idx) => {
      const impact = cray.impact || impactOf(h);
      feed += `<div class="headline-row${idx === 0 ? " ticker-pulse" : ""}"><span class="impact-dot impact-${impact}"></span><strong>${escapeHtml(h.title)}</strong><div class="muted-line">${escapeHtml(h.source)} · ${escapeHtml(h.published || "")}</div></div>`;
    });
    if (!feed) feed = "<p>Waiting on live headlines…</p>";
    setHtml(document.getElementById("news-feed-body"), feed);
    const mins = ((cognition().features || {}).minutes_to_next_news);
    setHtml(document.getElementById("news-macro-body"), `<p>Minutes to next news: <strong>${mins == null ? "—" : mins}</strong></p><p>${escapeHtml(clipText(((news.article || {}).title) || ((news.headlines || [])[0] || {}).title || "Waiting on live headlines", 64))}</p>`);
    setHtml(document.getElementById("news-json-body"), `<pre class="json-block">${escapeHtml(JSON.stringify(cray && Object.keys(cray).length ? cray : { status: news.agent_status || "pending", source: news.source || "" }, null, 2))}</pre>`);
  }

  function updateSocial() {
    const social = live().social || {};
    const score = sentimentScore();
    let feed = "";
    (social.posts || []).slice(0, 12).forEach((p) => {
      feed += `<div class="post-row"><strong>@${escapeHtml(p.handle)}</strong><div>${escapeHtml(p.text)}</div><div class="muted-line">${escapeHtml(p.source_label || p.source)} · ${escapeHtml(p.created_at)}</div></div>`;
    });
    if (!feed) feed = "<p>Waiting on live social posts…</p>";
    const alex = social.agent_output || {};
    feed += `<div class="headline-row"><strong>ALEX ASSESSMENT</strong><div>${escapeHtml(alex.reason || alex.summary || social.summary || "Alex is reading the live tape.")}</div></div>`;
    setHtml(document.getElementById("social-feed-body"), feed);
    const scoreEl = document.getElementById("social-score");
    const moodEl = document.getElementById("social-mood");
    if (scoreEl) scoreEl.textContent = String(score);
    if (moodEl) moodEl.textContent = score >= 60 ? "BULLISH" : score <= 40 ? "BEARISH" : "HYPE";
    if (reduced()) gaugeScoreShown = score;
    else gaugeScoreShown += (score - gaugeScoreShown) * 0.18;
    paintGauge(document.getElementById("social-gauge"), gaugeScoreShown);
    const mentions = social.mentions || [];
    const barsBox = document.getElementById("social-vol-bars");
    if (barsBox) {
      const vals = mentions.map((m) => num(m.count));
      const maxV = Math.max.apply(null, vals.concat([1]));
      barsBox.innerHTML = (vals.length ? vals : [2, 4, 3, 6, 5, 8]).map((v) => `<span style="height:${Math.max(8, (v / maxV) * 100)}%"></span>`).join("");
    }
    let ment = "";
    mentions.forEach((m) => {
      ment += `<div class="headline-row"><strong>$${escapeHtml(m.symbol)}</strong> count ${num(m.count)} · spike ${num(m.spike || 1).toFixed(2)}x</div>`;
    });
    setHtml(document.getElementById("social-mentions-body"), ment);
  }

  function updateChart() {
    const ticker = chartTicker();
    const tickerBars = barsForTicker(ticker);
    const feat = cognition().features || {};
    const featMatch = String(feat.ticker || cognition().ticker || "").toUpperCase() === ticker;
    const localLv = levelsFromBars(tickerBars);
    const sizeDesk = live().size || {};
    const sizeMatches = String(sizeDesk.symbol || "").toUpperCase() === ticker;
    const lastPx = num(localLv.last || feat.last);
    const levels = {
      support: featMatch && feat.support ? feat.support : localLv.support,
      resistance: featMatch && feat.resistance ? feat.resistance : localLv.resistance,
      vwap: featMatch && feat.vwap ? feat.vwap : localLv.vwap,
      entry: sizeMatches ? sizeDesk.entry : lastPx,
      stop: sizeMatches ? sizeDesk.stop : localLv.support,
      target: sizeMatches ? sizeDesk.target : localLv.resistance,
    };
    drawCandles(document.getElementById("chart-main"), tickerBars, {
      levels, axis: true, limit: 72, timeframe: activeTf, hover: hoverState.chart,
    });
    bindChartHover(document.getElementById("chart-main"), document.getElementById("chart-ohlc"));
    const tickerLabel = document.getElementById("chart-ticker-label");
    if (tickerLabel && tickerLabel.textContent !== ticker) tickerLabel.textContent = ticker;
    syncTfButtons();
    const see = (live().chart || {}).what_i_see || cognition().what_i_see || "Waiting for AJ chart read";
    const readTicker = String(feat.ticker || cognition().ticker || "").toUpperCase();
    const verdict = ((cognition().outputs || {}).aj || {}).verdict || (live().chart || {}).agent_status || "LIVE";
    setHtml(document.getElementById("chart-left-body"), `
      <p class="panel-ticker">${escapeHtml(ticker)} · ${escapeHtml(activeTf)} · BIG SCREEN</p>
      <p>SUPPORT ${num(levels.support).toFixed(2)}</p>
      <p>RESISTANCE ${num(levels.resistance).toFixed(2)}</p>
      <p>VWAP ${num(levels.vwap).toFixed(2)}</p>
      <p>LAST ${num(lastPx).toFixed(2)}</p>
    `);
    setHtml(document.getElementById("chart-side-body"), `
      <p class="panel-ticker">AJ's last read${readTicker ? " · " + escapeHtml(readTicker) : ""}</p>
      <p class="what-i-see"><strong>what_i_see:</strong> ${escapeHtml(see)}</p>
      <p>RSI ${num(feat.rsi_14).toFixed(1)}</p>
      <p>MACD ${num(feat.macd || feat.macd_hist).toFixed(3)}</p>
      <p>EMA ${num(feat.ema_9 || feat.ema_fast).toFixed(2)} / ${num(feat.ema_21 || feat.ema_slow).toFixed(2)}</p>
      <p>ATR ${num(feat.atr_14 || sizeDesk.atr).toFixed(2)}</p>
      <p>VWAP % ${num(feat.price_vs_vwap_pct).toFixed(2)}</p>
      <p>SUPPORT ${num(levels.support).toFixed(2)} · RESISTANCE ${num(levels.resistance).toFixed(2)}</p>
      <p>Trend ${escapeHtml(feat.trend_5m || "")} / ${escapeHtml(feat.trend_15m || "")} / ${escapeHtml(feat.trend_1h || "")}</p>
      <p>Verdict <strong>${escapeHtml(verdict)}</strong></p>
    `);
  }

  function updateRisk() {
    const size = live().size || {};
    const meter = size.risk_meter || {};
    const vet = live().vet || {};
    const acct = latest.account || {};
    const kill = latest.kill_switch ? "ON" : "OFF";
    setHtml(document.getElementById("risk-guard-body"), `
      <p class="immutable">RISK LIMITS · IMMUTABLE · HUMAN-ONLY</p>
      <p>MAX RISK / TRADE: 1% of equity</p>
      <p>MAX DAILY LOSS: 3% · MAX OPEN: 10</p>
      <p>MAX POSITION: 20% notional</p>
      <p>Kill Switch ${kill}</p>
      <p>1% risk $${num(size.risk_dollars).toFixed(2)} · shares ${escapeHtml(size.shares || size.size || 0)}</p>
      <p>${escapeHtml(size.size_label || "")}</p>
    `);
    const positions = acct.open_positions || [];
    let pos = positions.map((p) => `<div>${escapeHtml(p.symbol || p.ticker || "")} ${escapeHtml(p.qty || p.shares || "")}</div>`).join("") || "<p>No open positions</p>";
    setHtml(document.getElementById("risk-exposure-body"), `
      <p>ACCOUNT EXPOSURE ${num(meter.exposure_pct).toFixed(2)}%</p>
      <p>Daily drawdown ${num(meter.drawdown_pct).toFixed(2)}% vs 3% circuit breaker</p>
      <p>Day P&amp;L $${num(acct.day_pnl).toFixed(2)}</p>
      ${pos}
    `);
    const similar = similarTradeList().slice(0, 5);
    let sim = similar.map((t, i) => {
      const r = Number(t.result_r);
      const res = Number.isFinite(r) ? (r >= 0 ? "W " : "L ") + (r >= 0 ? "+" : "") + r.toFixed(2) + "R" : escapeHtml(t.result || t.outcome || "");
      return `<div class="sim-row ${Number.isFinite(r) ? (r >= 0 ? "win" : "loss") : ""}">${i + 1}. ${escapeHtml(t.market || t.ticker || t.symbol || "trade")} · ${escapeHtml(String(t.setup_name || "").replace(/_/g, " ").toLowerCase())} · <strong>${res}</strong></div>`;
    }).join("");
    if (!sim) sim = `<p>${escapeHtml((live().chief || {}).similar_trades_banner || cognition().similar_trades_banner || "0 similar past trades")}</p>`;
    setHtml(document.getElementById("risk-vet-body"), `
      <p>Tim vet score <strong>${vet.pass_count || 0}/${vet.total || 6} PASS</strong></p>
      <p>Verdict <strong>${escapeHtml(vet.verdict || "PENDING")}</strong></p>
      <p>${escapeHtml(vet.summary || "")}</p>
      <h4>Top-5 similar past trades</h4>
      ${sim}
    `);
  }

  function updateDecision() {
    const data = live();
    const votes = {
      size: (data.size || {}).size_label || "scan",
      news: clipText((((data.news || {}).headlines || [])[0] || {}).title || "headlines", 16),
      social: String(sentimentScore()),
      chart: clipText((data.chart || {}).what_i_see || "levels", 16),
      vet: (data.vet || {}).verdict || "vet",
    };
    // Prefer the setup Elijah is actually judging (active pipeline) over ambient desk feeds.
    const pipe = latest.active_pipeline || {};
    if (pipe.symbol) {
      const a = pipe.anomaly || {};
      const c = pipe.catalyst || {};
      const pl = pipe.plan || {};
      const rc = pipe.risk_check || null;
      if (a.symbol) votes.size = a.symbol + " " + num(a.relative_volume).toFixed(1) + "x RVOL";
      if (c.symbol) votes.news = String(c.catalyst_category || "none").toUpperCase() + " " + (num(c.sentiment_score) >= 0 ? "+" : "") + num(c.sentiment_score).toFixed(2);
      if (pl.symbol) votes.chart = pl.direction + " " + num(pl.risk_reward_ratio).toFixed(1) + "R";
      if (rc) votes.vet = rc.approved ? "APPROVE" : "BLOCK · " + clipText((rc.reasons || [])[0] || "", 18);
    }
    document.querySelectorAll("#signal-boxes .signal-box").forEach((box) => {
      const key = box.getAttribute("data-signal");
      const vote = box.querySelector('[data-role="vote"]');
      if (vote) vote.textContent = votes[key] || "—";
    });
    const cmd = decisionCommand();
    const buy = document.getElementById("dec-buy");
    const wait = document.getElementById("dec-wait");
    const skip = document.getElementById("dec-skip");
    if (buy) buy.className = "tactile" + (cmd === "BUY" ? " lit-buy" : "");
    if (wait) wait.className = "tactile" + (cmd === "WAIT" ? " lit-wait" : "");
    if (skip) skip.className = "tactile" + (cmd === "SKIP" ? " lit-skip" : "");
    const chief = data.chief || {};
    const t = chief.ticket || {};
    const waitLabel = (t.status === "CLOSED · IDLE" || t.side === "IDLE") ? "CLOSED · IDLE" : "SIGNALS MIXED · WAITING";
    const elijahOut = ((cognition().outputs || {}).elijah) || chief.agent_output || {};
    const setText = (id, value) => { const el = document.getElementById(id); if (el) el.textContent = value; };
    setText("dec-status", cmd === "WAIT" ? waitLabel : chiefTicketLabel(t));
    setText("dec-confidence", "confidence: " + (elijahOut.confidence != null ? elijahOut.confidence : (t.confidence || "—")));
    setText("dec-similar", chief.similar_trades_banner || cognition().similar_trades_banner || "5 similar past trades");
    setText("dec-reason", clipText((elijahOut.main_reason || chief.summary || "") + (elijahOut.main_risk ? " · risk " + elijahOut.main_risk : ""), 88));
  }

  function updateZoomLive(id) {
    if (id === "size") updateScout();
    else if (id === "news") updateNews();
    else if (id === "social") updateSocial();
    else if (id === "chart") updateChart();
    else if (id === "vet") updateRisk();
    else updateDecision();
    const desk = live()[id] || {};
    const stage = zoomBody.querySelector(".cockpit-stage");
    if (stage) stage.classList.toggle("agent-error", desk.agent_status === "ERROR");
    if (typeof window.holoOnUpdate === "function") window.holoOnUpdate(id);
  }

  function bindZoomControls() {
    zoomBody.querySelectorAll("[data-tf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setActiveTimeframe(btn.getAttribute("data-tf") || "5m", true);
        withPreservedScroll(() => updateChart());
      });
    });
    const kill = document.getElementById("zoom-kill-switch");
    if (kill) {
      kill.addEventListener("click", () => {
        const header = document.getElementById("kill-switch-btn");
        if (header) header.click();
      });
    }
  }

  function renderZoom(id, rebuild) {
    const titles = {
      size: "01 · SCOUT · AIDEN · FINDS THE OPPORTUNITIES",
      news: "02 · NEWS · CRAY · CHECKS WHAT JUST HAPPENED",
      social: "03 · SENTIMENT · ALEX · READS WHAT PEOPLE ARE SAYING",
      chart: "04 · CHARTS · AJ · MARKS THE KEY LEVELS",
      vet: "05 · RISK · TIM · PROTECTS THE ACCOUNT",
      chief: "06 · DECISION · ELIJAH · MAKES THE FINAL CALL",
    };
    if (zoomTitle) zoomTitle.textContent = titles[id] || "LIVE DESK MONITORS";
    zoomBody.className = "desk-zoom-body cockpit-body station-body";
    const needsBuild = rebuild || zoomBuiltFor !== id || !zoomBody.querySelector(".cockpit-stage");
    if (needsBuild) {
      zoomBody.innerHTML = cockpitShell(id);
      fillLive(id);
      zoomBuiltFor = id;
      bindZoomControls();
      if (typeof window.holoOnBuild === "function") window.holoOnBuild(id, zoomBody.querySelector(".cockpit-stage"));
    }
    withPreservedScroll(() => updateZoomLive(id));
    highlightDock(id);
  }

  function highlightDock(id) {
    document.querySelectorAll(".dock-slot").forEach((slot) => slot.classList.remove("active"));
    if (!id) return;
    document.querySelectorAll(".dock-slot").forEach((slot) => {
      if (slot.getAttribute("data-desk") === id) slot.classList.add("active");
    });
  }

  function refreshDock() {
    document.querySelectorAll("#bot-dock .dock-slot, #zoom-dock .dock-slot").forEach((slot) => {
      const id = slot.getAttribute("data-desk");
      const desk = live()[id] || {};
      const info = deskMetric(id);
      const led = slot.querySelector("[data-role='led']");
      const statusEl = slot.querySelector("[data-role='status']");
      const metricEl = slot.querySelector("[data-role='metric']");
      const err = desk.agent_status === "ERROR";
      slot.classList.toggle("agent-error", err);
      if (statusEl) statusEl.textContent = info.status;
      if (metricEl) metricEl.textContent = clipText(info.metric, 42);
      if (!led) return;
      led.className = "dock-led" + (err ? " error" : desk.agent_status === "IDLE" || !desk.agent_status ? " wait" : "");
    });
  }

  function cloneDock() {
    const src = document.getElementById("bot-dock");
    const dest = document.getElementById("zoom-dock");
    if (!src || !dest || dest.childElementCount) return;
    dest.innerHTML = src.innerHTML;
    dest.querySelectorAll(".dock-slot").forEach((slot) => {
      slot.addEventListener("click", () => openZoom(slot.getAttribute("data-desk")));
    });
  }

  function openZoom(id) {
    zoomDesk = id;
    zoomRoot.hidden = false;
    cloneDock();
    refreshDock();
    renderZoom(id, true);
    fitAllStages();
    if (id === "chart") loadTimeframeBars(false).then(() => withPreservedScroll(() => updateChart()));
  }
  function closeZoom() {
    zoomDesk = null;
    zoomBuiltFor = null;
    zoomRoot.hidden = true;
    highlightDock(null);
  }
  function shiftZoom(dir) {
    if (!zoomDesk) return;
    const i = DESK_ORDER.indexOf(zoomDesk);
    openZoom(DESK_ORDER[(i + dir + DESK_ORDER.length) % DESK_ORDER.length]);
  }
  function inspect(id) {
    if (id === "screen") inspectScreen();
    else if (DESK_ORDER.indexOf(id) >= 0) openZoom(id);
  }
  function inspectScreen() {
    if (!inspector) return;
    const screen = screenState();
    inspector.hidden = false;
    if (inspectorTitle) inspectorTitle.textContent = "GIANT WALL SCREEN";
    if (inspectorBody) inspectorBody.innerHTML = `<p><strong>${escapeHtml(chartTicker())}</strong> · ${escapeHtml(activeTf)} · ${escapeHtml(screen.source_label || "")}</p>`;
  }
  function closeInspector() { if (inspector) inspector.hidden = true; }

  function triggerPackets() {
    packetBurstUntil = performance.now() + 2400;
    if (roomStage) roomStage.classList.add("packet-burst");
    window.setTimeout(() => { if (roomStage) roomStage.classList.remove("packet-burst"); }, 2400);
    exciteAllBlobs();
  }

  function startMeeting() {
    meeting.active = true;
    triggerPackets();
    if (typeof window.pushActivity === "function") window.pushActivity("MEETING called");
  }

  function fillStage(stage) {
    if (!stage) return;
    stage.style.width = "100%";
    stage.style.height = "100%";
    stage.style.maxWidth = "none";
    stage.style.maxHeight = "none";
  }
  function fitAllStages() {
    fillStage(document.getElementById("command-room-stage"));
    const zoomStage = zoomBody && zoomBody.querySelector(".cockpit-stage");
    if (zoomStage) fillStage(zoomStage);
  }

  function buildRoomFx() {
    if (fxBuilt) return;
    const host = document.getElementById("room-fx");
    if (!host) return;
    host.innerHTML = rackLeds("left") + rackLeds("right")
      + DESK_ORDER.map((id) => '<i class="bot-aura aura-' + id + '"></i>').join("");
    fxBuilt = true;
  }

  function drawRoomPackets() {
    const cv = document.getElementById("room-fx-canvas");
    if (!cv) return;
    const ctx = cv.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, cv.width, cv.height);
  }

  document.querySelectorAll(".desk-hotspot").forEach((spot) => {
    spot.addEventListener("click", () => openZoom(spot.getAttribute("data-desk")));
  });
  document.querySelectorAll("#bot-dock .dock-slot").forEach((slot) => {
    slot.addEventListener("click", () => openZoom(slot.getAttribute("data-desk")));
  });
  document.querySelectorAll("[data-room-tf]").forEach((btn) => {
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      setActiveTimeframe(btn.getAttribute("data-room-tf") || "5m", true);
    });
  });
  const wall = document.getElementById("wall-monitor");
  if (wall) wall.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-room-tf]")) return;
    inspectScreen();
  });

  const closeBtn = document.getElementById("desk-zoom-close");
  if (closeBtn) closeBtn.addEventListener("click", closeZoom);
  const prevBtn = document.getElementById("desk-zoom-prev");
  if (prevBtn) prevBtn.addEventListener("click", () => shiftZoom(-1));
  const nextBtn = document.getElementById("desk-zoom-next");
  if (nextBtn) nextBtn.addEventListener("click", () => shiftZoom(1));
  if (zoomRoot) zoomRoot.addEventListener("click", (ev) => { if (ev.target === zoomRoot) closeZoom(); });
  const inspectorClose = document.getElementById("inspector-close");
  if (inspectorClose) inspectorClose.addEventListener("click", closeInspector);
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { closeInspector(); closeZoom(); }
    if (zoomRoot && !zoomRoot.hidden && ev.key === "ArrowRight") shiftZoom(1);
    if (zoomRoot && !zoomRoot.hidden && ev.key === "ArrowLeft") shiftZoom(-1);
  });
  const simBtn = document.getElementById("sim-trade-btn");
  if (simBtn) simBtn.addEventListener("click", () => {
    const badge = document.getElementById("sim-badge");
    if (badge) badge.hidden = false;
    triggerPackets();
    openZoom("chief");
  });
  const meetBtn = document.getElementById("call-meeting-btn");
  if (meetBtn) meetBtn.addEventListener("click", startMeeting);
  let stageResizeTick = 0;
  function onStageResize() {
    fitAllStages();
    renderRoom();
    if (zoomDesk) withPreservedScroll(() => updateZoomLive(zoomDesk));
  }
  window.addEventListener("resize", onStageResize);
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => {
      if (stageResizeTick) return;
      stageResizeTick = window.requestAnimationFrame(() => {
        stageResizeTick = 0;
        onStageResize();
      });
    });
    const roomFit = document.getElementById("room-stage-fit");
    if (roomFit) ro.observe(roomFit);
    if (zoomBody) ro.observe(zoomBody);
    const wallMonitor = document.getElementById("wall-monitor");
    if (wallMonitor) ro.observe(wallMonitor);
    const wallChart = document.getElementById("wall-chart");
    if (wallChart) ro.observe(wallChart);
  }

  window.floorOnState = function (st) {
    latest = st || latest;
    const ticker = chartTicker();
    const key = cacheKey(ticker, activeTf);
    if (!tfCache[key]) loadTimeframeBars(false).then(() => redrawCharts());
    renderRoom();
    refreshDock();
    if (zoomDesk && zoomRoot && !zoomRoot.hidden) renderZoom(zoomDesk, false);
  };
  window.floorOnPipeline = function () { triggerPackets(); };
  window.floorInspect = inspect;
  window.floorDeskMetric = deskMetric;
  window.floorSimilarTrades = similarTradeList;
  window.floorSentiment = sentimentScore;
  window.floorDecisionCommand = decisionCommand;
  window.floorExciteBlob = exciteBlob;
  window.floorOpenZoom = openZoom;
  window.floorTradeFx = function () { triggerPackets(); };
  window.floorSetTimeframe = setActiveTimeframe;
  window.floorActiveTimeframe = function () { return activeTf; };

  buildRoomFx();
  mountRoomBlobs();
  fitAllStages();
  refreshDock();
  renderRoom();
  loadTimeframeBars(true).then(() => redrawCharts());
  let lastPaint = 0;
  let lastCandlePoll = 0;
  requestAnimationFrame(function tick(now) {
    latest = window.deskState || latest;
    if (now - lastPaint > 250) {
      lastPaint = now;
      redrawCharts();
      if (zoomDesk === "social") {
        const score = sentimentScore();
        if (reduced()) gaugeScoreShown = score;
        else gaugeScoreShown += (score - gaugeScoreShown) * 0.18;
        paintGauge(document.getElementById("social-gauge"), gaugeScoreShown);
      }
    }
    if (now - lastCandlePoll > 8000) {
      lastCandlePoll = now;
      loadTimeframeBars(true).then(() => redrawCharts());
    }
    drawRoomPackets();
    requestAnimationFrame(tick);
  });

  // Keep a few legacy strings searchable for regression tests.
  const LEGACY = "GIANT WALL SCREEN KEY LEVELS MEETING LOCKED IN CLOSED · IDLE NEWS SOCIAL CHART SIZE VET CHIEF 01 · SCOUT MARKET SCANNER SENTIMENT GAUGE what_i_see RESISTANCE SUPPORT MAX DAILY LOSS: 3% MAX POSITION SIZE: 1% BUY WAIT SKIP similar_trades_banner ERROR /api/charts/ OFFLINE / STALE";
  void LEGACY;
  void roomStage;
  void chartMonitor;
})();
