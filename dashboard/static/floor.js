/* Pixel-art trading office: Cray, Alex, AJ, Aiden, Tim, Elijah */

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
  const tooltip = document.getElementById("floor-tooltip");

  const W = 1440;
  const H = 900;
  canvas.width = W;
  canvas.height = H;

  const DESK_ORDER = ["news", "social", "chart", "size", "vet", "chief"];
  const CAST = {
    news: { name: "Cray", role: "NEWS", color: "#3dff9a", shirt: "#1d4e89", hair: "#6b3f24", skin: "#f2d2b6", glasses: true },
    social: { name: "Alex", role: "SOCIAL", color: "#ff9f43", shirt: "#1aa6a6", hair: "#e6d08a", skin: "#f2d2b6", headphones: true },
    chart: { name: "AJ", role: "CHART", color: "#7dffb0", shirt: "#1f8a4c", hair: "#1a1a1a", skin: "#f2d2b6", cap: true },
    size: { name: "Aiden", role: "SIZE / RISK", color: "#4cc9ff", shirt: "#c98412", hair: "#3b2a1d", skin: "#f2d2b6", glasses: true },
    vet: { name: "Tim", role: "VET", color: "#d4a5ff", shirt: "#7a1f3d", hair: "#1a120c", skin: "#6b4226", headset: true },
    chief: { name: "Elijah", role: "CHIEF", color: "#ffb347", shirt: "#1d2a4a", hair: "#2a1a10", skin: "#e0b894" },
  };
  const desks = {
    news: { x: 40, y: 300, w: 400, role: "NEWS", color: "#3dff9a", monitors: 3, pace: 3700 },
    social: { x: 470, y: 300, w: 400, role: "SOCIAL", color: "#ff9f43", monitors: 3, pace: 2900 },
    chart: { x: 900, y: 300, w: 500, role: "CHART", color: "#7dffb0", monitors: 3, pace: 5300 },
    size: { x: 40, y: 620, w: 400, role: "SIZE", color: "#4cc9ff", monitors: 3, pace: 4400 },
    vet: { x: 470, y: 620, w: 400, role: "VET", color: "#d4a5ff", monitors: 3, pace: 6100 },
    chief: { x: 930, y: 590, w: 470, role: "CHIEF", color: "#ffb347", monitors: 3, pace: 4900 },
  };

  let latest = window.deskState || {};
  let packets = [];
  let papers = [];
  let confetti = [];
  let zoomDesk = null;
  let hoverId = null;
  let tradeFx = { mode: null, until: 0, win: false };
  let elijah = { state: "IDLE", lookDesk: "chief", until: 0, sip: 0 };
  let lastDecisionId = null;
  const agents = {};
  DESK_ORDER.forEach((id, idx) => {
    agents[id] = {
      monitor: idx % 3,
      nextAt: performance.now() + 400 + idx * 370,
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
      walk: 0,
      idleKind: idx % 4,
    };
  });

  function reduced() { return Boolean(window.floorReducedMotion); }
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
  function clipText(str, n) {
    const s = String(str || "");
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  }
  function jitter(base) { return base + (Math.random() * 0.46 - 0.18) * base; }

  function etNow() {
    try {
      return new Date().toLocaleString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit", second: "2-digit" }) + " ET";
    } catch (e) {
      return new Date().toISOString().slice(11, 19) + " UTC";
    }
  }
  function etHour() {
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "numeric", hour12: false }).formatToParts(new Date());
    return Number((parts.find((p) => p.type === "hour") || {}).value || 12);
  }
  function marketSign() {
    const session = ((latest.account || {}).market_session || "").toUpperCase();
    if (session.includes("PRE")) return "PRE-MARKET";
    if (session.includes("AFTER") || session.includes("POST")) return "AFTER HOURS";
    if (session.includes("OPEN") || session.includes("DEMO")) return session.includes("DEMO") ? "OPEN" : "OPEN";
    if ((latest.account || {}).market_open) return "OPEN";
    const h = etHour();
    if (h >= 4 && h < 9) return "PRE-MARKET";
    if (h === 9) return "PRE-MARKET";
    if (h >= 10 && h < 16) return "OPEN";
    if (h >= 16 && h < 20) return "AFTER HOURS";
    return "CLOSED";
  }
  function marketClosed() {
    const sign = marketSign();
    return sign === "CLOSED" || sign === "AFTER HOURS";
  }

  function findingFor(id) {
    const data = live();
    if (id === "news") {
      const h = ((data.news || {}).headlines || [])[0];
      return h ? clipText(h.title, 28) : "";
    }
    if (id === "social") {
      const m = ((data.social || {}).mentions || [])[0];
      if (m && m.symbol) return "$" + m.symbol + " chatter +" + Number(m.spike || 1).toFixed(1) + "x";
      const p = ((data.social || {}).posts || [])[0];
      return p ? clipText(p.text, 28) : "";
    }
    if (id === "chart") {
      const mons = ((data.chart || {}).monitors || []);
      const m = mons[0] || {};
      if (!m.last) return m.source_badge || "OFFLINE / STALE";
      return (m.symbol || "BTC-USD") + " " + Number(m.last).toFixed(2) + " " + (m.price_timestamp || "");
    }
    if (id === "size") return (data.size && data.size.size_label) ? ("Size: " + data.size.size_label) : "";
    if (id === "vet") return (data.vet && data.vet.summary) || "";
    if (id === "chief") {
      const t = (data.chief || {}).ticket || {};
      if (t.ticker) return (t.side || t.status || "TICKET") + " " + t.ticker;
    }
    return "";
  }

  function pushLog(line) {
    if (typeof window.pushActivity === "function") window.pushActivity(line);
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
        if (finding && finding !== ag.lastFinding) {
          ag.speech = finding;
          ag.speechUntil = now + 2800;
          ag.lastFinding = finding;
          if (id !== "chief") {
            elijah.state = "SETUP";
            elijah.lookDesk = id;
            elijah.until = now + 2600;
            spawnPaper(id, "vet");
          }
          pushLog(CAST[id].name + ": " + finding);
        }
      }
      ag.cursor = (ag.cursor + 0.03) % 1;
      ag.scroll = (ag.scroll + 0.012) % 1;
      ag.articleScroll += reduced() ? 0 : 0.18;
      ag.typed = Math.min(5, ag.typed + 0.02);
      ag.vetTick = Math.min(7, ag.vetTick + 0.018);
      if (marketClosed() && !reduced()) ag.walk = (ag.walk + 0.01) % (Math.PI * 2);
      if (ag.speech && now > ag.speechUntil) ag.speechAlpha = Math.max(0, ag.speechAlpha - 0.04);
      else if (ag.speech) ag.speechAlpha = Math.min(1, ag.speechAlpha + 0.08);
      if (ag.speechAlpha <= 0 && now > ag.speechUntil) ag.speech = "";
    });
    if (elijah.until && now > elijah.until && elijah.state !== "LOCKED") elijah.state = "IDLE";
    if (tradeFx.until && now > tradeFx.until) tradeFx.mode = null;
    papers.forEach((p) => { p.t = Math.min(1, p.t + 0.018); });
    papers = papers.filter((p) => p.t < 1);
    confetti.forEach((c) => { c.y += c.vy; c.x += c.vx; c.life -= 1; });
    confetti = confetti.filter((c) => c.life > 0);
    watchTrades();
  }

  function watchTrades() {
    const decisions = latest.decisions || [];
    const rec = decisions[0];
    if (!rec || rec.id === lastDecisionId) return;
    lastDecisionId = rec.id;
    const exec = rec.execution || {};
    if (exec.executed) {
      triggerTradeFx("open");
      elijah.state = "LOCKED";
      spawnPaper("vet", "chief");
      pushLog("Tim: VET handed to Elijah · " + (rec.symbol || ""));
    }
  }

  function spawnPaper(fromId, toId) {
    if (reduced()) return;
    const a = desks[fromId];
    const b = desks[toId];
    papers.push({ t: 0, x1: a.x + a.w / 2, y1: a.y + 40, x2: b.x + b.w / 2, y2: b.y + 20 });
  }

  function triggerTradeFx(kind, win) {
    tradeFx.mode = kind;
    tradeFx.win = Boolean(win);
    tradeFx.until = performance.now() + (kind === "open" ? 2200 : 1800);
    if (kind === "close" && win) {
      elijah.state = "WIN";
      elijah.until = performance.now() + 1600;
      for (let i = 0; i < 40; i++) {
        confetti.push({
          x: desks.chief.x + 180 + Math.random() * 80,
          y: desks.chief.y,
          vx: Math.random() * 2 - 1,
          vy: Math.random() * 2 + 0.4,
          life: 50 + Math.random() * 20,
          color: i % 2 ? "#39ff88" : "#fff6c2",
        });
      }
    } else if (kind === "close") {
      elijah.state = "LOSS";
      elijah.until = performance.now() + 1400;
    }
    if (typeof window.playDeskSound === "function") window.playDeskSound(kind === "close" && win ? "win" : "ping");
  }
  window.floorTradeFx = triggerTradeFx;

  function skyPalette() {
    const h = etHour();
    if (h >= 7 && h < 17) return { sky: "#4aa3e0", sun: "#ffe08a", night: false, sunset: false };
    if (h >= 17 && h < 20) return { sky: "#d46a4a", sun: "#ffbf3c", night: false, sunset: true };
    return { sky: "#0b1530", sun: "#dce6ff", night: true, sunset: false };
  }

  function drawRoom() {
    const pal = skyPalette();
    fill(0, 0, W, H, "#0b1020");
    fill(0, 0, W, 250, pal.sky);
    for (let i = 0; i < 9; i++) {
      const x = 40 + i * 150;
      fill(x, 70, 70, 150, pal.night ? "#152038" : "#2a4a78");
      for (let wy = 80; wy < 200; wy += 16) {
        for (let wx = 8; wx < 60; wx += 14) {
          const lit = pal.night ? ((wx + wy + i) % 3 !== 0) : ((wx + i) % 4 === 0);
          fill(x + wx, wy, 8, 8, lit ? (pal.night ? "#ffe08a" : "#9ad7ff") : "#0d1a30");
        }
      }
    }
    fill(pal.sunset || pal.night ? 1180 : 180, 28, 28, 28, pal.sun);
    if (pal.night) {
      for (let i = 0; i < 18; i++) fill(30 + i * 70, 18 + (i % 3) * 8, 2, 2, "#fff");
    } else {
      fill(300, 36, 50, 12, "#f4f7ff");
      fill(520, 48, 70, 14, "#e8eefc");
    }
    fill(0, 248, W, 6, "#ff4fd8");
    fill(0, 254, W, 4, "#3df0ff");
    for (let y = 258; y < H; y += 18) {
      for (let x = 0; x < W; x += 18) {
        fill(x, y, 18, 18, ((x + y) / 18) % 2 === 0 ? "#3a2a4a" : "#433254");
      }
    }
    // rugs
    fill(60, 470, 360, 28, "#5a2a3a");
    fill(490, 470, 360, 28, "#2a3a5a");
    fill(930, 470, 460, 28, "#3a4a2a");
    fill(950, 820, 420, 36, "#6b3a22");
    // props
    fill(20, 270, 28, 70, "#4a5568");
    fill(24, 278, 20, 8, "#39ff88");
    fill(24, 292, 20, 8, "#ff4d6d");
    fill(24, 306, 20, 8, "#ffbf3c");
    fill(1380, 270, 36, 90, "#8aa0b8");
    fill(1388, 258, 20, 18, "#3df0ff");
    fill(40, 860, 26, 30, "#6b3f24");
    fill(32, 828, 42, 36, "#1f8a4c");
    fill(200, 860, 40, 28, "#2a3348");
    fill(208, 848, 10, 14, "#dce6ff");
    fill(250, 868, 8, 4, "rgba(255,255,255,0.35)");
    // whiteboard
    fill(40, 40, 240, 120, "#e8eefc");
    text("KEY LEVELS", 52, 58, "#1a1208", 11);
    const chart = live().chart || {};
    (chart.monitors || []).slice(0, 3).forEach((m, i) => {
      const lv = m.levels || m;
      text((m.symbol || "") + " S " + Number(lv.support || 0).toFixed(1) + " R " + Number(lv.resistance || 0).toFixed(1), 52, 78 + i * 18, "#1a1208", 10);
    });
    // clock + market sign + wall TV
    fill(1188, 36, 90, 90, "#1a2233");
    fill(1196, 44, 74, 74, "#0b1220");
    text(etNow().replace(" ET", ""), 1204, 86, "#9fffe0", 11);
    const sign = marketSign();
    fill(1040, 48, 130, 36, sign === "OPEN" ? "#0f3d28" : "#3d1520");
    text(sign, 1054, 72, sign === "OPEN" ? "#39ff88" : "#ffbf3c", 12);
    fill(300, 200, 280, 36, "#101826");
    const news = ((live().news || {}).headlines || [])[0];
    text(clipText((news && news.title) || "WALL TV · waiting on live headlines", 42), 308, 222, "#ffe7a8", 10);
  }

  function drawCandles(bars, x, y, w, h, opts) {
    opts = opts || {};
    fill(x, y, w, h, "#071018");
    if (!bars || !bars.length) {
      text("OFFLINE / STALE", x + 6, y + h / 2, "#ffbf3c", 9);
      return;
    }
    const view = opts.zoomRecent ? bars.slice(-Math.min(bars.length, opts.zoomRecent)) : bars;
    let minP = Math.min.apply(null, view.map((b) => Number(b.low)));
    let maxP = Math.max.apply(null, view.map((b) => Number(b.high)));
    const levels = opts.levels || {};
    ["support", "resistance", "vwap", "entry", "stop", "target"].forEach((k) => {
      if (levels[k]) { minP = Math.min(minP, Number(levels[k])); maxP = Math.max(maxP, Number(levels[k])); }
    });
    const span = Math.max(0.01, maxP - minP);
    const step = w / Math.max(view.length, 1);
    const yOf = (price) => y + 4 + (1 - (Number(price) - minP) / span) * (h - 8);
    view.forEach((b, i) => {
      const cx = x + i * step + step / 2;
      const up = Number(b.close) >= Number(b.open);
      ctx.strokeStyle = up ? "#39ff88" : "#ff4d6d";
      ctx.beginPath(); ctx.moveTo(cx, yOf(b.high)); ctx.lineTo(cx, yOf(b.low)); ctx.stroke();
      fill(cx - Math.max(1, step * 0.28), Math.min(yOf(b.open), yOf(b.close)), Math.max(2, step * 0.56), Math.max(1, Math.abs(yOf(b.close) - yOf(b.open))), up ? "#39ff88" : "#ff4d6d");
    });
    const line = (price, color) => {
      if (!price) return;
      ctx.strokeStyle = color; ctx.beginPath(); ctx.moveTo(x + 2, yOf(price)); ctx.lineTo(x + w - 2, yOf(price)); ctx.stroke();
    };
    line(levels.support, "#39ff88");
    line(levels.resistance, "#ff4d6d");
    line(levels.vwap, "#ffbf3c");
    if (opts.tradeLines) {
      line(levels.entry, "#3df0ff");
      line(levels.stop, "#ff4d6d");
      line(levels.target, "#39ff88");
    }
  }

  function drawGiantScreen() {
    const screen = screenState();
    const big = (screen.desks && screen.desks.big_screen) || {};
    const symbol = big.symbol || screen.active_symbol || "NVDA";
    const bars = big.bars || screen.active_bars || [];
    const price = Number(big.price || (bars.length ? bars[bars.length - 1].close : 0));
    const ticket = ((live().chief || {}).ticket) || {};
    fill(560, 28, 460, 190, "#0a0f18");
    fill(566, 34, 448, 178, "#05080f");
    text(symbol + " · GIANT WALL SCREEN", 576, 50, "#9fffe0", 12);
    const badge = big.source_badge || screen.source_label || (screen.real_data ? "LIVE" : "OFFLINE / STALE");
    text(badge, 860, 50, screen.real_data ? "#39ff88" : "#ffbf3c", 10);
    text(big.price_timestamp || screen.price_timestamp || etNow(), 576, 66, "#8ea0c4", 10);
    const levels = {
      entry: tradeFx.mode ? ticket.entry : 0,
      stop: tradeFx.mode ? ticket.stop : 0,
      target: tradeFx.mode ? ticket.target : 0,
    };
    drawCandles(bars, 574, 74, 360, 126, { levels: levels, tradeLines: Boolean(tradeFx.mode) });
    text(price ? price.toFixed(2) : "OFFLINE", 946, 140, screen.real_data ? "#ffbf3c" : "#ff4d6d", 14);
  }

  function drawMonitor(x, y, w, h, glow, active) {
    fill(x - 2, y - 2, w + 4, h + 4, "#1a2233");
    fill(x, y, w, h, active ? "#0b1a14" : "#071018");
    ctx.strokeStyle = active ? "#fff6c2" : (glow || "#3df0ff");
    ctx.lineWidth = active ? 2 : 1;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    ctx.lineWidth = 1;
    if (!reduced()) {
      ctx.globalAlpha = 0.08 + (Math.sin(performance.now() / 180) * 0.03);
      for (let yy = y; yy < y + h; yy += 3) fill(x, yy, w, 1, "#000");
      ctx.globalAlpha = 1;
    }
  }

  function drawCharacter(id, x, y, look) {
    const c = CAST[id];
    const ag = agents[id];
    const bob = reduced() ? 0 : Math.round(Math.sin(performance.now() / 220 + x) * 2);
    const idleWalk = marketClosed() && !reduced() ? Math.round(Math.sin(ag.walk) * 10) : 0;
    const hx = look * 4;
    fill(x + 18 + idleWalk, y + 46 + bob, 36, 34, c.shirt);
    fill(x + 22 + hx + idleWalk, y + 18 + bob, 28, 26, c.skin);
    fill(x + 20 + hx + idleWalk, y + 12 + bob, 32, 12, c.hair);
    if (c.cap) fill(x + 18 + hx + idleWalk, y + 10 + bob, 36, 8, "#1f8a4c");
    if (c.glasses) {
      fill(x + 26 + hx + idleWalk, y + 28 + bob, 8, 6, "#1a1a1a");
      fill(x + 38 + hx + idleWalk, y + 28 + bob, 8, 6, "#1a1a1a");
    } else {
      fill(x + 28 + hx + idleWalk, y + 28 + bob, 4, 4, "#1a1a1a");
      fill(x + 40 + hx + idleWalk, y + 28 + bob, 4, 4, "#1a1a1a");
    }
    if (c.headphones) {
      fill(x + 16 + idleWalk, y + 22 + bob, 6, 16, "#222");
      fill(x + 50 + idleWalk, y + 22 + bob, 6, 16, "#222");
    }
    const type = reduced() ? 0 : Math.round(Math.sin(performance.now() / 90) * 3);
    fill(x + 8 + idleWalk, y + 58 + bob, 12, 8, c.skin);
    fill(x + 52 + idleWalk, y + 58 + type + bob, 12, 8, c.skin);
    fill(x + 22 + idleWalk, y + 80, 10, 16, "#1b2233");
    fill(x + 40 + idleWalk, y + 80, 10, 16, "#1b2233");
    fill(x + 10 + idleWalk, y + 96, 52, 8, "#2a3348");
    fill(x - 4, y + 106, 90, 22, "#c9a227");
    text(c.name.toUpperCase(), x + 8, y + 122, "#1a1208", 14);
    if (hoverId === id) text(c.name + " · " + c.role, x - 4, y + 6, "#fff6c2", 12);
  }

  function drawElijah() {
    const spec = desks.chief;
    const now = performance.now();
    const stateName = elijah.state;
    fill(spec.x + 150, spec.y + 70, 150, 70, "#6b3a22");
    fill(spec.x + 160, spec.y + 62, 130, 12, "#8a4e2c");
    fill(spec.x + 300, spec.y + 40, 10, 50, "#c9a227");
    fill(spec.x + 286, spec.y + 32, 36, 12, "#ffe08a");
    fill(spec.x + 40, spec.y + 88, 28, 50, "#1f8a4c");
    fill(spec.x + 46, spec.y + 70, 16, 22, "#39c46a");
    const lean = stateName === "LOCKED" ? 8 : 0;
    const feetUp = stateName === "IDLE";
    fill(spec.x + 188, spec.y + 78, 70, 50, "#c45f1c");
    fill(spec.x + 198, spec.y + 58, 50, 24, "#e07a2f");
    const look = elijah.lookDesk === "news" || elijah.lookDesk === "size" ? -1 : elijah.lookDesk === "chart" ? 1 : 0;
    const bob = reduced() ? 0 : Math.round(Math.sin(now / 280) * 2);
    fill(spec.x + 206 + lean, spec.y + 70 + bob, 36, 32, "#1d2a4a");
    fill(spec.x + 210 + look * 4 + lean, spec.y + 42 + bob, 28, 26, "#e0b894");
    fill(spec.x + 208 + look * 4 + lean, spec.y + 36 + bob, 32, 12, "#2a1a10");
    fill(spec.x + 216 + look * 4 + lean, spec.y + 52 + bob, 4, 4, "#111");
    fill(spec.x + 228 + look * 4 + lean, spec.y + 52 + bob, 4, 4, "#111");
    if (feetUp) {
      fill(spec.x + 250, spec.y + 58, 36, 10, "#1b2233");
      fill(spec.x + 196, spec.y + 36, 10, 10, "#e0b894");
      fill(spec.x + 240, spec.y + 36, 10, 10, "#e0b894");
      if (!reduced() && Math.floor(now / 1800) % 4 === 0) fill(spec.x + 248, spec.y + 70, 10, 12, "#f4f0d8");
    } else if (stateName === "LOCKED") {
      fill(spec.x + 196, spec.y + 86, 12, 8, "#e0b894");
      fill(spec.x + 236, spec.y + 86 + Math.round(Math.sin(now / 80) * 3), 12, 8, "#e0b894");
      fill(spec.x + 214, spec.y + 18, 70, 16, "#fff6c2");
      text("LOCKED IN", spec.x + 220, spec.y + 30, "#1a1208", 10);
    } else if (stateName === "WIN") {
      fill(spec.x + 236, spec.y + 28, 12, 22, "#e0b894");
    } else if (stateName === "LOSS") {
      fill(spec.x + 206 + Math.round(Math.sin(now / 60) * 4), spec.y + 42, 28, 26, "#e0b894");
    }
    fill(spec.x + 168, spec.y + 132, 110, 20, "#c9a227");
    text("ELIJAH", spec.x + 190, spec.y + 146, "#1a1208", 13);
    if (hoverId === "chief") text("Elijah · CHIEF", spec.x + 170, spec.y + 20, "#fff6c2", 12);
  }

  function drawSpeech(id) {
    const ag = agents[id];
    if (!ag.speech || ag.speechAlpha <= 0) return;
    const spec = desks[id];
    const label = clipText(ag.speech, 28);
    ctx.globalAlpha = ag.speechAlpha;
    fill(spec.x + 40, spec.y - 28, Math.min(240, 16 + label.length * 6), 18, "#f4f0d8");
    text(label, spec.x + 46, spec.y - 15, "#1a1208", 10);
    ctx.globalAlpha = 1;
  }

  function drawDeskShell(id, drawMons) {
    const spec = desks[id];
    const ag = agents[id];
    drawMons();
    fill(spec.x + 8, spec.y + 118, spec.w - 24, 18, id === "chief" ? "#6b3a22" : "#6b3f24");
    if (id !== "chief") drawCharacter(id, spec.x + spec.w / 2 - 40, spec.y + 78, ag.monitor - 1);
    drawSpeech(id);
  }

  function drawNewsDesk() {
    const spec = desks.news;
    const ag = agents.news;
    const news = live().news || {};
    const headlines = news.headlines || [];
    const article = news.article || {};
    const sentiment = news.sentiment || [];
    const mons = [[spec.x, spec.y, 120, 86], [spec.x + 130, spec.y - 10, 140, 96], [spec.x + 280, spec.y, 120, 86]];
    drawDeskShell("news", () => {
      mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
      headlines.slice(0, 5).forEach((h, i) => text(clipText(h.title, 16), spec.x + 4, spec.y + 16 + i * 14, "#d7ffe8", 9));
      if (!headlines.length) text("FETCHING RSS", spec.x + 8, spec.y + 40, "#ffbf3c", 9);
      const body = String(article.body || article.title || "Opening live article…");
      (body.match(/.{1,18}/g) || []).slice(0, 6).forEach((ln, i) => text(ln, spec.x + 136, spec.y + 8 + i * 14, "#d7ffe8", 9));
      sentiment.slice(0, 4).forEach((row, i) => {
        text(row.symbol, spec.x + 286, spec.y + 18 + i * 16, "#b8ffd4", 9);
      });
    });
  }

  function drawSocialDesk() {
    const spec = desks.social;
    const ag = agents.social;
    const social = live().social || {};
    const posts = social.posts || [];
    const reddit = social.reddit || [];
    const mentions = social.mentions || [];
    const mons = [[spec.x, spec.y, 120, 86], [spec.x + 130, spec.y - 10, 140, 96], [spec.x + 280, spec.y, 120, 86]];
    drawDeskShell("social", () => {
      mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
      posts.slice(0, 4).forEach((p, i) => text(clipText((p.source_label || "") + " " + (p.text || ""), 16), spec.x + 4, spec.y + 16 + i * 16, "#ffe0b8", 8));
      if (!posts.length) text("Loading social…", spec.x + 6, spec.y + 40, "#ffbf3c", 9);
      reddit.slice(0, 4).forEach((r, i) => text(clipText((r.source_label || r.subreddit || "") + " " + r.title, 16), spec.x + 134, spec.y + 10 + i * 18, "#f4e4c8", 8));
      if (!reddit.length) text("Loading community…", spec.x + 134, spec.y + 40, "#ffbf3c", 9);
      const bars = (mentions[0] && mentions[0].bars) || mentions.map((m) => Number(m.count || 0));
      const maxV = Math.max.apply(null, (bars.length ? bars : [1]).concat([1]));
      (bars.length ? bars : [1, 1, 1, 1]).slice(-8).forEach((v, i) => {
        const bh = Math.max(4, (v / maxV) * 56);
        fill(spec.x + 286 + i * 12, spec.y + 74 - bh, 9, bh, "#ff9f43");
      });
    });
  }

  function chartMonitor(idx) {
    const chart = live().chart || {};
    const mons = chart.monitors || [];
    let mon = mons[idx] || {};
    if (idx === 2 && agents.chart.goldCycle && (chart.cycle || [])[0]) mon = chart.cycle[0];
    return mon;
  }

  function drawChartDesk() {
    const spec = desks.chart;
    const ag = agents.chart;
    const boxes = [[spec.x, spec.y, 150, 90], [spec.x + 160, spec.y - 10, 160, 100], [spec.x + 330, spec.y, 150, 90]];
    drawDeskShell("chart", () => {
      boxes.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
      boxes.forEach((m, i) => {
        const mon = chartMonitor(i);
        drawCandles(mon.bars || [], m[0] + 2, m[1] + 22, m[2] - 4, m[3] - 26, { levels: mon.levels || mon, zoomRecent: 28 });
        text(clipText((mon.label || mon.symbol || "CHART") + " " + (mon.price_timestamp || ""), 22), m[0] + 4, m[1] + 12, "#d7ffe8", 8);
        text(mon.last ? Number(mon.last).toFixed(2) : "OFFLINE", m[0] + 4, m[1] + m[3] - 6, mon.live === false ? "#ffbf3c" : "#fff6c2", 9);
      });
    });
  }

  function drawSizeDesk() {
    const spec = desks.size;
    const size = live().size || {};
    const steps = size.steps || [];
    const meter = size.risk_meter || {};
    drawDeskShell("size", () => {
      drawMonitor(spec.x, spec.y, 180, 96, spec.color, true);
      drawMonitor(spec.x + 190, spec.y - 8, 190, 104, spec.color, false);
      steps.slice(0, 6).forEach((st, i) => {
        text(st.label, spec.x + 8, spec.y + 16 + i * 13, "#9fe7ff", 9);
        text(clipText(st.value, 14), spec.x + 88, spec.y + 16 + i * 13, "#e8eefc", 9);
      });
      const val = Number(meter.value || 0);
      fill(spec.x + 204, spec.y + 28, 160, 14, "#1a2233");
      fill(spec.x + 204, spec.y + 28, Math.max(4, val / 100 * 160), 14, meter.color === "red" ? "#ff4d6d" : "#39ff88");
      text((meter.color || "green").toUpperCase() + " " + val.toFixed(0) + "%", spec.x + 204, spec.y + 62, "#e8eefc", 11);
    });
  }

  function drawVetDesk() {
    const spec = desks.vet;
    const vet = live().vet || {};
    drawDeskShell("vet", () => {
      drawMonitor(spec.x, spec.y, 230, 100, spec.color, true);
      drawMonitor(spec.x + 240, spec.y - 6, 150, 106, spec.color, false);
      (vet.items || []).slice(0, 6).forEach((it, i) => {
        const col = it.status === "pass" ? "#39ff88" : it.status === "fail" ? "#ff4d6d" : "#ffbf3c";
        text((it.status === "pass" ? "✓ " : "· ") + clipText(it.label, 24), spec.x + 6, spec.y + 16 + i * 13, col, 9);
      });
      text(vet.verdict || "PENDING", spec.x + 250, spec.y + 36, "#f0ddff", 14);
    });
  }

  function drawChiefDesk() {
    const spec = desks.chief;
    const chief = live().chief || {};
    const ticket = chief.ticket || {};
    const boxes = [[spec.x, spec.y - 4, 140, 86], [spec.x + 150, spec.y - 12, 150, 94], [spec.x + 310, spec.y - 4, 140, 86]];
    boxes.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, agents.chief.monitor === i));
    if (tradeFx.mode === "open") boxes.forEach((m) => { ctx.globalAlpha = 0.25; fill(m[0], m[1], m[2], m[3], "#fff6c2"); ctx.globalAlpha = 1; });
    text("ORDER TICKET", spec.x + 6, spec.y + 12, "#ffe7b0", 9);
    text((ticket.side || "—") + " " + (ticket.ticker || ""), spec.x + 6, spec.y + 28, "#fff6c2", 11);
    text((ticket.status || "") + " QTY " + (ticket.qty || 0), spec.x + 6, spec.y + 44, "#e8eefc", 9);
    text("IN " + Number(ticket.entry || 0).toFixed(2), spec.x + 6, spec.y + 58, "#9fffe0", 9);
    const pnl = chief.pnl || {};
    text("LIVE P&L", spec.x + 318, spec.y + 16, "#ffe7b0", 9);
    text("U " + Number(pnl.unrealized || 0).toFixed(2), spec.x + 318, spec.y + 36, "#39ff88", 11);
    text("EQ " + Number(pnl.equity || 0).toFixed(0), spec.x + 318, spec.y + 54, "#e8eefc", 10);
    drawElijah();
    drawSpeech("chief");
  }

  function drawPapers() {
    papers.forEach((p) => {
      const t = p.t;
      const x = p.x1 + (p.x2 - p.x1) * t;
      const y = p.y1 + (p.y2 - p.y1) * t - Math.sin(t * Math.PI) * 50;
      fill(x, y, 14, 10, "#f4f0d8");
      fill(x + 2, y + 3, 10, 1, "#1a1208");
    });
    confetti.forEach((c) => fill(c.x, c.y, 4, 4, c.color));
  }

  function hitTest(mx, my) {
    for (const id of DESK_ORDER) {
      const d = desks[id];
      if (mx >= d.x - 6 && mx <= d.x + d.w && my >= d.y - 36 && my <= d.y + 160) return id;
    }
    if (mx >= 560 && mx <= 1020 && my >= 28 && my <= 218) return "screen";
    if (mx >= 40 && mx <= 280 && my >= 40 && my <= 160) return "whiteboard";
    if (mx >= 1188 && mx <= 1278 && my >= 36 && my <= 126) return "clock";
    if (mx >= 1040 && mx <= 1170 && my >= 48 && my <= 84) return "sign";
    if (mx >= 20 && mx <= 48 && my >= 270 && my <= 340) return "rack";
    return null;
  }
  function canvasPoint(ev) {
    const rect = canvas.getBoundingClientRect();
    return { x: ((ev.clientX - rect.left) / rect.width) * W, y: ((ev.clientY - rect.top) / rect.height) * H };
  }
  function tooltipText(id) {
    if (CAST[id]) return CAST[id].name + " · " + CAST[id].role + " desk";
    if (id === "screen") return "Giant Wall Screen · live candles and trade levels";
    if (id === "whiteboard") return "Whiteboard · live BTC / QQQ / NVDA support and resistance";
    if (id === "clock") return "Wall clock · " + etNow();
    if (id === "sign") return "Market status · " + marketSign();
    if (id === "rack") return "Server rack · live feed health";
    return "";
  }

  function inspectScreen() {
    const screen = screenState();
    const data = ((screen.desks || {}).big_screen) || {};
    inspector.hidden = false;
    inspectorTitle.textContent = "GIANT WALL SCREEN";
    inspectorBody.innerHTML = `<p><strong>${data.symbol || screen.active_symbol || "NVDA"}</strong> · ${data.source_badge || screen.source_label || ""}</p>
      <p>Last $${Number(data.price || 0).toFixed(2)} · ${data.price_timestamp || ""}</p>`;
  }
  function closeInspector() { inspector.hidden = true; }
  function escapeHtml(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function renderZoom(id) {
    const data = live();
    const titles = {
      news: "CRAY · NEWS DESK · LIVE HEADLINES / ARTICLE / SENTIMENT",
      social: "ALEX · SOCIAL DESK · STOCKTWITS / COMMUNITY / MENTIONS",
      chart: "AJ · CHART DESK · BTC 1m / NQ 5m / GOLD 15m",
      size: "AIDEN · SIZE / RISK DESK · ATR CALCULATOR / RISK METER",
      vet: "TIM · VET DESK · LIVE TRADE-IDEA CHECKLIST",
      chief: "ELIJAH · CHIEF DESK · ORDER TICKET / POSITIONS / P&L",
    };
    if (id === "chart") {
      const labels = [0, 1, 2].map((i) => (chartMonitor(i).label || chartMonitor(i).symbol || "CHART"));
      titles.chart = "AJ · CHART DESK · " + labels.join(" / ");
    }
    zoomTitle.textContent = titles[id] || "LIVE DESK MONITORS";
    let html = "";
    if (id === "news") {
      const news = data.news || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · HEADLINE FEED · ${escapeHtml(news.source)}</h3><div class="zoom-scroll">`;
      (news.headlines || []).forEach((h) => {
        html += `<div class="headline-row"><strong>${escapeHtml(h.title)}</strong><div class="muted-line">${escapeHtml(h.source)} · ${escapeHtml(h.published || "")}</div></div>`;
      });
      html += `</div></section>`;
      const art = news.article || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · ARTICLE READER</h3><div class="zoom-scroll"><p><strong>${escapeHtml(art.title || "Waiting for article")}</strong></p><p>${escapeHtml(art.body || "")}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · SENTIMENT</h3><div class="zoom-scroll">`;
      (news.sentiment || []).forEach((row) => { html += `<div class="headline-row"><strong>${escapeHtml(row.symbol)}</strong> ${Number(row.score || 0)}</div>`; });
      html += `</div></section>`;
    } else if (id === "social") {
      const social = data.social || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · SOCIAL STREAM · ${escapeHtml(social.source)}</h3><div class="zoom-scroll">`;
      (social.posts || []).forEach((p) => {
        html += `<div class="post-row"><strong>@${escapeHtml(p.handle)}</strong><div>${escapeHtml(p.text)}</div><div class="muted-line">${escapeHtml(p.source_label || p.source)} · ${escapeHtml(p.created_at)}</div></div>`;
      });
      if (!(social.posts || []).length) html += `<p class="source-flag">Social stream ${escapeHtml(social.source || "pending")}.</p>`;
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 2 · COMMUNITY · ${escapeHtml(social.reddit_source)}</h3><div class="zoom-scroll">`;
      (social.reddit || []).forEach((r) => {
        html += `<div class="reddit-row"><span class="upvote-badge">▲ ${Number(r.upvotes || 0)}</span> ${escapeHtml(r.source_label || ("r/" + r.subreddit))}
          <div><strong>${escapeHtml(r.title)}</strong></div></div>`;
      });
      if (!(social.reddit || []).length) html += `<p class="source-flag">Community source ${escapeHtml(social.reddit_source || "pending")}.</p>`;
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 3 · MENTION VOLUME</h3><div class="zoom-scroll">`;
      (social.mentions || []).forEach((m) => {
        html += `<div class="headline-row"><strong>$${escapeHtml(m.symbol)}</strong> count ${Number(m.count || 0)} · spike ${Number(m.spike || 1).toFixed(2)}x</div>`;
      });
      html += `</div></section>`;
    } else if (id === "chart") {
      ["0", "1", "2"].forEach((idx) => {
        const mon = chartMonitor(Number(idx));
        html += `<section class="zoom-monitor"><h3>${escapeHtml(mon.label || mon.symbol || "CHART")} · ${escapeHtml(mon.source_badge || mon.source || "")}</h3>
          <canvas class="zoom-chart" data-idx="${idx}" width="400" height="240"></canvas>
          <div class="zoom-scroll"><p>Last ${mon.last ? Number(mon.last).toFixed(4) : "OFFLINE / STALE"} · ${escapeHtml(mon.price_timestamp || "")}</p>
          <p>Support ${Number((mon.levels || mon).support || 0).toFixed(4)} · Resistance ${Number((mon.levels || mon).resistance || 0).toFixed(4)}</p></div></section>`;
      });
    } else if (id === "size") {
      const size = data.size || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · LIVE CALCULATOR</h3><div class="zoom-scroll">`;
      (size.steps || []).forEach((st) => { html += `<div class="headline-row"><strong>${escapeHtml(st.label)}</strong> ${escapeHtml(st.value)}</div>`; });
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 2 · RISK METER</h3><div class="zoom-scroll"><p>${escapeHtml(((size.risk_meter || {}).color || "green").toUpperCase())}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · SIZE OUTPUT</h3><div class="zoom-scroll"><p>${escapeHtml(size.size_label || "")}</p></div></section>`;
    } else if (id === "vet") {
      const vet = data.vet || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · CHECKLIST</h3><div class="zoom-scroll">`;
      (vet.items || []).forEach((it) => { html += `<div class="check-row"><strong>${escapeHtml(it.label)}</strong><div>${escapeHtml(it.observed)}</div></div>`; });
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 2 · VERDICT</h3><div class="zoom-scroll"><p>${escapeHtml(vet.verdict || "")}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · INPUTS</h3><div class="zoom-scroll"><p>Pass ${vet.pass_count || 0}</p></div></section>`;
    } else if (id === "chief") {
      const chief = data.chief || {};
      const t = chief.ticket || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · ORDER TICKET</h3><div class="zoom-scroll"><p><strong>${escapeHtml(t.side)} ${escapeHtml(t.ticker)}</strong> · ${escapeHtml(t.status)}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · POSITIONS</h3><div class="zoom-scroll">`;
      (chief.positions || []).forEach((p) => { html += `<div class="pos-row"><strong>${escapeHtml(p.symbol)}</strong> ${escapeHtml(p.qty)}</div>`; });
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 3 · P&amp;L</h3><div class="zoom-scroll"><p>Equity $${Number((chief.pnl || {}).equity || 0).toLocaleString()}</p></div></section>`;
    }
    zoomBody.innerHTML = html;
    if (id === "chart") paintZoomCharts();
  }

  function paintZoomCharts() {
    zoomBody.querySelectorAll("canvas.zoom-chart").forEach((cv) => {
      const mon = chartMonitor(Number(cv.getAttribute("data-idx") || 0));
      const c = cv.getContext("2d");
      c.fillStyle = "#05080f";
      c.fillRect(0, 0, cv.width, cv.height);
      const bars = mon.bars || [];
      if (!bars.length) {
        c.fillStyle = "#ffbf3c";
        c.fillText("OFFLINE / STALE", 12, 24);
        return;
      }
      const view = bars.slice(-36);
      let minP = Math.min.apply(null, view.map((b) => Number(b.low)));
      let maxP = Math.max.apply(null, view.map((b) => Number(b.high)));
      const span = Math.max(0.01, maxP - minP);
      const yOf = (p) => 8 + (1 - (Number(p) - minP) / span) * (cv.height - 16);
      const step = cv.width / view.length;
      view.forEach((b, i) => {
        const cx = i * step + step / 2;
        c.strokeStyle = Number(b.close) >= Number(b.open) ? "#39ff88" : "#ff4d6d";
        c.beginPath(); c.moveTo(cx, yOf(b.high)); c.lineTo(cx, yOf(b.low)); c.stroke();
      });
    });
  }

  function openZoom(id) {
    zoomDesk = id;
    zoomRoot.hidden = false;
    renderZoom(id);
  }
  function closeZoom() { zoomDesk = null; zoomRoot.hidden = true; }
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
    box.innerHTML = DESK_ORDER.map((id) => `<button type="button" data-desk="${id}">${CAST[id].name} · ${CAST[id].role}</button>`).join("");
    box.querySelectorAll("button").forEach((btn) => btn.addEventListener("click", () => openZoom(btn.getAttribute("data-desk"))));
  }

  function frame(now) {
    latest = window.deskState || latest;
    ctx.imageSmoothingEnabled = false;
    stepAgents(now);
    if (tradeFx.mode === "open") { ctx.globalAlpha = 0.92; }
    drawRoom();
    drawGiantScreen();
    drawNewsDesk();
    drawSocialDesk();
    drawChartDesk();
    drawSizeDesk();
    drawVetDesk();
    drawChiefDesk();
    drawPapers();
    ctx.globalAlpha = 1;
    if (tradeFx.mode === "close" && !tradeFx.win) {
      ctx.globalAlpha = 0.18;
      fill(0, 0, W, H, "#ff4d6d");
      ctx.globalAlpha = 1;
    }
    if (tradeFx.mode === "open") {
      const spin = reduced() ? 0 : (now / 80) % 20;
      fill(1400, 40 + spin, 16, 16, "#ff4d6d");
    }
    if (zoomDesk && !zoomRoot.hidden && Math.floor(now / 1000) !== Math.floor((now - 16) / 1000)) renderZoom(zoomDesk);
    requestAnimationFrame(frame);
  }

  canvas.addEventListener("mousemove", (ev) => {
    const p = canvasPoint(ev);
    hoverId = hitTest(p.x, p.y);
    if (!tooltip) return;
    const label = tooltipText(hoverId);
    if (!label) { tooltip.hidden = true; return; }
    tooltip.hidden = false;
    tooltip.textContent = label;
    tooltip.style.left = ev.clientX + 12 + "px";
    tooltip.style.top = ev.clientY + 12 + "px";
  });
  canvas.addEventListener("mouseleave", () => { hoverId = null; if (tooltip) tooltip.hidden = true; });
  canvas.addEventListener("click", (ev) => {
    const id = hitTest(canvasPoint(ev).x, canvasPoint(ev).y);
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
    triggerTradeFx("open");
    spawnPaper("chart", "vet");
    setTimeout(() => spawnPaper("vet", "chief"), 700);
    openZoom("chief");
  });
  const fxBtn = document.getElementById("test-trade-fx-btn");
  if (fxBtn) fxBtn.addEventListener("click", () => {
    triggerTradeFx("open");
    setTimeout(() => triggerTradeFx("close", true), 900);
  });

  window.floorOnState = function (st) {
    latest = st || latest;
    renderMobileLabels();
    if (zoomDesk && !zoomRoot.hidden) renderZoom(zoomDesk);
  };
  window.floorOnPipeline = function () { spawnPaper("news", "vet"); };
  window.floorInspect = inspect;
  window.floorOpenZoom = openZoom;
  requestAnimationFrame(frame);
})();
