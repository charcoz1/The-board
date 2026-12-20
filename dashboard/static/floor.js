/* Cyber-pixel 6-bot command room: SCOUT/NEWS/SENTIMENT/CHARTS/RISK/DECISION */

(function () {
  const canvas = document.getElementById("floor-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;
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

  const OUT = "#050a14";
  const PAL = {
    abyss: "#050a14",
    navy: "#091222",
    slate: "#0e1a30",
    steel: "#14233d",
    line: "#1d3252",
    green: "#18f27a",
    green2: "#00d96b",
    red: "#ff3b5c",
    cyan: "#22d3ee",
    amber: "#ff9f1c",
    gold: "#facc15",
    purple: "#c04bff",
  };
  const DESK_ORDER = ["size", "news", "social", "chart", "vet", "chief"];
  const CAST = {
    size: { name: "Aiden", role: "SIZE", neon: "SCOUT", num: "01", color: "#ffd43b", plate: "SCOUT" },
    news: { name: "Cray", role: "NEWS", neon: "NEWS", num: "02", color: "#ff4d5a", plate: "NEWS" },
    social: { name: "Alex", role: "SOCIAL", neon: "SENTIMENT", num: "03", color: "#c04bff", plate: "SENTIMENT", headphones: true },
    chart: { name: "AJ", role: "CHART", neon: "CHARTS", num: "04", color: "#2b9cff", plate: "CHARTS" },
    vet: { name: "Tim", role: "VET", neon: "RISK", num: "05", color: "#22e57b", plate: "RISK" },
    chief: { name: "Elijah", role: "CHIEF", neon: "DECISION", num: "06", color: "#ff8c24", plate: "DECISION", armor: true },
  };
  const desks = {
    size: { x: 78, y: 378, w: 390, h: 196, role: "SIZE", color: "#ffd43b", monitors: 3, pace: 4400, seatX: 230, seatY: 386 },
    news: { x: 500, y: 378, w: 390, h: 196, role: "NEWS", color: "#ff4d5a", monitors: 3, pace: 3700, seatX: 652, seatY: 386 },
    social: { x: 922, y: 378, w: 390, h: 196, role: "SOCIAL", color: "#c04bff", monitors: 3, pace: 2900, seatX: 1074, seatY: 386 },
    chart: { x: 78, y: 598, w: 390, h: 196, role: "CHART", color: "#2b9cff", monitors: 3, pace: 5300, seatX: 230, seatY: 606 },
    vet: { x: 500, y: 598, w: 390, h: 196, role: "VET", color: "#22e57b", monitors: 3, pace: 6100, seatX: 652, seatY: 606 },
    chief: { x: 922, y: 598, w: 400, h: 204, role: "CHIEF", color: "#ff8c24", monitors: 3, pace: 4900, seatX: 1078, seatY: 606 },
  };
  const MEETING = { x: 470, y: 812, w: 500, h: 80 };
  const MEETING_SEATS = {
    size: { x: 500, y: 840 },
    news: { x: 560, y: 840 },
    social: { x: 620, y: 840 },
    chart: { x: 680, y: 840 },
    vet: { x: 740, y: 840 },
    chief: { x: 800, y: 840 },
  };
  const WALL_H = 268;
  const GIANT = { x: 236, y: 16, w: 968, h: 240 };
  const SKYLINE = [{ x: 4, w: 28, h: 62 }];

  let latest = window.deskState || {};
  let papers = [];
  let confetti = [];
  let zoomDesk = null;
  let hoverId = null;
  let tradeFx = { mode: null, until: 0, win: false };
  let elijah = { state: "IDLE", lookDesk: "chief", until: 0 };
  let lastDecisionId = null;
  let lastClosed = -1;
  let meeting = { active: false, phase: "idle", started: 0, speaker: 0, nextSpeak: 0, trigger: "" };
  let nextMeetingAt = performance.now() + 60 * 60 * 1000;
  let play = { kind: null, from: null, to: null, t: 0, until: 0, nextAt: performance.now() + 14000 };
  let runJob = null;
  let chartTf = "5m";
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
      typed: 0,
      vetTick: 0,
      goldCycle: 0,
      lastFinding: "",
      mode: "sit",
      x: desks[id].seatX,
      y: desks[id].seatY,
      path: [],
      pathI: 0,
      frame: 0,
      bob: 0,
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
    ctx.font = (size || 10) + "px monospace";
    ctx.fillText(String(str), px(x), px(y));
  }
  function live() { return (latest && latest.live_desks) || {}; }
  function screenState() { return (latest && latest.market_screen) || {}; }
  function cognition() { return (live().cognition || latest.cognition || {}); }
  function clipText(str, n) {
    const s = String(str || "");
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  }
  function jitter(base) { return base + (Math.random() * 0.46 - 0.18) * base; }
  function lockedSerious() {
    const open = ((latest.account || {}).open_positions || []).length;
    return Boolean(tradeFx.mode === "open" || elijah.state === "LOCKED" || open > 0);
  }

  function makeSheet(w, h) {
    const c = document.createElement("canvas");
    c.width = w;
    c.height = h;
    const g = c.getContext("2d");
    g.imageSmoothingEnabled = false;
    return { c, g };
  }
  function plot(g, x, y, color) {
    g.fillStyle = color;
    g.fillRect(x | 0, y | 0, 1, 1);
  }
  function rect(g, x, y, w, h, color) {
    g.fillStyle = color;
    g.fillRect(x | 0, y | 0, w | 0, h | 0);
  }
  function outlineRect(g, x, y, w, h, fillColor) {
    rect(g, x, y, w, h, OUT);
    rect(g, x + 1, y + 1, w - 2, h - 2, fillColor);
  }

  function bakeBlob(id) {
    const spec = CAST[id];
    const { c, g } = makeSheet(32, 34);
    const body = spec.color;
    const hi = "#ffffff";
    const sh = "#050a14";
    outlineRect(g, 6, 3, 20, 20, body);
    rect(g, 8, 4, 16, 3, hi);
    rect(g, 8, 18, 16, 4, sh);
    rect(g, 11, 9, 3, 7, OUT);
    rect(g, 18, 9, 3, 7, OUT);
    outlineRect(g, 2, 18, 5, 6, body);
    outlineRect(g, 25, 18, 5, 6, body);
    outlineRect(g, 10, 23, 5, 7, "#1d3252");
    outlineRect(g, 17, 23, 5, 7, "#1d3252");
    if (spec.headphones) {
      outlineRect(g, 3, 9, 4, 10, "#14233d");
      outlineRect(g, 25, 9, 4, 10, "#14233d");
      rect(g, 7, 6, 18, 3, "#22d3ee");
    }
    if (spec.armor) {
      rect(g, 8, 16, 16, 3, "#ff9f1c");
      outlineRect(g, 13, 0, 6, 4, "#facc15");
      rect(g, 10, 8, 12, 2, "#14233d");
    }
    return c;
  }
  function bakeChair() {
    const { c, g } = makeSheet(28, 30);
    outlineRect(g, 6, 1, 16, 12, "#14233d");
    rect(g, 8, 3, 12, 2, "#1d3252");
    outlineRect(g, 4, 13, 20, 7, "#0e1a30");
    rect(g, 13, 20, 3, 6, "#1d3252");
    outlineRect(g, 8, 26, 12, 3, "#14233d");
    return c;
  }
  function bakeDesk() {
    const { c, g } = makeSheet(84, 22);
    outlineRect(g, 0, 0, 84, 8, "#0e1a30");
    rect(g, 2, 2, 80, 2, "#1d3252");
    outlineRect(g, 6, 8, 6, 12, "#14233d");
    outlineRect(g, 72, 8, 6, 12, "#14233d");
    outlineRect(g, 20, 3, 18, 4, "#091222");
    outlineRect(g, 44, 2, 8, 5, "#14233d");
    outlineRect(g, 56, 2, 6, 5, "#ff9f1c");
    return c;
  }
  function bakeMonitor() {
    const { c, g } = makeSheet(28, 24);
    outlineRect(g, 1, 0, 26, 16, "#14233d");
    rect(g, 3, 2, 22, 12, "#050a14");
    rect(g, 12, 16, 4, 4, "#1d3252");
    outlineRect(g, 8, 20, 12, 3, "#14233d");
    return c;
  }
  function bakePlant() {
    const { c, g } = makeSheet(16, 22);
    outlineRect(g, 3, 14, 10, 7, "#14233d");
    rect(g, 5, 16, 6, 2, "#1d3252");
    rect(g, 7, 4, 2, 11, "#00d96b");
    rect(g, 2, 6, 5, 4, "#18f27a");
    rect(g, 9, 5, 5, 4, "#22e57b");
    rect(g, 5, 2, 6, 3, "#7dffb0");
    rect(g, 3, 10, 4, 3, "#00d96b");
    return c;
  }
  function bakeShiba() {
    const { c, g } = makeSheet(18, 16);
    outlineRect(g, 3, 5, 12, 9, "#e09a4a");
    rect(g, 4, 2, 4, 4, "#e09a4a");
    rect(g, 10, 2, 4, 4, "#e09a4a");
    rect(g, 5, 8, 8, 5, "#f4e4c8");
    plot(g, 7, 8, OUT);
    plot(g, 11, 8, OUT);
    rect(g, 8, 11, 2, 1, "#ff4d5a");
    rect(g, 6, 13, 6, 1, "#ffffff");
    return c;
  }
  function bakeSofa() {
    const { c, g } = makeSheet(88, 30);
    outlineRect(g, 2, 8, 84, 18, "#10141c");
    outlineRect(g, 2, 2, 12, 22, "#0b0e14");
    outlineRect(g, 74, 2, 12, 22, "#0b0e14");
    rect(g, 16, 10, 16, 10, "#1a2230");
    rect(g, 36, 10, 16, 10, "#1a2230");
    rect(g, 56, 10, 16, 10, "#1a2230");
    rect(g, 16, 10, 16, 2, "#2a3548");
    rect(g, 36, 10, 16, 2, "#2a3548");
    rect(g, 56, 10, 16, 2, "#2a3548");
    return c;
  }

  const SPRITES = { chars: {} };
  function bootSprites() {
    SPRITES.chair = bakeChair();
    SPRITES.desk = bakeDesk();
    SPRITES.monitor = bakeMonitor();
    SPRITES.plant = bakePlant();
    SPRITES.shiba = bakeShiba();
    SPRITES.sofa = bakeSofa();
    DESK_ORDER.forEach((id) => {
      SPRITES.chars[id] = { sit: bakeBlob(id), stand: bakeBlob(id), walk0: bakeBlob(id), walk1: bakeBlob(id) };
    });
  }
  bootSprites();

  function blit(sprite, x, y, scale) {
    const s = scale || 3;
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(sprite, px(x), px(y), sprite.width * s, sprite.height * s);
  }

  function etHour() {
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "numeric", hour12: false }).formatToParts(new Date());
    return Number((parts.find((p) => p.type === "hour") || {}).value || 12);
  }
  function etMinute() {
    const parts = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", minute: "2-digit" }).formatToParts(new Date());
    return String((parts.find((p) => p.type === "minute") || {}).value || "00").padStart(2, "0");
  }
  function etNow() {
    try {
      return new Date().toLocaleString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit", second: "2-digit" }) + " ET";
    } catch (e) {
      return new Date().toISOString().slice(11, 19) + " UTC";
    }
  }
  function marketSign() {
    const session = ((latest.account || {}).market_session || "").toUpperCase();
    if (session.includes("PRE")) return "PRE-MARKET";
    if (session.includes("AFTER") || session.includes("POST")) return "AFTER HOURS";
    if (session === "CLOSED" || session === "STANDBY") return "CLOSED";
    if (session.includes("OPEN") || session.includes("DEMO")) return "OPEN";
    if ((latest.account || {}).market_open) return "OPEN";
    const h = etHour();
    if (h >= 4 && h < 10) return "PRE-MARKET";
    if (h >= 10 && h < 16) return "OPEN";
    if (h >= 16 && h < 20) return "AFTER HOURS";
    return "CLOSED";
  }
  function sessionHub() {
    const feat = cognition().features || {};
    if (feat.session) return feat.session;
    const h = etHour();
    if (h >= 19 || h < 3) return "Asia";
    if (h >= 3 && h < 9) return "London";
    return "NY";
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
      return (m.symbol || "BTC-USD") + " " + Number(m.last).toFixed(2);
    }
    if (id === "size") return (data.size && data.size.size_label) ? ("Size: " + data.size.size_label) : "";
    if (id === "vet") return (data.vet && data.vet.summary) || "";
    if (id === "chief") {
      const banner = (data.chief || {}).similar_trades_banner;
      if (banner) return clipText(banner, 28);
      const t = (data.chief || {}).ticket || {};
      if (t.status === "CLOSED · IDLE" || t.side === "IDLE") return "CLOSED · IDLE";
      if (t.ticker) return (t.side || t.status || "TICKET") + " " + t.ticker;
    }
    return "";
  }

  function meetingSpeech(id) {
    const data = live();
    if (id === "news") {
      const h = ((data.news || {}).headlines || [])[0];
      return h ? ("Headline: " + clipText(h.title, 42)) : "Waiting on live headlines";
    }
    if (id === "social") {
      const m = ((data.social || {}).mentions || [])[0];
      return m && m.symbol ? ("$" + m.symbol + " chatter " + Number(m.spike || 1).toFixed(1) + "x") : "Social tape quiet";
    }
    if (id === "chart") {
      const m = (((data.chart || {}).monitors || [])[0]) || {};
      const lv = m.levels || m;
      return (m.symbol || "BTC") + " S " + Number(lv.support || 0).toFixed(1) + " R " + Number(lv.resistance || 0).toFixed(1);
    }
    if (id === "size") {
      const meter = ((data.size || {}).risk_meter) || {};
      return "Risk used " + Number(meter.value || 0).toFixed(0) + "% · 1% rail";
    }
    if (id === "vet") return (data.vet && (data.vet.summary || data.vet.verdict)) || "Vet checklist pending";
    const t = ((data.chief || {}).ticket) || {};
    if (t.status === "CLOSED · IDLE" || t.side === "IDLE") return "CLOSED · IDLE";
    return "Last " + (t.status || "IDLE") + " " + (t.ticker || "");
  }

  function pushLog(line, bottom) {
    if (typeof window.pushActivity === "function") window.pushActivity(line, bottom ? { bottom: true } : undefined);
  }

  function snapHome(id) {
    const ag = agents[id];
    ag.mode = "sit";
    ag.x = desks[id].seatX;
    ag.y = desks[id].seatY;
    ag.path = [];
  }
  function everyoneHome() { DESK_ORDER.forEach(snapHome); }

  function startMeeting(trigger) {
    if (meeting.active) return;
    meeting = { active: true, phase: "talk", started: performance.now(), speaker: 0, nextSpeak: performance.now() + 400, trigger: trigger || "manual", pipelineAtStart: ((latest.active_pipeline || {}).stage || "IDLE") };
    pushLog("Team meeting called (" + meeting.trigger + ")");
  }
  function endMeeting() {
    if (!meeting.active) return;
    const speeches = {};
    DESK_ORDER.forEach((id) => { speeches[CAST[id].name] = meetingSpeech(id); });
    fetch("/api/meetings/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ trigger: meeting.trigger, speeches: speeches }),
    }).then((r) => r.json()).then((note) => {
      const pending = (note.pending_proposals || []).length;
      pushLog("Meeting Note · desk recap · pending proposals " + pending + " (never auto-applied)", true);
    }).catch(() => {
      pushLog("Meeting Note · desk recap · proposals still require Eli approval", true);
    });
    meeting.active = false;
    meeting.phase = "idle";
    nextMeetingAt = performance.now() + 60 * 60 * 1000;
    everyoneHome();
  }
  function interruptMeeting(reasonId) {
    if (!meeting.active) return;
    meeting.active = false;
    meeting.phase = "idle";
    everyoneHome();
    pushLog((CAST[reasonId] ? CAST[reasonId].name : "Desk") + " returned — live setup");
  }
  function startPaperRun(id) {
    if (id === "chief" || reduced() || lockedSerious() || meeting.active) return;
    elijah.state = "SETUP";
    elijah.lookDesk = id;
    elijah.until = performance.now() + 2600;
  }

  function stepAgents(now) {
    DESK_ORDER.forEach((id) => {
      const ag = agents[id];
      const spec = desks[id];
      if (now >= ag.nextAt) {
        ag.monitor = (ag.monitor + 1) % spec.monitors;
        ag.nextAt = now + jitter(spec.pace);
        if (id === "chart") ag.goldCycle = (ag.goldCycle + 1) % 2;
        const finding = findingFor(id);
        if (finding && finding !== ag.lastFinding) {
          ag.speech = finding;
          ag.speechUntil = now + 2800;
          ag.lastFinding = finding;
          if (id !== "chief") {
            elijah.state = lockedSerious() ? "LOCKED" : "SETUP";
            elijah.lookDesk = id;
            elijah.until = now + 2600;
          }
          pushLog(CAST[id].name + ": " + finding);
        }
      }
      ag.bob = reduced() ? 0 : Math.round(Math.sin(now / 280 + spec.pace) * 2);
      if (ag.speech && now > ag.speechUntil) ag.speechAlpha = Math.max(0, ag.speechAlpha - 0.04);
      else if (ag.speech) ag.speechAlpha = Math.min(1, ag.speechAlpha + 0.08);
      if (ag.speechAlpha <= 0 && now > ag.speechUntil) ag.speech = "";
    });
    if (elijah.until && now > elijah.until && elijah.state !== "LOCKED") elijah.state = "IDLE";
    if (tradeFx.until && now > tradeFx.until) tradeFx.mode = null;
    if (!meeting.active && now >= nextMeetingAt) startMeeting("hourly");
    if (meeting.active && meeting.phase === "talk") {
      if (now >= meeting.nextSpeak) {
        const id = DESK_ORDER[meeting.speaker % DESK_ORDER.length];
        agents[id].speech = meetingSpeech(id);
        agents[id].speechUntil = now + 2400;
        meeting.speaker += 1;
        meeting.nextSpeak = now + 2200;
        if (meeting.speaker >= DESK_ORDER.length) {
          meeting.phase = "wrap";
          meeting.nextSpeak = now + 1800;
        }
      }
    }
    if (meeting.active && meeting.phase === "wrap" && now >= meeting.nextSpeak) endMeeting();
    watchTrades();
  }

  function watchTrades() {
    const decisions = latest.decisions || [];
    const rec = decisions[0];
    if (rec && rec.id !== lastDecisionId) {
      lastDecisionId = rec.id;
      const exec = rec.execution || {};
      if (exec.executed) {
        triggerTradeFx("open");
        elijah.state = "LOCKED";
        if (meeting.active) interruptMeeting("vet");
        pushLog("Tim: VET handed to Elijah · " + (rec.symbol || ""));
      }
    }
    const closed = Number((latest.learning_summary || {}).closed_trades || 0);
    if (lastClosed >= 0 && closed > lastClosed) {
      triggerTradeFx("close", true);
      startMeeting("closed-trade");
    }
    lastClosed = closed;
  }

  function triggerTradeFx(kind, win) {
    tradeFx.mode = kind;
    tradeFx.win = Boolean(win);
    tradeFx.until = performance.now() + (kind === "open" ? 2200 : 1800);
    if (kind === "open") elijah.state = "LOCKED";
    if (kind === "close" && win) {
      elijah.state = "WIN";
      elijah.until = performance.now() + 1600;
    } else if (kind === "close") {
      elijah.state = "LOSS";
      elijah.until = performance.now() + 1400;
    }
    if (typeof window.playDeskSound === "function") window.playDeskSound(kind === "close" && win ? "win" : "ping");
  }
  window.floorTradeFx = triggerTradeFx;
  window.floorCallMeeting = function () { startMeeting("demo"); };

  function drawSkyline() {
    /* KEY LEVELS live on the giant wall; skyline helper retained for pixel office tests. */
    return SKYLINE.length;
  }

  function drawServerRack(x, y, h, now, w) {
    w = w || 52;
    fill(x, y, w, h, PAL.steel);
    fill(x + 2, y + 2, w - 4, h - 4, PAL.navy);
    for (let row = 10; row < h - 12; row += 14) {
      fill(x + 6, y + row, w - 12, 8, PAL.slate);
      for (let i = 0; i < 5; i++) {
        const on = reduced() ? i % 2 === 0 : ((Math.floor(now / 240) + i + row) % 3 !== 0);
        fill(x + 8 + i * 6, y + row + 2, 3, 3, on ? (i % 2 ? PAL.cyan : PAL.green) : "#102033");
      }
    }
  }

  const WORLD_LAND = [
    "00000000000000000000000000000000",
    "00001111000000000000000011110000",
    "00011111100000001100001111111000",
    "00001111110000111110011111111100",
    "00000111111001111111111111111000",
    "00000011100000111110111111110000",
    "00000011000000011100001111100000",
    "00000001000000011000000111000000",
    "00000000000000010000000010000000",
    "00000000000000000000000000000000",
  ];
  function landAt(c, r) {
    const row = WORLD_LAND[r] || "";
    return row.charAt(c) === "1";
  }
  function drawWorldMini(x, y, w, h, pins) {
    fill(x, y, w, h, "#071018");
    fill(x, y, w, 2, "#263f66");
    const cols = 32;
    const rows = 10;
    const cw = Math.max(2, Math.floor((w - 8) / cols));
    const rh = Math.max(2, Math.floor((h - 10) / rows));
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        if (!landAt(c, r)) continue;
        fill(x + 4 + c * cw, y + 6 + r * rh, Math.max(2, cw - 1), Math.max(2, rh - 1), pins ? PAL.red : PAL.green);
      }
    }
    const hub = sessionHub();
    const hx = hub === "Asia" ? x + w - 28 : hub === "London" ? x + Math.floor(w / 2) : x + 18;
    fill(hx, y + Math.floor(h / 2), 6, 6, PAL.cyan);
  }

  function drawRoom(now) {
    fill(0, 0, W, H, "#050a14");
    fill(0, 0, W, 28, "#0a1424");
    for (let i = 0; i < 4; i++) {
      const lx = 250 + i * 240;
      fill(lx, 6, 150, 10, "#e8fbff");
      fill(lx + 10, 16, 130, 5, "#22d3ee");
    }
    for (let y = 28; y < WALL_H; y++) {
      const inset = Math.floor((y - 28) * 0.18);
      fill(0, y, 150 - inset, 1, y % 2 ? "#0c1830" : "#10203a");
      fill(W - (150 - inset), y, 150 - inset, 1, y % 2 ? "#0c1830" : "#10203a");
    }
    fill(150, 28, W - 300, WALL_H - 28, "#091222");
    drawServerRack(8, 36, 220, now, 40);
    drawServerRack(W - 48, 36, 196, now, 40);
    fill(64, 34, 62, 58, "#0e1a30");
    fill(68, 38, 54, 50, "#091222");
    text("↗", 84, 72, "#ffffff", 22);
    fill(64, 108, 62, 46, "#14233d");
    blit(SPRITES.shiba, 70, 112, 2);
    fill(100, 118, 20, 14, "#050a14");
    fill(102, 120, 16, 8, "#18f27a");
    blit(SPRITES.plant, 78, 164, 2);
    fill(W - 176, 36, 108, 46, "#152540");
    fill(W - 170, 42, 96, 34, "#050a14");
    text(String(etHour()).padStart(2, "0") + ":" + etMinute(), W - 160, 66, PAL.green, 18);
    text("ET", W - 100, 66, PAL.cyan, 11);
    fill(W - 176, 92, 108, 88, "#152540");
    drawWorldMini(W - 170, 98, 96, 76, false);
    blit(SPRITES.plant, W - 40, 236, 2);
    fill(0, WALL_H, W, 6, "#1d3252");
    fill(0, WALL_H + 6, W, H - WALL_H - 6, "#07101f");
    for (let row = 0; row < 22; row++) {
      const y = WALL_H + 8 + row * 28;
      const inset = Math.max(0, 80 - row * 4);
      fill(inset, y, W - inset * 2, 1, "#1d3252");
    }
    DESK_ORDER.forEach((id) => {
      const d = desks[id];
      fill(d.x + 20, d.y + 70, d.w - 40, 18, "rgba(34,211,238,0.08)");
    });
    fill(GIANT.x + 40, WALL_H + 8, GIANT.w - 80, 16, "rgba(34,211,238,0.10)");
    blit(SPRITES.sofa, 576, 792, 3);
    fill(656, 832, 120, 28, "#0e1a30");
    fill(664, 838, 104, 16, "#050a14");
    text("↗", 706, 851, PAL.green, 12);
    blit(SPRITES.plant, 492, 804, 3);
    blit(SPRITES.plant, 888, 804, 3);
    if (meeting.active) {
      fill(668, 772, 104, 16, "#0e1a30");
      text("MEETING", 686, 784, PAL.amber, 10);
    }
  }

  function drawCandles(bars, x, y, w, h, opts) {
    opts = opts || {};
    fill(x, y, w, h, "#050a14");
    for (let gx = 0; gx < w; gx += 16) fill(x + gx, y, 1, h, "#102033");
    for (let gy = 0; gy < h; gy += 16) fill(x, y + gy, w, 1, "#102033");
    bars = (bars || []).filter((b) => Number(b.high) > 0 && Number(b.low) > 0 && Number(b.close) > 0);
    if (!bars.length) {
      text("OFFLINE / STALE", x + 6, y + h / 2, PAL.amber, 9);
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
    const volH = opts.volume ? 18 : 0;
    const plotH = h - volH;
    const step = w / Math.max(view.length, 1);
    const yOf = (price) => y + 4 + (1 - (Number(price) - minP) / span) * (plotH - 8);
    let maxV = 1;
    view.forEach((b) => { maxV = Math.max(maxV, Number(b.volume || 0)); });
    view.forEach((b, i) => {
      const cx = x + i * step + step / 2;
      const up = Number(b.close) >= Number(b.open);
      fill(cx, yOf(b.high), 1, Math.max(1, yOf(b.low) - yOf(b.high)), up ? PAL.green : PAL.red);
      fill(cx - Math.max(2, step * 0.32), Math.min(yOf(b.open), yOf(b.close)), Math.max(3, step * 0.64), Math.max(2, Math.abs(yOf(b.close) - yOf(b.open))), up ? PAL.green : PAL.red);
      if (opts.volume) {
        const bh = Math.max(1, (Number(b.volume || 0) / maxV) * (volH - 2));
        fill(cx - 1, y + h - bh, 3, bh, up ? PAL.green2 : PAL.red);
      }
    });
    const dash = (price, color) => {
      if (!price) return;
      const yy = yOf(price);
      for (let dx = 2; dx < w - 2; dx += 6) fill(x + dx, yy, 3, 1, color);
    };
    dash(levels.support, PAL.green);
    dash(levels.resistance, PAL.red);
    dash(levels.vwap, PAL.amber);
    dash(levels.entry, PAL.cyan);
    dash(levels.stop, PAL.red);
    dash(levels.target, PAL.gold);
    if (opts.axis) {
      text(maxP.toFixed(2), x + w - 46, y + 12, PAL.muted || "#8ea0c4", 9);
      text(minP.toFixed(2), x + w - 46, y + plotH - 4, "#8ea0c4", 9);
    }
  }

  function sparkline(values, x, y, w, h, color) {
    fill(x, y, w, h, PAL.abyss);
    if (!values || values.length < 2) return;
    const min = Math.min.apply(null, values);
    const max = Math.max.apply(null, values);
    const span = Math.max(0.01, max - min);
    for (let i = 1; i < values.length; i++) {
      const x1 = x + ((i - 1) / (values.length - 1)) * w;
      const x2 = x + (i / (values.length - 1)) * w;
      const y1 = y + h - 2 - ((values[i - 1] - min) / span) * (h - 4);
      const y2 = y + h - 2 - ((values[i] - min) / span) * (h - 4);
      fill(x1, Math.min(y1, y2), Math.max(1, x2 - x1), Math.max(1, Math.abs(y2 - y1) + 1), color);
    }
  }

  function drawGiantScreen() {
    drawSkyline();
    const screen = screenState();
    const big = (screen.desks && screen.desks.big_screen) || {};
    const symbol = big.symbol || screen.active_symbol || "NVDA";
    const bars = big.bars || screen.active_bars || [];
    const price = Number(big.price || (bars.length ? bars[bars.length - 1].close : 0));
    fill(GIANT.x, GIANT.y, GIANT.w, GIANT.h, "#152540");
    fill(GIANT.x + 4, GIANT.y + 4, GIANT.w - 8, GIANT.h - 8, "#263f66");
    fill(GIANT.x + 10, GIANT.y + 10, GIANT.w - 20, GIANT.h - 20, PAL.abyss);
    text(symbol + " · GIANT WALL SCREEN", GIANT.x + 20, GIANT.y + 28, PAL.cyan, 13);
    const badge = big.source_badge || screen.source_label || (screen.real_data ? "LIVE" : "OFFLINE / STALE");
    text(badge, GIANT.x + 300, GIANT.y + 28, screen.real_data ? PAL.green : PAL.amber, 11);
    text("KEY LEVELS", GIANT.x + 460, GIANT.y + 28, PAL.gold, 11);
    const chartW = Math.floor((GIANT.w - 36) * 0.7);
    drawCandles(bars, GIANT.x + 18, GIANT.y + 38, chartW, GIANT.h - 54, { volume: true, axis: true });
    const closes = bars.map((b) => Number(b.close || 0)).filter((n) => n > 0);
    if (closes.length > 2) {
      const min = Math.min.apply(null, closes);
      const max = Math.max.apply(null, closes);
      const span = Math.max(0.01, max - min);
      for (let i = 1; i < closes.length; i++) {
        const x1 = GIANT.x + 18 + ((i - 1) / (closes.length - 1)) * chartW;
        const y1 = GIANT.y + 46 + (1 - (closes[i - 1] - min) / span) * (GIANT.h - 90);
        fill(x1, y1, 3, 2, PAL.gold);
      }
    }
    const sideX = GIANT.x + 24 + chartW;
    const tickers = (screen.tickers || []).slice(0, 8);
    tickers.forEach((row, i) => {
      const chg = Number(row.change_pct || 0);
      text(clipText(row.symbol, 7) + " " + Number(row.price || 0).toFixed(1), sideX, GIANT.y + 50 + i * 14, chg >= 0 ? PAL.green : PAL.red, 11);
      fill(sideX + 92, GIANT.y + 42 + i * 14, Math.min(48, 8 + Math.abs(chg) * 6), 6, chg >= 0 ? PAL.green : PAL.red);
    });
    sparkline(closes, sideX, GIANT.y + 168, GIANT.w - chartW - 48, 52, PAL.green);
    text(price ? price.toFixed(2) : "OFFLINE", GIANT.x + GIANT.w - 90, GIANT.y + 28, PAL.amber, 13);
  }

  function drawMonitor(x, y, w, h, glow, active) {
    fill(x + Math.floor(w / 2) - 3, y + h, 6, 8, PAL.steel);
    fill(x - 2, y - 2, w + 4, h + 4, PAL.steel);
    fill(x, y, w, h, active ? "#071820" : PAL.abyss);
    ctx.strokeStyle = active ? PAL.gold : (glow || PAL.cyan);
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
  }

  function chartMonitor(idx) {
    const chart = live().chart || {};
    const mons = chart.monitors || [];
    let mon = mons[idx] || {};
    if (idx === 2 && agents.chart.goldCycle && (chart.cycle || [])[0]) mon = chart.cycle[0];
    return mon;
  }
  function chartTicker() {
    return String(cognition().ticker || screenState().active_symbol || (live().size || {}).symbol || "NVDA").toUpperCase();
  }
  function barsForTicker(ticker) {
    const screen = screenState();
    const mapped = (screen.bars || {})[ticker];
    if (mapped && mapped.length) return mapped;
    if (String(screen.active_symbol || "").toUpperCase() === ticker) return screen.active_bars || [];
    const mon = ((live().chart || {}).monitors || []).find((m) => String(m.symbol || "").toUpperCase() === ticker);
    return (mon && mon.bars) || [];
  }
  function levelsFromBars(bars) {
    const view = (bars || []).filter((b) => Number(b.close) > 0).slice(-30);
    if (!view.length) return { support: 0, resistance: 0, vwap: 0, last: 0 };
    const lows = view.map((b) => Number(b.low));
    const highs = view.map((b) => Number(b.high));
    let pv = 0;
    let vol = 0;
    view.forEach((b) => {
      const typical = (Number(b.high) + Number(b.low) + Number(b.close)) / 3;
      const v = Math.max(1, Number(b.volume || 1));
      pv += typical * v;
      vol += v;
    });
    return {
      support: Math.min.apply(null, lows),
      resistance: Math.max.apply(null, highs),
      vwap: vol ? pv / vol : Number(view[view.length - 1].close),
      last: Number(view[view.length - 1].close),
    };
  }

  function monitorBoxes(id) {
    const spec = desks[id];
    const mw = 108;
    const mh = 72;
    const gap = 10;
    const total = mw * 3 + gap * 2;
    const left = spec.x + Math.floor((spec.w - total) / 2);
    const top = spec.y - mh + 4;
    return [0, 1, 2].map((i) => [left + i * (mw + gap) + (i === 0 ? 6 : i === 2 ? -6 : 0), top + (i === 1 ? 0 : 4), mw, mh]);
  }

  function paintScoutMonitors(boxes) {
    const tickers = (screenState().tickers || []).slice(0, 4);
    tickers.forEach((row, i) => text(clipText(row.symbol, 6) + " " + Number(row.change_pct || 0).toFixed(1), boxes[0][0] + 3, boxes[0][1] + 12 + i * 8, Number(row.change_pct || 0) >= 0 ? PAL.green : PAL.red, 8));
    if (!tickers.length) text("SCAN", boxes[0][0] + 4, boxes[0][1] + 24, PAL.amber, 8);
    drawWorldMini(boxes[1][0] + 2, boxes[1][1] + 4, boxes[1][2] - 4, boxes[1][3] - 8, false);
    const scan = (screenState().desks || {}).scan || {};
    drawCandles(scan.bars || screenState().active_bars || [], boxes[2][0] + 2, boxes[2][1] + 10, boxes[2][2] - 4, boxes[2][3] - 14, { zoomRecent: 16 });
  }
  function paintNewsMonitors(boxes) {
    const news = live().news || {};
    (news.headlines || []).slice(0, 3).forEach((h, i) => text(clipText(h.title, 10), boxes[0][0] + 3, boxes[0][1] + 12 + i * 12, "#ffd0d8", 8));
    if (!(news.headlines || []).length) text("FETCHING", boxes[0][0] + 4, boxes[0][1] + 24, PAL.amber, 8);
    drawWorldMini(boxes[1][0] + 2, boxes[1][1] + 4, boxes[1][2] - 4, boxes[1][3] - 8, true);
    (news.headlines || []).slice(0, 3).forEach((h, i) => text(clipText(h.published || h.source || "CAT", 10), boxes[2][0] + 3, boxes[2][1] + 12 + i * 12, PAL.amber, 8));
  }
  function paintSocialMonitors(boxes) {
    const social = live().social || {};
    (social.posts || []).slice(0, 3).forEach((p, i) => text(clipText(p.text || "", 10), boxes[0][0] + 3, boxes[0][1] + 12 + i * 12, "#f0d0ff", 8));
    if (!(social.posts || []).length) text("SOCIAL…", boxes[0][0] + 4, boxes[0][1] + 24, PAL.amber, 8);
    const score = sentimentScore();
    text(String(score), boxes[1][0] + 18, boxes[1][1] + 28, PAL.purple, 14);
    const mentions = social.mentions || [];
    const bars = (mentions[0] && mentions[0].bars) || mentions.map((m) => Number(m.count || 0));
    const maxV = Math.max.apply(null, (bars.length ? bars : [1]).concat([1]));
    (bars.length ? bars : [1, 1, 1, 1]).slice(-6).forEach((v, i) => {
      const bh = Math.max(3, (v / maxV) * 28);
      fill(boxes[2][0] + 6 + i * 8, boxes[2][1] + boxes[2][3] - 6 - bh, 6, bh, PAL.green);
    });
  }
  function paintChartMonitors(boxes) {
    boxes.forEach((m, i) => {
      const mon = chartMonitor(i);
      drawCandles(mon.bars || [], m[0] + 2, m[1] + 12, m[2] - 4, m[3] - 16, { levels: mon.levels || mon, zoomRecent: 18 });
      text(clipText(mon.symbol || "CHART", 8), m[0] + 3, m[1] + 10, "#d7ffe8", 8);
    });
  }
  function paintVetMonitors(boxes) {
    const size = live().size || {};
    const meter = size.risk_meter || {};
    text(clipText(size.size_label || "SIZE", 11), boxes[0][0] + 3, boxes[0][1] + 16, PAL.green, 8);
    const val = Number(meter.value || 0);
    fill(boxes[1][0] + 4, boxes[1][1] + 16, boxes[1][2] - 8, 8, PAL.steel);
    fill(boxes[1][0] + 4, boxes[1][1] + 16, Math.max(3, val / 100 * (boxes[1][2] - 8)), 8, meter.color === "red" ? PAL.red : PAL.green);
    text("3% / 1%", boxes[1][0] + 4, boxes[1][1] + 36, "#e8eefc", 8);
    const vet = live().vet || {};
    text(vet.verdict || "PENDING", boxes[2][0] + 6, boxes[2][1] + 26, PAL.green, 10);
  }
  function chiefTicketLabel(ticket) {
    if (!ticket) return "CLOSED · IDLE";
    if (ticket.status === "CLOSED · IDLE" || ticket.side === "IDLE" || ticket.label === "CLOSED · IDLE") return "CLOSED · IDLE";
    return ((ticket.side || "—") + " " + (ticket.ticker || "")).trim();
  }
  function paintChiefMonitors(boxes) {
    const chief = live().chief || {};
    const ticket = chief.ticket || {};
    text("FLOW", boxes[0][0] + 4, boxes[0][1] + 12, PAL.amber, 8);
    text(clipText(chiefTicketLabel(ticket), 12), boxes[0][0] + 4, boxes[0][1] + 26, "#fff6c2", 9);
    const cmd = decisionCommand();
    text(cmd, boxes[1][0] + 8, boxes[1][1] + 28, cmd === "BUY" ? PAL.green : cmd === "WAIT" ? PAL.amber : PAL.red, 12);
    if (elijah.state === "LOCKED") text("LOCKED IN", boxes[1][0] + 8, boxes[1][1] + 40, "#fff6c2", 8);
    const banner = chief.similar_trades_banner || cognition().similar_trades_banner || "";
    if (banner) text(clipText(banner, 16), boxes[2][0] + 3, boxes[2][1] + 24, PAL.gold, 7);
    else text("CHECK", boxes[2][0] + 4, boxes[2][1] + 24, PAL.amber, 8);
  }

  function paintDeskContent(id, boxes) {
    if (id === "size") paintScoutMonitors(boxes);
    else if (id === "news") paintNewsMonitors(boxes);
    else if (id === "social") paintSocialMonitors(boxes);
    else if (id === "chart") paintChartMonitors(boxes);
    else if (id === "vet") paintVetMonitors(boxes);
    else paintChiefMonitors(boxes);
    const desk = live()[id] || {};
    if (desk.agent_status === "ERROR" && boxes[0]) {
      fill(boxes[0][0] + 2, boxes[0][1] + 2, 42, 12, "#7a1020");
      text("ERROR", boxes[0][0] + 6, boxes[0][1] + 12, "#ffd0d8", 8);
    }
    if (id === "chart") {
      const see = desk.what_i_see || cognition().what_i_see || "";
      if (see && boxes[2]) text(clipText(see, 16), boxes[2][0] + 4, boxes[2][1] + 50, "#7dffb0", 7);
    }
  }

  function drawWorkstation(id) {
    const spec = desks[id];
    const ag = agents[id];
    const bob = ag.bob || 0;
    const chairX = spec.x + Math.floor(spec.w / 2) - 32;
    const chairY = spec.y - 68;
    fill(spec.x + 16, spec.y + 78, spec.w - 32, 12, "rgba(0,0,0,0.35)");
    blit(SPRITES.chair, chairX, chairY, 2);
    blit(SPRITES.chars[id].sit, chairX - 4, chairY - 52 + bob, 2);
    fill(spec.x, spec.y, spec.w, 28, "#172844");
    fill(spec.x + 4, spec.y + 4, spec.w - 8, 4, "#253c61");
    fill(spec.x + 10, spec.y + 28, 12, 46, "#14233d");
    fill(spec.x + spec.w - 22, spec.y + 28, 12, 46, "#14233d");
    fill(spec.x + 36, spec.y + 8, 54, 12, "#091222");
    fill(spec.x + 98, spec.y + 10, 14, 10, "#1d3252");
    fill(spec.x + spec.w - 70, spec.y + 8, 16, 14, "#ff9f1c");
    fill(spec.x + spec.w - 66, spec.y + 11, 8, 4, "#f0a050");
    const boxes = monitorBoxes(id);
    boxes.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    paintDeskContent(id, boxes);
    fill(spec.x + Math.floor(spec.w / 2) - 70, spec.y + 34, 140, 20, "#0e1a30");
    fill(spec.x + Math.floor(spec.w / 2) - 62, spec.y + 40, 8, 8, PAL.green);
    text("[ ■ " + CAST[id].plate + " ]", spec.x + Math.floor(spec.w / 2) - 50, spec.y + 48, spec.color, 11);
    const desk = live()[id] || {};
    if (desk.agent_status === "ERROR") {
      fill(spec.x + spec.w - 52, spec.y + 20, 46, 14, "#7a1020");
      text("ERROR", spec.x + spec.w - 48, spec.y + 31, "#ffd0d8", 8);
    }
    if (id === "chief") {
      const banner = ((live().chief || {}).similar_trades_banner) || cognition().similar_trades_banner || "";
      if (banner) {
        const flash = Math.floor(performance.now() / 400) % 2 === 0 || reduced();
        fill(spec.x + 8, spec.y + 78, Math.min(spec.w - 16, 12 + banner.length * 5), 14, PAL.abyss);
        text(clipText(banner, 32), spec.x + 12, spec.y + 89, flash ? PAL.gold : PAL.amber, 8);
      }
      if (elijah.state === "IDLE") text("IDLE", spec.x + 12, spec.y + 14, PAL.amber, 8);
    }
  }

  function drawSpeech(id) {
    const ag = agents[id];
    if (!ag.speech || ag.speechAlpha <= 0) return;
    const label = clipText(ag.speech, 24);
    const x = desks[id].x + 8;
    const y = desks[id].y + 92;
    ctx.globalAlpha = ag.speechAlpha;
    fill(x, y, Math.min(desks[id].w - 16, 16 + label.length * 6), 16, "#e8eefc");
    text(label, x + 6, y + 12, "#050a14", 9);
    ctx.globalAlpha = 1;
  }

  function drawMeetingRoom() {
    if (meeting.active) {
      fill(MEETING.x + 170, 772, 90, 14, "#0e1a30");
      text("IN SESSION", MEETING.x + 178, 783, PAL.green, 10);
    }
  }

  function hitTest(mx, my) {
    for (const id of DESK_ORDER) {
      const d = desks[id];
      if (mx >= d.x - 8 && mx <= d.x + d.w + 8 && my >= d.y - 150 && my <= d.y + 80) return id;
    }
    if (mx >= GIANT.x && mx <= GIANT.x + GIANT.w && my >= GIANT.y && my <= GIANT.y + GIANT.h) return "screen";
    if (mx >= MEETING.x && mx <= MEETING.x + MEETING.w && my >= MEETING.y && my <= MEETING.y + MEETING.h) return "meeting";
    return null;
  }
  function canvasPoint(ev) {
    const rect = canvas.getBoundingClientRect();
    return { x: ((ev.clientX - rect.left) / rect.width) * W, y: ((ev.clientY - rect.top) / rect.height) * H };
  }
  function tooltipText(id) {
    if (CAST[id]) return CAST[id].num + " · " + CAST[id].neon + " · " + CAST[id].name + " · " + CAST[id].role;
    if (id === "screen") return "Giant Wall Screen · live candles and trade levels";
    if (id === "meeting") return "Lounge · CALL MEETING huddle";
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
  function impactOf(h) {
    const title = String((h && h.title) || "").toLowerCase();
    if (/cpi|fed|fomc|earnings|fda|halt|sec /.test(title)) return "high";
    if (/upgrade|guidance|surge|plunge/.test(title)) return "med";
    return "low";
  }

  function worldMapHtml(pins) {
    let html = `<div class="world-map" aria-hidden="true">`;
    const rows = WORLD_LAND;
    for (let r = 0; r < 10; r++) {
      for (let c = 0; c < 32; c++) {
        const land = (rows[r] || "").charAt(c) === "1";
        const hub = (sessionHub() === "NY" && c === 8 && r === 4) || (sessionHub() === "London" && c === 16 && r === 3) || (sessionHub() === "Asia" && c === 24 && r === 4);
        const pin = pins && land && ((c + r) % 7 === 0);
        html += `<i class="${hub ? "hub" : pin ? "pin" : land ? "on" : ""}"></i>`;
      }
    }
    html = html.replace('class="world-map"', 'class="world-map dense"');
    html += `</div><p class="muted-line">SESSION ${escapeHtml(sessionHub())}</p>`;
    return html;
  }

  function pipeline(steps) {
    return `<div class="pipe-cards">${steps.map((s, i) => `<div class="pipe-card">${i + 1}. ${s}</div>`).join('<div class="pipe-arrow">→</div>')}</div>`;
  }
  function stationBot(id) {
    const spec = CAST[id];
    return `<div class="station-bot-row">
      <div class="station-props">${stationProps(id)}</div>
      <div class="pixel-bot${spec.headphones ? " headphones" : ""}${spec.armor ? " armor" : ""}">
        <div class="chair-back"></div>
        <div class="blob" style="background:${spec.color}"></div>
        <div class="hand l" style="background:${spec.color}"></div>
        <div class="hand r" style="background:${spec.color}"></div>
        <div class="eye l"></div><div class="eye r"></div>
        <div class="chair-label">[ ${spec.plate} ]</div>
      </div>
      <div class="station-props">${stationPropsRight(id)}</div>
    </div>`;
  }
  function propIcon(kind) {
    const icons = {
      dish: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="8" width="8" height="2" fill="#22d3ee"/><rect x="9" y="4" width="2" height="8" fill="#8ea0c4"/><rect x="4" y="11" width="4" height="3" fill="#14233d"/></svg>',
      mug: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="5" width="8" height="8" fill="#ffd43b"/><rect x="11" y="7" width="2" height="4" fill="#ffd43b"/></svg>',
      lamp: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="7" y="3" width="2" height="8" fill="#8ea0c4"/><rect x="4" y="2" width="8" height="3" fill="#facc15"/><rect x="5" y="12" width="6" height="2" fill="#14233d"/></svg>',
      tray: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="6" width="12" height="6" fill="#14233d"/><rect x="4" y="8" width="8" height="2" fill="#22d3ee"/></svg>',
      inbox: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="4" width="12" height="9" fill="#ff4d5a"/><rect x="4" y="6" width="8" height="2" fill="#050a14"/></svg>',
      phone: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="5" y="2" width="6" height="12" fill="#2b9cff"/><rect x="7" y="12" width="2" height="1" fill="#e8eefc"/></svg>',
      clip: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="4" y="2" width="8" height="12" fill="#c04bff"/><rect x="6" y="5" width="4" height="1" fill="#050a14"/><rect x="6" y="8" width="4" height="1" fill="#050a14"/></svg>',
      calc: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="2" width="10" height="12" fill="#2b9cff"/><rect x="5" y="4" width="6" height="3" fill="#050a14"/><rect x="5" y="9" width="2" height="2" fill="#e8eefc"/><rect x="9" y="9" width="2" height="2" fill="#e8eefc"/></svg>',
      shield: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="4" y="2" width="8" height="8" fill="#22e57b"/><rect x="6" y="10" width="4" height="3" fill="#22e57b"/></svg>',
      bus: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="7" width="12" height="2" fill="#ff8c24"/><rect x="7" y="3" width="2" height="10" fill="#22d3ee"/></svg>',
      mem: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3" y="5" width="10" height="6" fill="#ff8c24"/><rect x="5" y="7" width="2" height="2" fill="#050a14"/><rect x="9" y="7" width="2" height="2" fill="#050a14"/></svg>',
    };
    return `<span class="prop-icon">${icons[kind] || icons.tray}</span>`;
  }
  function stationProps(id) {
    if (id === "size") return propIcon("dish") + propIcon("mug");
    if (id === "news") return propIcon("inbox") + propIcon("phone");
    if (id === "social") return propIcon("clip");
    if (id === "chart") return propIcon("calc") + propIcon("lamp");
    if (id === "vet") return propIcon("shield") + propIcon("clip");
    return propIcon("bus");
  }
  function stationPropsRight(id) {
    if (id === "size") return propIcon("lamp") + propIcon("tray");
    if (id === "news") return propIcon("phone");
    if (id === "social") return propIcon("clip");
    if (id === "chart") return propIcon("calc");
    if (id === "vet") return propIcon("clip");
    return propIcon("mem");
  }

  function renderZoom(id) {
    const data = live();
    const titles = {
      size: "01 · SCOUT · AIDEN · FINDS THE OPPORTUNITIES",
      news: "02 · NEWS · CRAY · CHECKS WHAT JUST HAPPENED",
      social: "03 · SENTIMENT · ALEX · READS WHAT PEOPLE ARE SAYING",
      chart: "04 · CHARTS · AJ · MARKS THE KEY LEVELS",
      vet: "05 · RISK · TIM · PROTECTS THE ACCOUNT",
      chief: "06 · DECISION · ELIJAH · MAKES THE FINAL CALL",
    };
    zoomTitle.textContent = titles[id] || "LIVE DESK MONITORS";
    zoomBody.className = "desk-zoom-body station-body";
    let html = "";
    if (id === "size") {
      const tickers = (screenState().tickers || []).slice();
      tickers.sort((a, b) => Math.abs(Number(b.change_pct || 0)) - Math.abs(Number(a.change_pct || 0)));
      html += `<section class="zoom-monitor theme-scout"><h3>MARKET SCANNER</h3><div class="zoom-scroll"><table class="scan-table"><thead><tr><th>SYMBOL</th><th>PRICE</th><th>VOL</th><th>CHG</th></tr></thead><tbody>`;
      tickers.forEach((row, i) => {
        html += `<tr class="${i < 3 ? "mover" : ""}"><td><strong>${escapeHtml(row.symbol)}</strong></td><td>$${Number(row.price || 0).toFixed(2)}</td><td>${Number(row.volume || 0).toLocaleString()}</td><td>${Number(row.change_pct || 0).toFixed(2)}%</td></tr>`;
      });
      if (!tickers.length) html += `<tr><td colspan="4">Waiting on live watchlist quotes…</td></tr>`;
      html += `</tbody></table></div></section>`;
      html += `<section class="zoom-monitor theme-scout"><h3>GLOBAL MARKETS</h3><div class="zoom-scroll">${worldMapHtml(false)}</div></section>`;
      html += `<section class="zoom-monitor theme-scout"><h3>OPPORTUNITIES</h3><div class="zoom-scroll opp-scroll">`;
      tickers.slice(0, 3).forEach((row, i) => {
        html += `<div class="opp-card"><strong>${i + 1}. ${escapeHtml(row.symbol)}</strong> ${Number(row.change_pct || 0).toFixed(2)}%<canvas class="spark-canvas opp-spark" data-spark="${escapeHtml(row.symbol)}" width="280" height="28"></canvas></div>`;
      });
      html += `</div></section>`;
      html += pipeline(["VOLUME · Finds surges in trading volume", "MOVEMENT · Detects unusual price movement", "MOMENTUM · Confirms strength & trend"]);
    } else if (id === "news") {
      const news = data.news || {};
      const cray = ((data.news || {}).agent_output) || {};
      html += `<section class="zoom-monitor theme-news"><h3>LIVE NEWS FEED · ${escapeHtml(news.source)}</h3><div class="zoom-scroll">`;
      (news.headlines || []).forEach((h) => {
        const impact = cray.impact || impactOf(h);
        html += `<div class="headline-row"><span class="impact-dot impact-${impact}"></span><strong>${escapeHtml(h.title)}</strong><div class="muted-line">${escapeHtml(h.source)} · ${escapeHtml(h.published || "")} · sentiment ${cray.sentiment != null ? cray.sentiment : ""} ${cray.time_sensitive ? "· TIME SENSITIVE" : ""}</div></div>`;
      });
      html += `</div></section>`;
      html += `<section class="zoom-monitor theme-news"><h3>GLOBAL NEWS + MARKET SUMMARY</h3><div class="zoom-scroll">${worldMapHtml(true)}<p>${escapeHtml(((news.article || {}).title) || ((news.headlines || [])[0] || {}).title || "Waiting on live headlines")}</p><p>${escapeHtml((news.article || {}).body || "")}</p></div></section>`;
      const mins = ((cognition().features || {}).minutes_to_next_news);
      html += `<section class="zoom-monitor theme-news"><h3>CATALYST TIMELINE</h3><div class="zoom-scroll"><p>Minutes to next news: <strong>${mins == null ? "—" : mins}</strong></p>`;
      (news.headlines || []).slice(0, 8).forEach((h) => {
        html += `<div class="headline-row">${escapeHtml(h.published || "")} · ${escapeHtml(h.title)}</div>`;
      });
      html += `</div></section>`;
      html += pipeline(["HEADLINES", "CATALYST", "CONTEXT"]);
    } else if (id === "social") {
      const social = data.social || {};
      const score = sentimentScore();
      const posts = social.posts || [];
      let bull = 0, bear = 0, hype = 0;
      posts.forEach((p) => {
        const t = String(p.text || "").toLowerCase();
        if (/hype|moon|squeeze/.test(t)) hype += 1;
        else if (/bear|short|dump/.test(t)) bear += 1;
        else bull += 1;
      });
      const total = Math.max(1, posts.length);
      html += `<section class="zoom-monitor theme-sentiment"><h3>LIVE SOCIAL FEED · ${escapeHtml(social.source)}</h3><div class="zoom-scroll">`;
      posts.slice(0, 3).forEach((p) => {
        const t = String(p.text || "").toLowerCase();
        const arrow = /bear|short|dump/.test(t) ? "▼" : "▲";
        html += `<div class="post-row"><strong>@${escapeHtml(p.handle)}</strong> ${arrow}<div>${escapeHtml(p.text)}</div><div class="muted-line">${escapeHtml(p.source_label || p.source)} · ${escapeHtml(p.created_at)}</div></div>`;
      });
      (social.reddit || []).slice(0, 0).forEach((r) => {
        html += `<div class="reddit-row"><span class="upvote-badge">▲ ${Number(r.upvotes || 0)}</span> ${escapeHtml(r.title)}</div>`;
      });
      html += `</div></section>`;
      html += `<section class="zoom-monitor theme-sentiment"><h3>SENTIMENT GAUGE</h3><div class="zoom-scroll gauge-wrap"><canvas class="gauge-canvas" width="320" height="90"></canvas><div class="gauge-score">${score}</div><p>${score >= 60 ? "BULLISH" : score <= 40 ? "BEARISH" : "HYPE"}</p><div class="stat-boxes"><div>% BULLISH<br><strong>${Math.round(bull / total * 100)}</strong></div><div>% BEARISH<br><strong>${Math.round(bear / total * 100)}</strong></div><div>% HYPE<br><strong>${Math.round(hype / total * 100)}</strong></div></div></div></section>`;
      html += `<section class="zoom-monitor theme-sentiment"><h3>DISCUSSION VOLUME + TRENDING KEYWORDS</h3><div class="zoom-scroll"><div class="vol-bars" id="social-vol-bars"></div>`;
      (social.mentions || []).forEach((m) => {
        html += `<div class="headline-row"><strong>$${escapeHtml(m.symbol)}</strong> count ${Number(m.count || 0)} · spike ${Number(m.spike || 1).toFixed(2)}x</div>`;
      });
      html += `</div></section>`;
      html += pipeline(["POSTS", "MOOD", "HYPE CHECK"]);
    } else if (id === "chart") {
      const mon = chartMonitor(chartTf === "1m" ? 0 : chartTf === "15m" || chartTf === "1h" ? 2 : 1);
      const ticker = chartTicker();
      const tickerBars = barsForTicker(ticker);
      if (tickerBars.length) mon.bars = tickerBars;
      const feat = cognition().features || {};
      const featMatch = String(feat.ticker || cognition().ticker || "").toUpperCase() === ticker;
      const localLv = levelsFromBars(tickerBars);
      const sizeDesk = data.size || {};
      const sizeMatches = String(sizeDesk.symbol || "").toUpperCase() === ticker;
      const lastPx = Number(localLv.last || feat.last || 0);
      const support = featMatch && feat.support ? feat.support : localLv.support;
      const resistance = featMatch && feat.resistance ? feat.resistance : localLv.resistance;
      const vwap = featMatch && feat.vwap ? feat.vwap : localLv.vwap;
      const levels = {
        support: support,
        resistance: resistance,
        vwap: vwap,
        entry: sizeMatches ? sizeDesk.entry : lastPx,
        stop: sizeMatches ? sizeDesk.stop : support,
        target: sizeMatches ? sizeDesk.target : resistance,
      };
      const see = (data.chart || {}).what_i_see || cognition().what_i_see || "";
      const pngTf = chartTf === "1h" ? "15m" : chartTf;
      const png = `/api/charts/${encodeURIComponent(ticker)}/${pngTf}.png`;
      html += `<section class="zoom-monitor theme-charts"><h3>04 · CHARTS · ${escapeHtml(ticker)} · ${escapeHtml(chartTf)}</h3>
        <div class="level-legend"><span class="res">RESISTANCE</span><span class="sup">SUPPORT</span><span class="trend">TREND</span><span>VWAP</span><span class="entry">ENTRY</span><span class="stop">STOP</span><span class="target">TARGET</span></div>
        <canvas class="zoom-chart" id="chart-main" width="960" height="160"></canvas>
        <div class="zoom-scroll">        <p class="what-i-see"><strong>what_i_see:</strong> ${escapeHtml(see || "Waiting for AJ chart read")}</p>
        <p><img class="aj-chart-png" alt="AJ rendered candlestick chart" src="${escapeHtml(png)}" /></p>
        </div></section>`;
      html += `<section class="zoom-monitor theme-charts"><h3>FEATURES + TIMEFRAME</h3><div class="zoom-scroll">
        <div class="tf-row">${["1m", "5m", "15m", "1h"].map((tf) => `<button type="button" class="action-btn${tf === chartTf ? " active" : ""}" data-tf="${tf}">${tf}</button>`).join("")}</div>
        <p>RSI ${Number(feat.rsi_14 || 0).toFixed(1)}</p>
        <p>ATR ${Number(feat.atr_14 || (data.size || {}).atr || 0).toFixed(2)}</p>
        <p>VWAP % ${Number(feat.price_vs_vwap_pct || 0).toFixed(2)}</p>
        <p>Vol vs 20-bar ${Number(feat.volume_vs_20bar_avg || 0).toFixed(2)}x</p>
        <p>Trend ${escapeHtml(feat.trend_5m || "")} / ${escapeHtml(feat.trend_15m || "")} / ${escapeHtml(feat.trend_1h || "")}</p>
        <div class="vol-bars" id="chart-vol-bars"></div>
        </div></section>`;
      html += pipeline(["TREND", "LEVELS", "TRADE PLAN"]);
      html += `<div class="what-i-see-banner"><strong>AJ what_i_see:</strong> ${escapeHtml(see || "Waiting for AJ chart read")}</div>`;
    } else if (id === "vet") {
      const size = data.size || {};
      const meter = size.risk_meter || {};
      const vet = data.vet || {};
      const acct = latest.account || {};
      html += `<div class="risk-limits vault-stage"><div class="vault-door">SHIELD</div><p class="immutable">RISK LIMITS · IMMUTABLE · HUMAN-ONLY</p>
        <p>MAX DAILY LOSS: 3% · MAX POSITION SIZE: 1% · ACCOUNT EXPOSURE ${Number(meter.exposure_pct || 0).toFixed(2)}% · CORRELATION LIMIT locked</p>
        <div class="hazard-stop"><button type="button" id="zoom-kill-switch" class="kill-btn">RISK STOP · KILL SWITCH</button></div></div>`;
      html += `<section class="zoom-monitor theme-risk"><h3>POSITION SIZE</h3><div class="zoom-scroll">
        <p>${escapeHtml(size.size_label || "")}</p>
        <p>Shares ${escapeHtml(size.shares || size.size || 0)} · Stop dist ${Number(size.stop_dist || 0).toFixed(4)} · R:R ${Number(size.risk_reward || 0).toFixed(2)}</p>
        <p>1% risk $${Number(size.risk_dollars || 0).toFixed(2)}</p>
        <div class="size-slider"><span>SMALL</span><span>MEDIUM</span><span>LARGE</span><i style="width:${Math.min(100, Math.max(8, Number(size.risk_reward || 1) * 20))}%"></i></div>
        <canvas class="pie-canvas" width="220" height="140"></canvas>
        </div></section>`;
      html += `<section class="zoom-monitor theme-risk"><h3>MAX LOSS &amp; ACCOUNT EXPOSURE</h3><div class="zoom-scroll">
        <p>Daily drawdown ${Number(meter.drawdown_pct || 0).toFixed(2)}% vs 3% circuit breaker</p>
        <div class="seg-bar" data-fill="${Math.min(10, Math.round(Number(meter.drawdown_pct || 0) / 3 * 10))}"></div>
        <p>Open exposure ${Number(meter.exposure_pct || 0).toFixed(2)}%</p>
        <div class="seg-bar" data-fill="${Math.min(10, Math.round(Number(meter.exposure_pct || 0) / 10))}"></div>
        <p>Day P&amp;L $${Number(acct.day_pnl || 0).toFixed(2)}</p>
        </div></section>`;
      const verdict = String(vet.verdict || "PENDING").toUpperCase();
      html += `<section class="zoom-monitor theme-risk"><h3>TRADE REVIEW</h3><div class="zoom-scroll">
        <p>Tim vet score <strong>${vet.pass_count || 0}/${vet.total || 6} PASS</strong></p>
        <div class="verdict-row">
          <div class="tactile${verdict === "APPROVE" ? " lit-approve" : ""}">✓ APPROVE</div>
          <div class="tactile${verdict === "REDUCE" ? " lit-reduce" : ""}">↓ REDUCE</div>
          <div class="tactile${verdict !== "APPROVE" && verdict !== "REDUCE" ? " lit-reject" : ""}">✕ REJECT</div>
        </div>
        <p>${escapeHtml(vet.summary || "")}</p>`;
      (vet.items || []).slice(0, 2).forEach((it) => {
        html += `<div class="check-row"><strong>${escapeHtml(it.label)}</strong> ${escapeHtml(it.status)}<div class="muted-line">${escapeHtml(it.reason)}</div></div>`;
      });
      html += `</div></section>`;
      html += pipeline(["SIZE", "LOSS LIMIT", "EXPOSURE"]);
      html += `<div class="station-bot-inline"></div>`;
    } else if (id === "chief") {
      const chief = data.chief || {};
      const t = chief.ticket || {};
      const cmd = decisionCommand();
      const waitLabel = (t.status === "CLOSED · IDLE" || t.side === "IDLE") ? "CLOSED · IDLE" : "SIGNALS MIXED · WAITING";
      const outputs = cognition().outputs || {};
      const elijahOut = outputs.elijah || ((data.chief || {}).agent_output) || {};
      html += `<div class="decision-bus"><div class="signal-bus">
        <div class="signal-node"><strong style="color:#18f27a">SCOUT</strong>${escapeHtml((data.size || {}).size_label || "scan")}</div>
        <div class="signal-node"><strong style="color:#2b9cff">NEWS</strong>${escapeHtml((((data.news || {}).headlines || [])[0] || {}).title || "headlines")}</div>
        <div class="signal-node"><strong style="color:#c04bff">SENTIMENT</strong>${sentimentScore()}</div>
        <div class="signal-node"><strong style="color:#22d3ee">CHARTS</strong>${escapeHtml((data.chart || {}).what_i_see || "levels")}</div>
        <div class="signal-node"><strong style="color:#ff3b5c">RISK</strong>${escapeHtml((data.vet || {}).verdict || "vet")}</div>
      </div>
      <svg class="cable-bus" viewBox="0 0 1000 72" aria-hidden="true">
        <polyline points="100,4 100,18 500,18 500,64" fill="none" stroke="#18f27a" stroke-width="3"/>
        <polyline points="300,4 300,30 500,30 500,64" fill="none" stroke="#2b9cff" stroke-width="3"/>
        <polyline points="500,4 500,64" fill="none" stroke="#c04bff" stroke-width="3"/>
        <polyline points="700,4 700,42 500,42 500,64" fill="none" stroke="#22d3ee" stroke-width="3"/>
        <polyline points="900,4 900,54 500,54 500,64" fill="none" stroke="#ff3b5c" stroke-width="3"/>
      </svg>
      <div class="chief-robot" title="06 DECISION · Elijah"><span class="eye l"></span><span class="eye r"></span></div></div>`;
      html += `<section class="zoom-monitor theme-decision"><h3>COMMAND CONSOLE</h3><div class="zoom-scroll">
        <div class="decision-row">
          <div class="tactile${cmd === "BUY" ? " lit-buy" : ""}">BUY</div>
          <div class="tactile${cmd === "WAIT" ? " lit-wait" : ""}">WAIT II</div>
          <div class="tactile${cmd === "SKIP" ? " lit-skip" : ""}">SKIP</div>
        </div>
        <p>${cmd === "WAIT" ? escapeHtml(waitLabel) : escapeHtml(chiefTicketLabel(t))}</p>
        <p>Ticket ${escapeHtml(t.status || "")} · ${escapeHtml(t.ticker || "")}</p>
      </div></section>`;
      html += `<section class="zoom-monitor theme-decision"><h3>CONTEXT</h3><div class="zoom-scroll">
        <p>main_reason: ${escapeHtml(elijahOut.main_reason || chief.summary || "")}</p>
        <p>main_risk: ${escapeHtml(elijahOut.main_risk || "")}</p>
        <p>confidence: ${escapeHtml(elijahOut.confidence != null ? elijahOut.confidence : (t.confidence || "—"))}</p>
        <p>prompt_versions: ${escapeHtml(Object.entries(cognition().prompt_versions || {}).map(([k, v]) => k + " " + v).join(" · ") || "v1.0")}</p>
        <p class="similar-flash">${escapeHtml(chief.similar_trades_banner || cognition().similar_trades_banner || "0 similar past trades")}</p>
      </div></section>`;
      html += `<div class="similar-banner">${escapeHtml(chief.similar_trades_banner || cognition().similar_trades_banner || "5 similar past trades")}</div>`;
    }
    const desk = data[id] || {};
    if (desk.agent_status === "ERROR") {
      html = `<section class="zoom-monitor"><h3 class="error-badge">ERROR</h3><div class="zoom-scroll"><p>${escapeHtml(desk.agent_error || "Schema validation failed twice. Signal aborted.")}</p></div></section>` + html;
    }
    const layout = id === "chart" ? " charts-layout" : id === "vet" ? " risk-layout" : id === "chief" ? " decision-layout" : "";
    zoomBody.innerHTML = `<div class="station-head">${escapeHtml(titles[id] || "LIVE DESK MONITORS")}</div><div class="station-grid${layout}">${html}</div>${stationBot(id)}`;
    paintZoomExtras(id);
    bindZoomControls();
    highlightDock(id);
  }

  function paintGauge(cv, score) {
    const c = cv.getContext("2d");
    c.imageSmoothingEnabled = false;
    c.fillStyle = "#050a14";
    c.fillRect(0, 0, cv.width, cv.height);
    const cx = cv.width / 2;
    const cy = cv.height - 16;
    for (let a = 180; a <= 360; a += 3) {
      const rad = a * Math.PI / 180;
      const col = a < 240 ? "#ff3b5c" : a < 300 ? "#c04bff" : "#18f27a";
      const x = cx + Math.cos(rad) * 70;
      const y = cy + Math.sin(rad) * 70;
      c.fillStyle = col;
      c.fillRect(x, y, 4, 4);
    }
    const needle = 180 + (score / 100) * 180;
    const nrad = needle * Math.PI / 180;
    c.fillStyle = "#facc15";
    c.fillRect(cx + Math.cos(nrad) * 50, cy + Math.sin(nrad) * 50, 5, 5);
  }

  function paintPie(cv) {
    const c = cv.getContext("2d");
    c.imageSmoothingEnabled = false;
    c.fillStyle = "#050a14";
    c.fillRect(0, 0, cv.width, cv.height);
    const positions = ((live().chief || {}).positions) || [];
    const slices = positions.length
      ? [
          { label: "CASH", value: 20, color: "#18f27a" },
          { label: "EQUITY", value: 55, color: "#22d3ee" },
          { label: "CRYPTO", value: 25, color: "#ffd43b" },
        ]
      : [{ label: "CASH", value: 100, color: "#18f27a" }];
    const total = slices.reduce((sum, row) => sum + row.value, 0);
    for (let py = 0; py < 84; py++) {
      for (let px = 0; px < 84; px++) {
        const dx = px - 42;
        const dy = py - 42;
        const r = Math.sqrt(dx * dx + dy * dy);
        if (r < 22 || r > 40) continue;
        let a = Math.atan2(dy, dx) + Math.PI / 2;
        if (a < 0) a += Math.PI * 2;
        const frac = a / (Math.PI * 2);
        let acc = 0;
        let color = slices[0].color;
        for (let i = 0; i < slices.length; i++) {
          acc += slices[i].value / total;
          if (frac <= acc) { color = slices[i].color; break; }
        }
        c.fillStyle = color;
        c.fillRect(68 + px, 16 + py, 1, 1);
      }
    }
    c.fillStyle = "#e8eefc";
    c.font = "11px monospace";
    c.fillText(positions.length ? "CASH / EQUITY / CRYPTO" : "100% CASH", positions.length ? 48 : 78, 118);
  }

  function paintSpark(cv, values, color) {
    const c = cv.getContext("2d");
    c.imageSmoothingEnabled = false;
    c.fillStyle = "#050a14";
    c.fillRect(0, 0, cv.width, cv.height);
    if (!values || values.length < 2) return;
    const min = Math.min.apply(null, values);
    const max = Math.max.apply(null, values);
    const span = Math.max(0.01, max - min);
    c.fillStyle = color || "#18f27a";
    values.forEach((v, i) => {
      const x = (i / (values.length - 1)) * (cv.width - 4);
      const y = cv.height - 4 - ((v - min) / span) * (cv.height - 8);
      c.fillRect(x, y, 3, 3);
    });
  }

  function paintZoomCharts() {
    const cv = document.getElementById("chart-main");
    if (!cv) return;
    const mon = chartMonitor(chartTf === "1m" ? 0 : chartTf === "15m" || chartTf === "1h" ? 2 : 1);
    const feat = cognition().features || {};
    const size = live().size || {};
    const ticker = chartTicker();
    const sizeMatches = String(size.symbol || "").toUpperCase() === ticker;
    const featMatch = String(feat.ticker || cognition().ticker || "").toUpperCase() === ticker;
    const c = cv.getContext("2d");
    c.imageSmoothingEnabled = false;
    c.fillStyle = "#05080f";
    c.fillRect(0, 0, cv.width, cv.height);
    const rawBars = barsForTicker(ticker).length ? barsForTicker(ticker) : (mon.bars || []);
    const bars = rawBars.filter((b) => Number(b.high) > 0 && Number(b.low) > 0 && Number(b.close) > 0);
    const localLv = levelsFromBars(bars);
    if (!bars.length) {
      c.fillStyle = "#ff9f1c";
      c.font = "13px monospace";
      c.fillText("OFFLINE / STALE", 12, 24);
      return;
    }
    const view = bars.slice(-36);
    let minP = Math.min.apply(null, view.map((b) => Number(b.low)));
    let maxP = Math.max.apply(null, view.map((b) => Number(b.high)));
    const lastPx = Number((view[view.length - 1] || {}).close || 0);
    const supportPx = Number((featMatch && feat.support) || localLv.support || 0);
    const resistPx = Number((featMatch && feat.resistance) || localLv.resistance || 0);
    const vwapPx = Number((featMatch && feat.vwap) || localLv.vwap || 0);
    const entryPx = sizeMatches ? size.entry : lastPx;
    const stopPx = sizeMatches ? size.stop : supportPx;
    const targetPx = sizeMatches ? size.target : resistPx;
    [supportPx, resistPx, vwapPx, entryPx, stopPx, targetPx].forEach((v) => {
      const n = Number(v);
      if (n > 0 && lastPx > 0 && Math.abs(n - lastPx) / lastPx <= 0.18) {
        minP = Math.min(minP, n);
        maxP = Math.max(maxP, n);
      }
    });
    const span = Math.max(0.01, maxP - minP);
    const yOf = (p) => 16 + (1 - (Number(p) - minP) / span) * (cv.height - 36);
    const plotW = cv.width - 140;
    const step = plotW / view.length;
    view.forEach((b, i) => {
      const cx = i * step + step / 2;
      const up = Number(b.close) >= Number(b.open);
      c.fillStyle = up ? "#18f27a" : "#ff3b5c";
      c.fillRect(cx, yOf(b.high), 1, Math.max(1, yOf(b.low) - yOf(b.high)));
      c.fillRect(cx - 3, Math.min(yOf(b.open), yOf(b.close)), 6, Math.max(1, Math.abs(yOf(b.close) - yOf(b.open))));
    });
    const labels = [
      [resistPx, "#ff3b5c", "RESISTANCE"],
      [supportPx, "#18f27a", "SUPPORT"],
      [vwapPx, "#ff9f1c", "VWAP"],
      [entryPx, "#22d3ee", "ENTRY"],
      [stopPx, "#ff3b5c", "STOP"],
      [targetPx, "#facc15", "TARGET"],
    ].filter((row) => Number(row[0]) > 0).map((row) => ({ priceY: yOf(row[0]), y: yOf(row[0]), color: row[1], label: row[2] }));
    if (view.length > 2) {
      const y1 = yOf(view[0].close);
      const y2 = yOf(view[view.length - 1].close);
      c.fillStyle = "#18f27a";
      for (let i = 0; i < 24; i++) {
        const t = i / 23;
        c.fillRect(8 + t * (plotW - 16), y1 + (y2 - y1) * t, 3, 1);
      }
      labels.push({ priceY: y2, y: y2, color: "#18f27a", label: "TREND" });
    }
    labels.sort((a, b) => a.y - b.y);
    const gap = 18;
    for (let i = 1; i < labels.length; i++) {
      if (labels[i].y - labels[i - 1].y < gap) labels[i].y = labels[i - 1].y + gap;
    }
    if (labels.length && labels[labels.length - 1].y > cv.height - 16) {
      labels[labels.length - 1].y = cv.height - 16;
      for (let i = labels.length - 2; i >= 0; i--) {
        if (labels[i + 1].y - labels[i].y < gap) labels[i].y = labels[i + 1].y - gap;
      }
    }
    if (labels.length && labels[0].y < 14) {
      labels[0].y = 14;
      for (let i = 1; i < labels.length; i++) {
        if (labels[i].y - labels[i - 1].y < gap) labels[i].y = labels[i - 1].y + gap;
      }
    }
    c.font = "14px monospace";
    labels.forEach((row) => {
      c.fillStyle = row.color;
      for (let x = 4; x < plotW - 8; x += 8) c.fillRect(x, row.priceY, 5, 2);
      c.fillText(row.label, plotW + 8, row.y + 4);
    });
  }

  function paintZoomExtras(id) {
    if (id === "chart") {
      paintZoomCharts();
      const barsBox = document.getElementById("chart-vol-bars");
      const mon = chartMonitor(1);
      const src = barsForTicker(chartTicker()).length ? barsForTicker(chartTicker()) : (mon.bars || []);
      if (barsBox) {
        const vals = src.slice(-16).map((b) => Number(b.volume || 0));
        const maxV = Math.max.apply(null, vals.concat([1]));
        barsBox.innerHTML = (vals.length ? vals : [2, 4, 3, 6, 5, 8]).map((v, i) => {
          const up = Number((src[src.length - vals.length + i] || {}).close || 0) >= Number((src[src.length - vals.length + i] || {}).open || 0);
          return `<span style="height:${Math.max(8, (v / maxV) * 100)}%;background:${up ? "#18f27a" : "#ff3b5c"}"></span>`;
        }).join("");
      }
    }
    if (id === "social") {
      const gauge = zoomBody.querySelector(".gauge-canvas");
      if (gauge) paintGauge(gauge, sentimentScore());
      const barsBox = document.getElementById("social-vol-bars");
      const mentions = ((live().social || {}).mentions || []);
      if (barsBox) {
        const vals = mentions.map((m) => Number(m.count || 0));
        const maxV = Math.max.apply(null, vals.concat([1]));
        barsBox.innerHTML = (vals.length ? vals : [2, 4, 3, 6, 5, 8]).map((v) => `<span style="height:${Math.max(8, (v / maxV) * 100)}%"></span>`).join("");
      }
    }
    if (id === "vet") {
      const pie = zoomBody.querySelector(".pie-canvas");
      if (pie) paintPie(pie);
      zoomBody.querySelectorAll(".seg-bar").forEach((bar) => {
        const n = Number(bar.getAttribute("data-fill") || 0);
        bar.innerHTML = Array.from({ length: 10 }, (_, i) => `<span class="${i < n ? (n > 7 ? "hot" : "on") : ""}"></span>`).join("");
      });
    }
    if (id === "size") {
      zoomBody.querySelectorAll("canvas[data-spark]").forEach((cv) => {
        const bars = ((screenState().bars || {})[cv.getAttribute("data-spark")] || screenState().active_bars || []);
        paintSpark(cv, bars.map((b) => Number(b.close || 0)), "#ffd43b");
      });
    }
  }

  function bindZoomControls() {
    zoomBody.querySelectorAll("[data-tf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        chartTf = btn.getAttribute("data-tf") || "5m";
        renderZoom("chart");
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
      const led = slot.querySelector("[data-role='led']");
      const err = desk.agent_status === "ERROR";
      slot.classList.toggle("agent-error", err);
      if (!led) return;
      led.className = "dock-led" + (err ? " error" : desk.agent_status === "IDLE" || !desk.agent_status ? " wait" : "");
      if (err) {
        let badge = slot.querySelector(".error-badge");
        if (!badge) {
          badge = document.createElement("span");
          badge.className = "error-badge";
          badge.textContent = "ERROR";
          slot.appendChild(badge);
        }
      } else {
        const badge = slot.querySelector(".error-badge");
        if (badge) badge.remove();
      }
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
    renderZoom(id);
  }
  function closeZoom() { zoomDesk = null; zoomRoot.hidden = true; highlightDock(null); }
  function shiftZoom(dir) {
    if (!zoomDesk) return;
    const i = DESK_ORDER.indexOf(zoomDesk);
    openZoom(DESK_ORDER[(i + dir + DESK_ORDER.length) % DESK_ORDER.length]);
  }
  function inspect(id) {
    if (id === "screen") inspectScreen();
    else if (id === "meeting") startMeeting("corner");
    else if (DESK_ORDER.indexOf(id) >= 0) openZoom(id);
  }

  function renderMobileLabels() {
    const box = document.getElementById("floor-mobile-labels");
    if (!box) return;
    box.innerHTML = DESK_ORDER.map((id) => `<button type="button" data-desk="${id}">${CAST[id].num} · ${CAST[id].neon}</button>`).join("");
    box.querySelectorAll("button").forEach((btn) => btn.addEventListener("click", () => openZoom(btn.getAttribute("data-desk"))));
  }

  function frame(now) {
    latest = window.deskState || latest;
    ctx.imageSmoothingEnabled = false;
    stepAgents(now);
    drawRoom(now);
    drawGiantScreen();
    drawMeetingRoom();
    DESK_ORDER.forEach((id) => drawWorkstation(id));
    DESK_ORDER.forEach((id) => drawSpeech(id));
    if (tradeFx.mode === "close" && !tradeFx.win && !reduced()) {
      ctx.globalAlpha = 0.18;
      fill(0, 0, W, H, "#ff3b5c");
      ctx.globalAlpha = 1;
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
    startPaperRun("chart");
    openZoom("chief");
  });
  const fxBtn = document.getElementById("test-trade-fx-btn");
  if (fxBtn) fxBtn.addEventListener("click", () => {
    triggerTradeFx("open");
    setTimeout(() => triggerTradeFx("close", true), 900);
  });
  const meetBtn = document.getElementById("call-meeting-btn");
  if (meetBtn) meetBtn.addEventListener("click", () => startMeeting("demo"));
  document.querySelectorAll("#bot-dock .dock-slot").forEach((slot) => {
    slot.addEventListener("click", () => openZoom(slot.getAttribute("data-desk")));
  });

  window.floorOnState = function (st) {
    latest = st || latest;
    renderMobileLabels();
    refreshDock();
    if (zoomDesk && !zoomRoot.hidden) renderZoom(zoomDesk);
  };
  window.floorOnPipeline = function () { startPaperRun("news"); };
  window.floorInspect = inspect;
  window.floorOpenZoom = openZoom;
  renderMobileLabels();
  refreshDock();
  requestAnimationFrame(frame);
})();
