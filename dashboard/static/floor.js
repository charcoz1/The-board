/* 16-bit pixel-art trading floor: 6 independent live-screen desks */

(function () {
  const canvas = document.getElementById("floor-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const inspector = document.getElementById("review-inspector");
  const inspectorTitle = document.getElementById("inspector-title");
  const inspectorBody = document.getElementById("inspector-body");
  const zoomRoot = document.getElementById("desk-zoom");
  const zoomTitle = document.getElementById("desk-zoom-title");
  const zoomBody = document.getElementById("desk-zoom-body");

  const W = 1280;
  const H = 780;
  canvas.width = W;
  canvas.height = H;

  const DESK_ORDER = ["news", "social", "chart", "size", "vet", "chief"];
  const desks = {
    news: { x: 36, y: 248, w: 360, role: "NEWS", color: "#3dff9a", monitors: 3, pace: 3700 },
    social: { x: 430, y: 248, w: 360, role: "SOCIAL", color: "#ff9f43", monitors: 3, pace: 2900 },
    chart: { x: 824, y: 248, w: 420, role: "CHART", color: "#7dffb0", monitors: 3, pace: 5300 },
    size: { x: 36, y: 512, w: 360, role: "SIZE", color: "#4cc9ff", monitors: 3, pace: 4400 },
    vet: { x: 430, y: 512, w: 360, role: "VET", color: "#d4a5ff", monitors: 3, pace: 6100 },
    chief: { x: 860, y: 488, w: 380, role: "CHIEF", color: "#ffb347", monitors: 3, pace: 4900 },
  };

  let latest = window.deskState || {};
  let packets = [];
  let zoomDesk = null;
  let zoomAnim = 0;
  const agents = {};
  DESK_ORDER.forEach((id, idx) => {
    agents[id] = {
      monitor: idx % 3,
      nextAt: performance.now() + 400 + idx * 370 + Math.random() * 900,
      speech: "",
      speechUntil: 0,
      speechAlpha: 0,
      cursor: 0,
      scroll: 0,
      articleScroll: 0,
      typed: 0,
      vetTick: 0,
      goldCycle: 0,
      lastFinding: "",
    };
  });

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
  function live() { return (latest && latest.live_desks) || {}; }
  function screenState() { return (latest && latest.market_screen) || {}; }

  function jitter(base) {
    return base + (Math.random() * 0.46 - 0.18) * base;
  }

  function findingFor(id) {
    const data = live();
    if (id === "news") {
      const h = ((data.news || {}).headlines || [])[0];
      if (!h) return "";
      const title = String(h.title || "");
      if (/cpi|fed|fomc/i.test(title)) return title.match(/cpi|fed|fomc/i)[0].toUpperCase() + " headline live";
      return title.slice(0, 28);
    }
    if (id === "social") {
      const m = ((data.social || {}).mentions || [])[0];
      if (m && m.symbol) return "$" + m.symbol + " chatter +" + Number(m.spike || 1).toFixed(1) + "x";
      const p = ((data.social || {}).posts || [])[0];
      return p ? ("$" + ((p.cashtags || [])[0] || p.symbol || "SOC")) : "";
    }
    if (id === "chart") {
      const mons = ((data.chart || {}).monitors || []);
      const br = mons.find((m) => m.breakout || (m.levels && m.levels.breakout));
      if (br) return (br.symbol || "CHART") + " breakout " + (br.interval || "");
      const m = mons[0];
      return m ? (m.symbol + " " + Number(m.last || 0).toFixed(2)) : "";
    }
    if (id === "size") {
      return (data.size && data.size.size_label) ? ("Size: " + data.size.size_label) : "";
    }
    if (id === "vet") {
      return (data.vet && data.vet.summary) || "";
    }
    if (id === "chief") {
      const t = (data.chief || {}).ticket || {};
      if (t.status === "FILLED") return "Filled " + t.qty + " " + t.ticker;
      if (t.ticker) return (t.status || "TICKET") + " " + t.ticker;
    }
    return "";
  }

  function stepAgents(now) {
    DESK_ORDER.forEach((id) => {
      const ag = agents[id];
      const spec = desks[id];
      if (now >= ag.nextAt) {
        ag.monitor = (ag.monitor + 1) % spec.monitors;
        ag.nextAt = now + jitter(spec.pace);
        ag.typed = 0;
        ag.vetTick = 0;
        if (id === "chart") ag.goldCycle = (ag.goldCycle + 1) % 2;
        const finding = findingFor(id);
        if (finding && finding !== ag.lastFinding && Math.random() > 0.18) {
          ag.speech = finding;
          ag.speechUntil = now + 2800 + Math.random() * 900;
          ag.lastFinding = finding;
        }
      }
      ag.cursor = (ag.cursor + 0.035 + (DESK_ORDER.indexOf(id) * 0.004)) % 1;
      ag.scroll = (ag.scroll + 0.012 + DESK_ORDER.indexOf(id) * 0.0015) % 1;
      ag.articleScroll += reduced() ? 0 : 0.18 + DESK_ORDER.indexOf(id) * 0.02;
      ag.typed = Math.min(5, ag.typed + 0.02);
      ag.vetTick = Math.min(7, ag.vetTick + 0.018);
      if (ag.speech && now > ag.speechUntil) ag.speechAlpha = Math.max(0, ag.speechAlpha - 0.04);
      else if (ag.speech) ag.speechAlpha = Math.min(1, ag.speechAlpha + 0.08);
      if (ag.speechAlpha <= 0 && now > ag.speechUntil) ag.speech = "";
    });
  }

  function drawRoom() {
    fill(0, 0, W, H, "#0b1020");
    for (let x = 0; x < W; x += 16) {
      fill(x, 0, 16, 214, x % 32 === 0 ? "#1a2744" : "#152038");
      fill(x + 14, 0, 2, 214, "#243656");
    }
    fill(0, 212, W, 4, "#ff4fd8");
    fill(0, 216, W, 3, "#3df0ff");
    for (let y = 219; y < H; y += 18) {
      for (let x = 0; x < W; x += 18) {
        fill(x, y, 18, 18, ((x + y) / 18) % 2 === 0 ? "#3a2a4a" : "#433254");
        fill(x, y, 18, 1, "#2a1e38");
      }
    }
    fill(1188, 24, 70, 86, "#2a1840");
    fill(1192, 28, 62, 78, "#3b2160");
    fill(1206, 42, 34, 34, "#ff4fd8");
    fill(1214, 50, 18, 18, "#3df0ff");
    text("DESK", 1206, 96, "#f4d7ff", 10);
    fill(40, 168, 18, 28, "#6b3f24");
    fill(32, 132, 34, 40, "#1f8a4c");
    fill(38, 118, 22, 22, "#39c46a");
  }

  function drawCandles(bars, x, y, w, h, opts) {
    opts = opts || {};
    fill(x, y, w, h, "#071018");
    if (!bars || !bars.length) {
      text("LIVE…", x + 6, y + h / 2, "#89a", 9);
      return;
    }
    const view = opts.zoomRecent ? bars.slice(-Math.min(bars.length, opts.zoomRecent)) : bars;
    const highs = view.map((b) => Number(b.high));
    const lows = view.map((b) => Number(b.low));
    let minP = Math.min.apply(null, lows);
    let maxP = Math.max.apply(null, highs);
    const levels = opts.levels || {};
    ["support", "resistance", "vwap"].forEach((k) => {
      if (levels[k]) {
        minP = Math.min(minP, Number(levels[k]));
        maxP = Math.max(maxP, Number(levels[k]));
      }
    });
    const span = Math.max(0.01, maxP - minP);
    const n = view.length;
    const step = w / Math.max(n, 1);
    const yOf = (price) => y + 4 + (1 - (Number(price) - minP) / span) * (h - 8);
    view.forEach((b, i) => {
      const cx = x + i * step + step / 2;
      const up = Number(b.close) >= Number(b.open);
      ctx.strokeStyle = up ? "#39ff88" : "#ff4d6d";
      ctx.beginPath();
      ctx.moveTo(cx, yOf(b.high));
      ctx.lineTo(cx, yOf(b.low));
      ctx.stroke();
      fill(cx - Math.max(1, step * 0.28), Math.min(yOf(b.open), yOf(b.close)), Math.max(2, step * 0.56), Math.max(1, Math.abs(yOf(b.close) - yOf(b.open))), up ? "#39ff88" : "#ff4d6d");
    });
    const drawLevel = (price, color, dash) => {
      if (!price) return;
      const ly = yOf(price);
      ctx.strokeStyle = color;
      ctx.setLineDash(dash || []);
      ctx.beginPath();
      ctx.moveTo(x + 2, ly);
      ctx.lineTo(x + w - 2, ly);
      ctx.stroke();
      ctx.setLineDash([]);
    };
    if (opts.progress == null || opts.progress > 0.25) drawLevel(levels.support, "#39ff88", [4, 3]);
    if (opts.progress == null || opts.progress > 0.5) drawLevel(levels.resistance, "#ff4d6d", [4, 3]);
    if ((opts.progress == null || opts.progress > 0.7) && (levels.vwap_series || []).length) {
      ctx.strokeStyle = "#ffbf3c";
      ctx.beginPath();
      const series = levels.vwap_series.slice(-view.length);
      series.forEach((v, i) => {
        const cx = x + i * step + step / 2;
        if (i === 0) ctx.moveTo(cx, yOf(v));
        else ctx.lineTo(cx, yOf(v));
      });
      ctx.stroke();
    } else if (levels.vwap) {
      drawLevel(levels.vwap, "#3df0ff", []);
    }
  }

  function drawGiantScreen() {
    const screen = screenState();
    const big = (screen.desks && screen.desks.big_screen) || {};
    const symbol = big.symbol || screen.active_symbol || "NVDA";
    const bars = big.bars || screen.active_bars || [];
    const price = Number(big.price || (bars.length ? bars[bars.length - 1].close : 0));
    fill(300, 18, 560, 176, "#0a0f18");
    fill(306, 24, 548, 164, "#05080f");
    fill(310, 28, 540, 18, "#101826");
    text(symbol + " · " + (screen.interval || "15M") + " · ACTIVE SETUP", 316, 41, "#9fffe0", 11);
    text((screen.source_label || "REAL DATA"), 700, 41, screen.real_data ? "#39ff88" : "#ffbf3c", 10);
    drawCandles(bars, 314, 50, 470, 128, { ma: true });
    fill(790, 50, 58, 128, "#081018");
    fill(794, 104, 50, 18, price >= Number((bars[0] || {}).open || price) ? "#0f3d28" : "#3d1520");
    text(price ? price.toFixed(2) : "--", 796, 117, "#ffbf3c", 11);
  }

  function drawMonitor(x, y, w, h, glow, active) {
    fill(x - 2, y - 2, w + 4, h + 4, "#1a2233");
    fill(x, y, w, h, "#071018");
    ctx.strokeStyle = active ? "#fff6c2" : (glow || "#3df0ff");
    ctx.lineWidth = active ? 2 : 1;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    ctx.lineWidth = 1;
  }

  function drawCursorAndBar(x, y, w, h, ag) {
    if (reduced()) return;
    const cy = y + 6 + ag.cursor * (h - 14);
    fill(x + w - 6, y + 4, 3, h - 8, "#1a2233");
    fill(x + w - 6, y + 4 + ag.scroll * (h - 18), 3, 10, "#9ad7ff");
    fill(x + 4 + ag.cursor * (w - 16), cy, 5, 5, "#fff6c2");
    fill(x + 6 + ag.cursor * (w - 16), cy + 4, 2, 4, "#fff6c2");
  }

  function drawBot(x, y, color, look, bob) {
    const dy = reduced() ? 0 : Math.round(Math.sin(bob) * 1);
    const hx = look * 3;
    fill(x + 10, y + 18 + dy, 18, 16, color);
    fill(x + 12 + hx, y + 8 + dy, 14, 12, "#f2d2b6");
    fill(x + 14 + hx + (look < 0 ? -1 : look > 0 ? 1 : 0), y + 12 + dy, 3, 3, "#1a1a1a");
    fill(x + 21 + hx + (look < 0 ? -1 : look > 0 ? 1 : 0), y + 12 + dy, 3, 3, "#1a1a1a");
    fill(x + 8, y + 34, 22, 8, "#2a3348");
    fill(x + 6, y + 40, 4, 10, "#1b2233");
    fill(x + 28, y + 40, 4, 10, "#1b2233");
  }

  function drawSpeech(id) {
    const ag = agents[id];
    if (!ag.speech || ag.speechAlpha <= 0) return;
    const spec = desks[id];
    const label = String(ag.speech).slice(0, 28);
    const bw = Math.min(210, 16 + label.length * 6);
    const bx = spec.x + 40;
    const by = spec.y - 28;
    ctx.globalAlpha = ag.speechAlpha;
    fill(bx, by, bw, 18, "#f4f0d8");
    fill(bx + 18, by + 18, 8, 6, "#f4f0d8");
    text(label, bx + 6, by + 13, "#1a1208", 10);
    ctx.globalAlpha = 1;
  }

  function clipText(str, n) {
    const s = String(str || "");
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  }

  function drawNewsDesk() {
    const spec = desks.news;
    const ag = agents.news;
    const news = live().news || {};
    const headlines = news.headlines || [];
    const article = news.article || {};
    const sentiment = news.sentiment || [];
    fill(spec.x + 8, spec.y + 92, spec.w - 20, 10, "rgba(0,0,0,0.28)");
    const mons = [
      [spec.x, spec.y, 108, 70],
      [spec.x + 116, spec.y - 10, 124, 80],
      [spec.x + 248, spec.y, 108, 70],
    ];
    mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    // Mon 1 scrolling headlines, newest slide in at top
    const slide = reduced() ? 0 : (ag.scroll * 14);
    headlines.slice(0, 5).forEach((h, i) => {
      text(clipText(h.title, 16), spec.x + 4, spec.y + 14 + i * 12 - slide, i === 0 ? "#fff6c2" : "#d7ffe8", 8);
    });
    if (!headlines.length) text(news.source === "degraded" ? "NEWS DEGRADED" : "FETCHING RSS", spec.x + 8, spec.y + 36, "#ffbf3c", 8);
    // Mon 2 article scroll + highlights
    const body = String(article.body || article.title || "Opening live article…");
    const lines = body.match(/.{1,18}/g) || [];
    const start = Math.floor(ag.articleScroll / 8) % Math.max(1, lines.length);
    lines.slice(start, start + 6).forEach((ln, i) => {
      const key = (article.key_lines || []).some((k) => ln && k.toLowerCase().includes(ln.toLowerCase().slice(0, 10)));
      if (key) fill(spec.x + 120, spec.y + 2 + i * 12, 112, 11, "rgba(255,191,60,0.28)");
      text(ln, spec.x + 122, spec.y + 12 + i * 12, key ? "#ffe7a8" : "#d7ffe8", 8);
    });
    // Mon 3 sentiment
    sentiment.slice(0, 4).forEach((row, i) => {
      const score = Number(row.score || 0);
      text(row.symbol, spec.x + 252, spec.y + 16 + i * 14, "#b8ffd4", 8);
      fill(spec.x + 286, spec.y + 8 + i * 14, 60, 8, "#1a2233");
      fill(spec.x + 286, spec.y + 8 + i * 14, Math.max(2, ((score + 100) / 200) * 60), 8, score >= 0 ? "#39ff88" : "#ff4d6d");
    });
    const active = mons[ag.monitor];
    drawCursorAndBar(active[0], active[1], active[2], active[3], ag);
    fill(spec.x + 8, spec.y + 78, spec.w - 24, 16, "#6b3f24");
    const look = ag.monitor - 1;
    drawBot(spec.x + 150, spec.y + 78, spec.color, look, performance.now() / 190 + spec.x);
    text("NEWS · " + (news.source || "live"), spec.x + 8, spec.y + 118, "#e8eefc", 12);
    drawSpeech("news");
  }

  function drawSocialDesk() {
    const spec = desks.social;
    const ag = agents.social;
    const social = live().social || {};
    const posts = social.posts || [];
    const reddit = social.reddit || [];
    const mentions = social.mentions || [];
    fill(spec.x + 8, spec.y + 92, spec.w - 20, 10, "rgba(0,0,0,0.28)");
    const mons = [
      [spec.x, spec.y, 108, 70],
      [spec.x + 116, spec.y - 10, 124, 80],
      [spec.x + 248, spec.y, 108, 70],
    ];
    mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    const pOff = Math.floor(ag.scroll * Math.max(1, posts.length));
    posts.slice(pOff, pOff + 4).forEach((p, i) => {
      text(clipText("@" + (p.handle || "st") + " " + (p.text || ""), 16), spec.x + 4, spec.y + 16 + i * 14, "#ffe0b8", 8);
    });
    if (!posts.length) text(social.source === "degraded" ? "SOCIAL DEGRADED" : "STOCKTWITS…", spec.x + 6, spec.y + 36, "#ffbf3c", 8);
    const rOff = Math.floor(ag.articleScroll / 10) % Math.max(1, reddit.length || 1);
    reddit.slice(rOff, rOff + 4).forEach((r, i) => {
      text("▲" + (r.upvotes || 0), spec.x + 120, spec.y + 8 + i * 16, "#ffbf3c", 8);
      text(clipText(r.title, 14), spec.x + 150, spec.y + 8 + i * 16, "#f4e4c8", 8);
    });
    if (!reddit.length) text(social.reddit_source === "degraded" ? "REDDIT DEGRADED" : "REDDIT…", spec.x + 124, spec.y + 36, "#ffbf3c", 8);
    const bars = (mentions[0] && mentions[0].bars) || mentions.map((m) => Number(m.count || 0));
    const maxV = Math.max.apply(null, bars.concat([1]));
    bars.slice(-8).forEach((v, i) => {
      const bh = Math.max(2, (v / maxV) * 48);
      fill(spec.x + 254 + i * 12, spec.y + 62 - bh, 9, bh, Number((mentions[0] || {}).spike || 1) > 1.4 ? "#ff4d6d" : "#ff9f43");
    });
    const active = mons[ag.monitor];
    drawCursorAndBar(active[0], active[1], active[2], active[3], ag);
    fill(spec.x + 8, spec.y + 78, spec.w - 24, 16, "#6b3f24");
    drawBot(spec.x + 150, spec.y + 78, spec.color, ag.monitor - 1, performance.now() / 175 + spec.x);
    text("SOCIAL · " + (social.source || "live"), spec.x + 8, spec.y + 118, "#e8eefc", 12);
    drawSpeech("social");
  }

  function chartMonitor(idx) {
    const chart = live().chart || {};
    const mons = chart.monitors || [];
    let mon = mons[idx] || {};
    if (idx === 2 && agents.chart.goldCycle && (chart.cycle || [])[0]) {
      mon = chart.cycle[0];
    } else if (idx === 2 && mon.cycle_overlay && agents.chart.goldCycle) {
      mon = mon.cycle_overlay;
    }
    return mon;
  }

  function drawChartDesk() {
    const spec = desks.chart;
    const ag = agents.chart;
    fill(spec.x + 8, spec.y + 92, spec.w - 20, 10, "rgba(0,0,0,0.28)");
    const boxes = [
      [spec.x, spec.y, 128, 74],
      [spec.x + 136, spec.y - 10, 140, 84],
      [spec.x + 284, spec.y, 128, 74],
    ];
    boxes.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    boxes.forEach((m, i) => {
      const mon = chartMonitor(i);
      const progress = ag.monitor === i ? Math.min(1, (performance.now() % desks.chart.pace) / (desks.chart.pace * 0.7)) : 1;
      drawCandles(mon.bars || [], m[0] + 2, m[1] + 12, m[2] - 4, m[3] - 14, {
        levels: mon.levels || mon,
        zoomRecent: 28,
        progress: progress,
      });
      text(clipText(mon.label || mon.symbol || "CHART", 16), m[0] + 4, m[1] + 10, "#d7ffe8", 8);
    });
    const active = boxes[ag.monitor];
    drawCursorAndBar(active[0], active[1], active[2], active[3], ag);
    fill(spec.x + 8, spec.y + 78, spec.w - 24, 16, "#6b3f24");
    drawBot(spec.x + 180, spec.y + 78, spec.color, ag.monitor - 1, performance.now() / 210 + spec.x);
    text("CHART · S/R · VWAP", spec.x + 8, spec.y + 118, "#e8eefc", 12);
    drawSpeech("chart");
  }

  function drawSizeDesk() {
    const spec = desks.size;
    const ag = agents.size;
    const size = live().size || {};
    const steps = size.steps || [];
    const meter = size.risk_meter || {};
    fill(spec.x + 8, spec.y + 92, spec.w - 20, 10, "rgba(0,0,0,0.28)");
    const mons = [
      [spec.x, spec.y, 150, 74],
      [spec.x + 160, spec.y - 8, 190, 82],
    ];
    mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i || (i === 1 && ag.monitor === 2)));
    const typed = Math.floor(ag.typed);
    steps.slice(0, Math.max(1, typed)).forEach((st, i) => {
      text(st.label, spec.x + 8, spec.y + 16 + i * 12, "#9fe7ff", 8);
      text(clipText(st.value, 14), spec.x + 78, spec.y + 16 + i * 12, "#e8eefc", 8);
    });
    const val = Number(meter.value || 0);
    const color = meter.color === "red" ? "#ff4d6d" : meter.color === "yellow" ? "#ffbf3c" : "#39ff88";
    text("RISK METER", spec.x + 170, spec.y + 14, "#c8f1ff", 9);
    fill(spec.x + 170, spec.y + 24, 160, 14, "#1a2233");
    fill(spec.x + 170, spec.y + 24, Math.max(4, val / 100 * 160), 14, color);
    const needleX = spec.x + 170 + (val / 100) * 160;
    fill(needleX, spec.y + 20, 3, 22, "#fff6c2");
    text((meter.color || "green").toUpperCase() + " " + val.toFixed(0) + "%", spec.x + 170, spec.y + 56, color, 10);
    text(size.size_label || "", spec.x + 170, spec.y + 70, "#e8eefc", 9);
    const active = mons[Math.min(ag.monitor, 1)];
    drawCursorAndBar(active[0], active[1], active[2], active[3], ag);
    fill(spec.x + 8, spec.y + 78, spec.w - 24, 16, "#6b3f24");
    drawBot(spec.x + 150, spec.y + 78, spec.color, ag.monitor === 0 ? -1 : 1, performance.now() / 200 + spec.x);
    text("SIZE / RISK · 1% ATR", spec.x + 8, spec.y + 118, "#e8eefc", 12);
    drawSpeech("size");
  }

  function drawVetDesk() {
    const spec = desks.vet;
    const ag = agents.vet;
    const vet = live().vet || {};
    const items = vet.items || [];
    fill(spec.x + 8, spec.y + 92, spec.w - 20, 10, "rgba(0,0,0,0.28)");
    const mons = [
      [spec.x, spec.y, 200, 78],
      [spec.x + 210, spec.y - 6, 140, 84],
    ];
    mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i || (i === 1 && ag.monitor === 2)));
    const shown = Math.min(items.length, Math.floor(ag.vetTick));
    items.slice(0, 6).forEach((it, i) => {
      const done = i < shown;
      const mark = !done ? "·" : it.status === "pass" ? "✓" : it.status === "fail" ? "✗" : "…";
      const col = !done ? "#8ea0c4" : it.status === "pass" ? "#39ff88" : it.status === "fail" ? "#ff4d6d" : "#ffbf3c";
      text(mark + " " + clipText(it.label, 22), spec.x + 6, spec.y + 14 + i * 11, col, 8);
    });
    const verdict = shown >= 6 ? (vet.verdict || "PENDING") : "CHECKING";
    text(verdict, spec.x + 230, spec.y + 28, verdict === "APPROVE" ? "#39ff88" : verdict === "SKIP" ? "#ff4d6d" : "#ffbf3c", 12);
    text((vet.summary || ""), spec.x + 220, spec.y + 50, "#f0ddff", 9);
    const active = mons[Math.min(ag.monitor, 1)];
    drawCursorAndBar(active[0], active[1], active[2], active[3], ag);
    fill(spec.x + 8, spec.y + 78, spec.w - 24, 16, "#6b3f24");
    drawBot(spec.x + 150, spec.y + 78, spec.color, ag.monitor === 0 ? -1 : 1, performance.now() / 230 + spec.x);
    text("VET · LIVE CHECKLIST", spec.x + 8, spec.y + 118, "#e8eefc", 12);
    drawSpeech("vet");
  }

  function drawChief() {
    const spec = desks.chief;
    const ag = agents.chief;
    const chief = live().chief || {};
    const ticket = chief.ticket || {};
    const positions = chief.positions || [];
    const pnl = chief.pnl || {};
    fill(spec.x + 10, spec.y + 108, spec.w - 20, 12, "rgba(0,0,0,0.28)");
    fill(spec.x + 142, spec.y + 28, 66, 56, "#e07a2f");
    fill(spec.x + 150, spec.y + 16, 50, 20, "#f0a050");
    fill(spec.x + 138, spec.y + 70, 74, 10, "#c45f1c");
    const look = ag.monitor - 1;
    const dy = reduced() ? 0 : Math.round(Math.sin(performance.now() / 240) * 1);
    const hx = look * 3;
    fill(spec.x + 164, spec.y + 42 + dy, 22, 18, "#1d2a4a");
    fill(spec.x + 166 + hx, spec.y + 30 + dy, 18, 14, "#f2d2b6");
    fill(spec.x + 170 + hx, spec.y + 35 + dy, 3, 3, "#111");
    fill(spec.x + 178 + hx, spec.y + 35 + dy, 3, 3, "#111");
    fill(spec.x + 158, spec.y + 12, 44, 12, "#ffb347");
    text("CHIEF", spec.x + 164, spec.y + 22, "#2a1808", 9);

    const boxes = [
      [spec.x, spec.y - 4, 120, 70],
      [spec.x + 128, spec.y - 12, 124, 78],
      [spec.x + 260, spec.y - 4, 116, 70],
    ];
    boxes.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    text("ORDER TICKET", spec.x + 6, spec.y + 10, "#ffe7b0", 8);
    text((ticket.side || "—") + " " + (ticket.ticker || ""), spec.x + 6, spec.y + 24, "#fff6c2", 10);
    text("QTY " + (ticket.qty || 0) + "  " + (ticket.status || ""), spec.x + 6, spec.y + 38, "#e8eefc", 8);
    text("IN " + Number(ticket.entry || 0).toFixed(2), spec.x + 6, spec.y + 50, "#9fffe0", 8);
    text("SL " + Number(ticket.stop || 0).toFixed(2) + " TP " + Number(ticket.target || 0).toFixed(2), spec.x + 6, spec.y + 62, "#ffd0d8", 8);
    text("POSITIONS", spec.x + 134, spec.y + 4, "#ffe7b0", 8);
    if (!positions.length) text("FLAT BOOK", spec.x + 134, spec.y + 28, "#8ea0c4", 9);
    positions.slice(0, 3).forEach((p, i) => {
      text((p.symbol || "") + " " + (p.qty || 0), spec.x + 134, spec.y + 20 + i * 14, "#e8eefc", 8);
    });
    const upl = Number(pnl.unrealized || 0);
    const rpl = Number(pnl.realized || 0);
    text("LIVE P&L", spec.x + 266, spec.y + 12, "#ffe7b0", 8);
    text("U " + (upl >= 0 ? "+" : "") + upl.toFixed(2), spec.x + 266, spec.y + 30, upl >= 0 ? "#39ff88" : "#ff4d6d", 10);
    text("R " + (rpl >= 0 ? "+" : "") + rpl.toFixed(2), spec.x + 266, spec.y + 46, rpl >= 0 ? "#39ff88" : "#ff4d6d", 10);
    const active = boxes[ag.monitor];
    drawCursorAndBar(active[0], active[1], active[2], active[3], ag);

    fill(spec.x + 18, spec.y + 78, spec.w - 36, 22, "#6b3a22");
    fill(spec.x + 18, spec.y + 76, spec.w - 36, 4, "#8a4e2c");
    fill(spec.x + 28, spec.y + 68, 16, 10, "#222");
    fill(spec.x + 32, spec.y + 64, 8, 6, "#444");
    fill(spec.x + 70, spec.y + 66, 28, 12, "#f4f0d8");
    fill(spec.x + 300, spec.y + 50, 6, 26, "#c9a227");
    fill(spec.x + 290, spec.y + 44, 26, 10, "#ffe08a");
    fill(spec.x + 282, spec.y + 54, 42, 28, "rgba(255, 210, 90, 0.12)");
    text("CHIEF · TICKET / BOOK / P&L", spec.x + 8, spec.y + 122, "#e8eefc", 12);
    drawSpeech("chief");
  }

  function drawPackets() {
    if (reduced()) return;
    packets.forEach((p) => fill(p.x, p.y, 6, 6, p.color));
  }
  function spawnPipeline(pipeline) {
    if (reduced()) return;
    const path = [
      { x: 200, y: 300 },
      { x: 600, y: 300 },
      { x: 200, y: 560 },
      { x: 600, y: 560 },
      { x: 1000, y: 540 },
      { x: 560, y: 90 },
    ];
    packets.push({ i: 0, x: path[0].x, y: path[0].y, color: "#fff", path: path, symbol: pipeline && pipeline.symbol });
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
    for (const id of DESK_ORDER) {
      const d = desks[id];
      const h = id === "chief" ? 140 : 128;
      if (mx >= d.x - 6 && mx <= d.x + d.w && my >= d.y - 32 && my <= d.y + h) return id;
    }
    if (mx >= 300 && mx <= 860 && my >= 18 && my <= 194) return "screen";
    return null;
  }
  function canvasPoint(ev) {
    const rect = canvas.getBoundingClientRect();
    return { x: ((ev.clientX - rect.left) / rect.width) * W, y: ((ev.clientY - rect.top) / rect.height) * H };
  }

  function inspectScreen() {
    const screen = screenState();
    const data = ((screen.desks || {}).big_screen) || {};
    inspector.hidden = false;
    inspectorTitle.textContent = "GIANT WALL SCREEN";
    const bars = data.bars || screen.active_bars || [];
    inspectorBody.innerHTML = `<p><strong>${data.symbol || screen.active_symbol || "NVDA"}</strong> · ${screen.source_label || ""}</p>
      <p>Last $${Number(data.price || 0).toFixed(2)} · ${Number(data.change_pct || 0).toFixed(2)}%</p>
      <p>${bars.length} real candles on the wall screen.</p>`;
  }
  function closeInspector() { inspector.hidden = true; }

  function escapeHtml(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function renderZoom(id) {
    const data = live();
    const titles = {
      news: "NEWS DESK · LIVE HEADLINES / ARTICLE / SENTIMENT",
      social: "SOCIAL DESK · STOCKTWITS / REDDIT / MENTIONS",
      chart: "CHART DESK · BTC 1m / NQ 5m / GOLD 15m",
      size: "SIZE / RISK DESK · ATR CALCULATOR / RISK METER",
      vet: "VET DESK · LIVE TRADE-IDEA CHECKLIST",
      chief: "CHIEF DESK · ORDER TICKET / POSITIONS / P&L",
    };
    zoomTitle.textContent = titles[id] || "LIVE DESK MONITORS";
    let html = "";
    if (id === "news") {
      const news = data.news || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · HEADLINE FEED · ${escapeHtml(news.source)}</h3><div class="zoom-scroll">`;
      (news.headlines || []).forEach((h) => {
        html += `<div class="headline-row"><strong>${escapeHtml(h.title)}</strong><div class="muted-line">${escapeHtml(h.source)} · ${escapeHtml(h.symbol || "")} · ${escapeHtml(h.published || "")}</div></div>`;
      });
      if (!(news.headlines || []).length) html += `<p class="source-flag">No live headlines yet (${escapeHtml(news.source || "pending")}).</p>`;
      html += `</div></section>`;
      const art = news.article || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · ARTICLE READER</h3><div class="zoom-scroll"><p><strong>${escapeHtml(art.title || "Waiting for article")}</strong></p>`;
      (art.key_lines || []).forEach((ln) => { html += `<div class="key-line">${escapeHtml(ln)}</div>`; });
      html += `<p>${escapeHtml(art.body || "")}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · SENTIMENT</h3><div class="zoom-scroll">`;
      (news.sentiment || []).forEach((row) => {
        const score = Number(row.score || 0);
        const pct = ((score + 100) / 200) * 100;
        html += `<div class="sent-bar"><span>${escapeHtml(row.symbol)}</span><div class="sent-track"><div class="sent-fill" style="width:${pct}%;background:${score >= 0 ? "#39ff88" : "#ff4d6d"}"></div></div><strong>${score}</strong></div>`;
      });
      html += `</div></section>`;
    } else if (id === "social") {
      const social = data.social || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · X / STOCKTWITS · ${escapeHtml(social.source)}</h3><div class="zoom-scroll">`;
      (social.posts || []).forEach((p) => {
        html += `<div class="post-row"><strong>@${escapeHtml(p.handle)}</strong> · ${escapeHtml((p.cashtags || []).map((c) => "$" + c).join(" "))}
          <div>${escapeHtml(p.text)}</div><div class="muted-line">${escapeHtml(p.source_label || p.source)} · ${escapeHtml(p.created_at)}</div></div>`;
      });
      if (!(social.posts || []).length) html += `<p class="source-flag">Social stream ${escapeHtml(social.source || "pending")} — no fabricated posts.</p>`;
      html += `</div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · REDDIT · ${escapeHtml(social.reddit_source)}</h3><div class="zoom-scroll">`;
      (social.reddit || []).forEach((r) => {
        html += `<div class="reddit-row"><span class="upvote-badge">▲ ${Number(r.upvotes || 0)}</span> r/${escapeHtml(r.subreddit)}
          <div><strong>${escapeHtml(r.title)}</strong></div>
          <div class="muted-line">${Number(r.comments || 0)} comments · ${(r.tickers || []).map((t) => "$" + t).join(" ")}</div></div>`;
      });
      if (!(social.reddit || []).length) html += `<p class="source-flag">Reddit source ${escapeHtml(social.reddit_source || "degraded")}. Live JSON/RSS unavailable in this environment; no fake threads are shown.</p>`;
      html += `</div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · MENTION VOLUME</h3><div class="zoom-scroll">`;
      (social.mentions || []).forEach((m) => {
        html += `<div class="headline-row"><strong>$${escapeHtml(m.symbol)}</strong> count ${Number(m.count || 0)} · spike ${Number(m.spike || 1).toFixed(2)}x
          <div class="muted-line">rolling bars: ${(m.bars || []).join(" · ")}</div></div>`;
      });
      html += `</div></section>`;
    } else if (id === "chart") {
      ["0", "1", "2"].forEach((idx) => {
        const mon = chartMonitor(Number(idx));
        html += `<section class="zoom-monitor"><h3>${escapeHtml(mon.label || mon.symbol || "CHART")} · ${escapeHtml(mon.source || "")}</h3>
          <canvas class="zoom-chart" data-idx="${idx}" width="400" height="240"></canvas>
          <div class="zoom-scroll"><p>Support ${Number((mon.levels || mon).support || 0).toFixed(4)} · Resistance ${Number((mon.levels || mon).resistance || 0).toFixed(4)} · VWAP ${Number((mon.levels || mon).vwap || 0).toFixed(4)}</p>
          <p>${(mon.levels || mon).breakout ? "BREAKOUT detected" : "No breakout"} · ${(mon.levels || mon).retest ? "RETEST" : "no retest"} · last ${Number(mon.last || 0).toFixed(4)}</p></div></section>`;
      });
    } else if (id === "size") {
      const size = data.size || {};
      const meter = size.risk_meter || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · LIVE CALCULATOR</h3><div class="zoom-scroll">`;
      (size.steps || []).forEach((st) => { html += `<div class="headline-row"><strong>${escapeHtml(st.label)}</strong> ${escapeHtml(st.value)}</div>`; });
      html += `<p>Entry ${Number(size.entry || 0).toFixed(4)} · Stop ${Number(size.stop || 0).toFixed(4)} · Target ${Number(size.target || 0).toFixed(4)}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · RISK METER</h3><div class="zoom-scroll">
        <p>Meter ${Number(meter.value || 0).toFixed(1)}% · <strong>${escapeHtml((meter.color || "green").toUpperCase())}</strong></p>
        <div class="risk-meter-zoom"><div style="width:${Number(meter.value || 0)}%;background:${meter.color === "red" ? "#ff4d6d" : meter.color === "yellow" ? "#ffbf3c" : "#39ff88"}"></div></div>
        <p>Exposure ${Number(meter.exposure_pct || 0).toFixed(2)}% · Drawdown ${Number(meter.drawdown_pct || 0).toFixed(2)}% · Positions ${Number(meter.open_positions || 0)}</p>
        </div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · SIZE OUTPUT</h3><div class="zoom-scroll"><p><strong>${escapeHtml(size.size_label || "")}</strong></p>
        <p>Balance $${Number(size.balance || 0).toLocaleString()} · ATR(14) ${Number(size.atr || 0).toFixed(4)} · 1% risk $${Number(size.risk_dollars || 0).toFixed(2)}</p></div></section>`;
    } else if (id === "vet") {
      const vet = data.vet || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · CHECKLIST</h3><div class="zoom-scroll">`;
      (vet.items || []).forEach((it) => {
        const cls = it.status === "pass" ? "check-pass" : it.status === "fail" ? "check-fail" : "check-pending";
        const mark = it.status === "pass" ? "✓" : it.status === "fail" ? "✗" : "…";
        html += `<div class="check-row ${cls}"><strong>${mark} ${escapeHtml(it.label)}</strong><div>${escapeHtml(it.observed)}</div><div class="muted-line">${escapeHtml(it.reason)}</div></div>`;
      });
      html += `</div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · VERDICT</h3><div class="zoom-scroll"><p><strong>${escapeHtml(vet.verdict || "PENDING")}</strong></p><p>${escapeHtml(vet.summary || "")}</p><p>${escapeHtml(vet.symbol || "")}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · OBSERVED INPUTS</h3><div class="zoom-scroll"><p>Pass ${vet.pass_count || 0} / ${vet.total || 6}</p><p>Fail ${vet.fail_count || 0} · Pending ${vet.pending_count || 0}</p></div></section>`;
    } else if (id === "chief") {
      const chief = data.chief || {};
      const t = chief.ticket || {};
      const pnl = chief.pnl || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · ORDER TICKET</h3><div class="zoom-scroll">
        <p><strong>${escapeHtml(t.side)} ${escapeHtml(t.ticker)}</strong> · ${escapeHtml(t.status)}</p>
        <p>Qty ${escapeHtml(t.qty)} · Entry ${Number(t.entry || 0).toFixed(4)}</p>
        <p>Stop ${Number(t.stop || 0).toFixed(4)} · Target ${Number(t.target || 0).toFixed(4)}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · OPEN POSITIONS</h3><div class="zoom-scroll">`;
      (chief.positions || []).forEach((p) => {
        html += `<div class="pos-row"><strong>${escapeHtml(p.symbol)}</strong> ${escapeHtml(p.side)} ${escapeHtml(p.qty)} @ ${Number(p.avg_entry_price || 0).toFixed(2)}
          <div class="${Number(p.unrealized_pl || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">uPL ${Number(p.unrealized_pl || 0).toFixed(2)}</div></div>`;
      });
      if (!(chief.positions || []).length) html += `<p>No open positions on the live/paper book.</p>`;
      html += `</div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · LIVE P&amp;L</h3><div class="zoom-scroll">
        <p class="${Number(pnl.unrealized || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">Unrealized ${Number(pnl.unrealized || 0).toFixed(2)}</p>
        <p class="${Number(pnl.realized || 0) >= 0 ? "pnl-pos" : "pnl-neg"}">Realized ${Number(pnl.realized || 0).toFixed(2)}</p>
        <p>Day ${Number(pnl.day || 0).toFixed(2)} · Equity $${Number(pnl.equity || 0).toLocaleString()}</p></div></section>`;
    }
    zoomBody.innerHTML = html;
    if (id === "chart") paintZoomCharts();
  }

  function paintZoomCharts() {
    zoomBody.querySelectorAll("canvas.zoom-chart").forEach((cv) => {
      const idx = Number(cv.getAttribute("data-idx") || 0);
      const mon = chartMonitor(idx);
      const c = cv.getContext("2d");
      const w = cv.width;
      const h = cv.height;
      c.fillStyle = "#05080f";
      c.fillRect(0, 0, w, h);
      const bars = mon.bars || [];
      if (!bars.length) return;
      const view = bars.slice(-36);
      const levels = mon.levels || mon;
      let minP = Math.min.apply(null, view.map((b) => Number(b.low)));
      let maxP = Math.max.apply(null, view.map((b) => Number(b.high)));
      ["support", "resistance", "vwap"].forEach((k) => {
        if (levels[k]) { minP = Math.min(minP, Number(levels[k])); maxP = Math.max(maxP, Number(levels[k])); }
      });
      const span = Math.max(0.01, maxP - minP);
      const yOf = (p) => 8 + (1 - (Number(p) - minP) / span) * (h - 16);
      const step = w / view.length;
      view.forEach((b, i) => {
        const cx = i * step + step / 2;
        const up = Number(b.close) >= Number(b.open);
        c.strokeStyle = up ? "#39ff88" : "#ff4d6d";
        c.beginPath(); c.moveTo(cx, yOf(b.high)); c.lineTo(cx, yOf(b.low)); c.stroke();
        c.fillStyle = up ? "#39ff88" : "#ff4d6d";
        c.fillRect(cx - 3, Math.min(yOf(b.open), yOf(b.close)), 6, Math.max(1, Math.abs(yOf(b.close) - yOf(b.open))));
      });
      const line = (price, color, dash) => {
        if (!price) return;
        c.strokeStyle = color; c.setLineDash(dash || []);
        c.beginPath(); c.moveTo(4, yOf(price)); c.lineTo(w - 4, yOf(price)); c.stroke(); c.setLineDash([]);
      };
      line(levels.support, "#39ff88", [5, 4]);
      line(levels.resistance, "#ff4d6d", [5, 4]);
      if ((levels.vwap_series || []).length) {
        c.strokeStyle = "#ffbf3c"; c.beginPath();
        levels.vwap_series.slice(-view.length).forEach((v, i) => {
          const cx = i * step + step / 2;
          if (i === 0) c.moveTo(cx, yOf(v)); else c.lineTo(cx, yOf(v));
        });
        c.stroke();
      }
    });
  }

  function openZoom(id) {
    zoomDesk = id;
    zoomRoot.hidden = false;
    zoomAnim = 0;
    renderZoom(id);
    canvas.setAttribute("aria-label", "Zoomed " + id + " desk monitors");
  }
  function closeZoom() {
    zoomDesk = null;
    zoomRoot.hidden = true;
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

  function renderMobileLabels() {
    const box = document.getElementById("floor-mobile-labels");
    if (!box) return;
    const data = live();
    const rows = [
      ["NEWS", ((data.news || {}).source || "live")],
      ["SOCIAL", ((data.social || {}).source || "live")],
      ["CHART", ((((data.chart || {}).monitors || [])[0] || {}).symbol || "BTC")],
      ["SIZE", ((data.size || {}).size_label || "SIZE")],
      ["VET", ((data.vet || {}).summary || "VET")],
      ["CHIEF", (((data.chief || {}).ticket || {}).ticker || "CHIEF")],
    ];
    box.innerHTML = rows.map(([role, val]) => `<button type="button" data-desk="${role.toLowerCase()}">${role} ${val}</button>`).join("");
    box.querySelectorAll("button").forEach((btn) => {
      btn.addEventListener("click", () => openZoom(btn.getAttribute("data-desk")));
    });
  }

  function frame(now) {
    latest = window.deskState || latest;
    ctx.imageSmoothingEnabled = false;
    stepAgents(now);
    drawRoom();
    drawGiantScreen();
    drawNewsDesk();
    drawSocialDesk();
    drawChartDesk();
    drawSizeDesk();
    drawVetDesk();
    drawChief();
    stepPackets();
    drawPackets();
    if (zoomDesk && !zoomRoot.hidden && Math.floor(now / 1000) !== Math.floor((now - 16) / 1000)) {
      renderZoom(zoomDesk);
    }
    requestAnimationFrame(frame);
  }

  canvas.addEventListener("click", (ev) => {
    const p = canvasPoint(ev);
    const id = hitTest(p.x, p.y);
    if (id) inspect(id);
  });
  document.getElementById("inspector-close").addEventListener("click", closeInspector);
  document.getElementById("desk-zoom-close").addEventListener("click", closeZoom);
  document.getElementById("desk-zoom-prev").addEventListener("click", () => shiftZoom(-1));
  document.getElementById("desk-zoom-next").addEventListener("click", () => shiftZoom(1));
  zoomRoot.addEventListener("click", (ev) => { if (ev.target === zoomRoot) closeZoom(); });
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { closeInspector(); closeZoom(); }
    if (!zoomRoot.hidden && ev.key === "ArrowRight") shiftZoom(1);
    if (!zoomRoot.hidden && ev.key === "ArrowLeft") shiftZoom(-1);
  });

  document.getElementById("sim-trade-btn").addEventListener("click", () => {
    document.getElementById("sim-badge").hidden = false;
    spawnPipeline({ symbol: screenState().active_symbol || "NVDA", stage: "SIM" });
    openZoom("chief");
  });

  window.floorOnState = function (st) {
    latest = st || latest;
    renderMobileLabels();
    if (zoomDesk && !zoomRoot.hidden) renderZoom(zoomDesk);
  };
  window.floorOnPipeline = function (pipeline) { spawnPipeline(pipeline); };
  window.floorInspect = inspect;
  window.floorOpenZoom = openZoom;

  requestAnimationFrame(frame);
})();
