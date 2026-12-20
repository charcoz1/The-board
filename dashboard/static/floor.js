/* Crisp 16-bit pixel-art trading office: Cray, Alex, AJ, Aiden, Tim, Elijah */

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

  const OUT = "#14121d";
  const OUT2 = "#1b1826";
  const DESK_ORDER = ["news", "social", "chart", "size", "vet", "chief"];
  const CAST = {
    news: { name: "Cray", role: "NEWS", color: "#3dff9a", shirt: "#1d4e89", shirtHi: "#2f6cb0", shirtSh: "#14365e", hair: "#6b3f24", hairHi: "#8a5532", hairSh: "#4a2a16", skin: "#f2d2b6", skinHi: "#ffe6d0", skinSh: "#d4b094", pants: "#1b2233", glasses: true },
    social: { name: "Alex", role: "SOCIAL", color: "#ff9f43", shirt: "#1aa6a6", shirtHi: "#2ec4c4", shirtSh: "#127878", hair: "#e6d08a", hairHi: "#f4e4b0", hairSh: "#c4ae68", skin: "#f2d2b6", skinHi: "#ffe6d0", skinSh: "#d4b094", pants: "#3a2a58", headphones: true },
    chart: { name: "AJ", role: "CHART", color: "#7dffb0", shirt: "#1f8a4c", shirtHi: "#2eae64", shirtSh: "#146338", hair: "#1a1a1a", hairHi: "#333", hairSh: "#0d0d0d", skin: "#f2d2b6", skinHi: "#ffe6d0", skinSh: "#d4b094", pants: "#1b2233", cap: true },
    size: { name: "Aiden", role: "SIZE / RISK", color: "#4cc9ff", shirt: "#c98412", shirtHi: "#e0a02a", shirtSh: "#8a5c0c", hair: "#3b2a1d", hairHi: "#56402c", hairSh: "#241810", skin: "#f2d2b6", skinHi: "#ffe6d0", skinSh: "#d4b094", pants: "#2a2e38", glasses: true, vest: true },
    vet: { name: "Tim", role: "VET", color: "#d4a5ff", shirt: "#7a1f3d", shirtHi: "#9a2d52", shirtSh: "#541428", hair: "#1a120c", hairHi: "#2c2218", hairSh: "#0c0806", skin: "#6b4226", skinHi: "#8a5a38", skinSh: "#4a2c18", pants: "#1b1826", headset: true },
    chief: { name: "Elijah", role: "CHIEF", color: "#ffb347", shirt: "#1d2a4a", shirtHi: "#2c3e68", shirtSh: "#121a30", hair: "#2a1a10", hairHi: "#3e2818", hairSh: "#180e08", skin: "#e0b894", skinHi: "#f0d0b0", skinSh: "#c49a74", pants: "#1b1826", suit: true },
  };
  const desks = {
    news: { x: 28, y: 256, w: 390, role: "NEWS", color: "#3dff9a", monitors: 3, pace: 3700, seatX: 150, seatY: 468 },
    social: { x: 430, y: 256, w: 390, role: "SOCIAL", color: "#ff9f43", monitors: 3, pace: 2900, seatX: 552, seatY: 468 },
    chart: { x: 832, y: 256, w: 430, role: "CHART", color: "#7dffb0", monitors: 3, pace: 5300, seatX: 974, seatY: 468 },
    size: { x: 28, y: 478, w: 390, role: "SIZE", color: "#4cc9ff", monitors: 3, pace: 4400, seatX: 150, seatY: 640 },
    vet: { x: 430, y: 478, w: 390, role: "VET", color: "#d4a5ff", monitors: 3, pace: 6100, seatX: 552, seatY: 640 },
    chief: { x: 848, y: 468, w: 564, role: "CHIEF", color: "#ffb347", monitors: 3, pace: 4900, seatX: 1054, seatY: 636 },
  };
  const MEETING = { x: 20, y: 756, w: 430, h: 136 };
  const MEETING_SEATS = {
    chief: { x: 196, y: 750 },
    news: { x: 40, y: 782 },
    social: { x: 40, y: 828 },
    chart: { x: 352, y: 782 },
    size: { x: 352, y: 828 },
    vet: { x: 196, y: 840 },
  };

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
  let play = { kind: null, from: null, to: null, t: 0, until: 0, nextAt: performance.now() + 14000 + Math.random() * 12000 };
  let runJob = null;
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
      mode: "sit",
      x: desks[id].seatX,
      y: desks[id].seatY,
      path: [],
      pathI: 0,
      frame: 0,
      spin: 0,
      duck: 0,
      bonk: 0,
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

  function bakeChair(boss) {
    const { c, g } = makeSheet(32, 36);
    const back = boss ? "#8a4a22" : "#3a4258";
    const backHi = boss ? "#b86a34" : "#55607a";
    const seat = boss ? "#a85a28" : "#2c3348";
    const seatHi = boss ? "#d08040" : "#454e66";
    outlineRect(g, 8, 1, 16, 14, back);
    rect(g, 10, 3, 12, 3, backHi);
    rect(g, 10, 10, 12, 3, boss ? "#6a3416" : "#242a3a");
    outlineRect(g, 5, 14, 22, 8, seat);
    rect(g, 7, 16, 18, 2, seatHi);
    rect(g, 14, 22, 4, 6, "#6a7184");
    rect(g, 15, 22, 2, 6, "#9aa3b8");
    [[4, 30], [10, 32], [16, 33], [22, 32], [26, 30]].forEach(([wx, wy]) => {
      outlineRect(g, wx, wy, 4, 3, "#2a2e38");
      plot(g, wx + 1, wy + 1, "#8a90a0");
    });
    return c;
  }
  function bakeChairArms(boss) {
    const { c, g } = makeSheet(32, 36);
    const arm = boss ? "#8a4a22" : "#3a4258";
    outlineRect(g, 2, 14, 5, 8, arm);
    outlineRect(g, 25, 14, 5, 8, arm);
    return c;
  }
  function bakeDesk(boss) {
    const { c, g } = makeSheet(boss ? 96 : 80, 28);
    const top = boss ? "#6b3a22" : "#6b3f24";
    const hi = boss ? "#8a4e2c" : "#8a5532";
    const sh = boss ? "#4a2614" : "#4a2a16";
    outlineRect(g, 0, 0, c.width, 10, top);
    rect(g, 2, 2, c.width - 4, 2, hi);
    rect(g, 2, 8, c.width - 4, 2, sh);
    outlineRect(g, 4, 10, 6, 16, sh);
    outlineRect(g, c.width - 10, 10, 6, 16, sh);
    outlineRect(g, 18, 4, 16, 5, "#1a2233");
    rect(g, 20, 5, 12, 1, "#3a465c");
    outlineRect(g, 40, 5, 8, 4, "#2a3348");
    rect(g, 50, 4, 10, 6, "#1a2233");
    outlineRect(g, 64, 3, 6, 6, "#c45f1c");
    rect(g, 65, 4, 4, 2, "#f0a050");
    if (boss) {
      outlineRect(g, 74, 2, 16, 6, "#c9a227");
      rect(g, 76, 4, 12, 2, "#ffe08a");
    }
    return c;
  }
  function bakeMonitor() {
    const { c, g } = makeSheet(28, 26);
    outlineRect(g, 1, 0, 26, 18, "#1a2233");
    rect(g, 3, 2, 22, 14, "#071018");
    rect(g, 12, 18, 4, 5, "#3a4258");
    outlineRect(g, 8, 22, 12, 3, "#2a3348");
    return c;
  }
  function bakeTable() {
    const { c, g } = makeSheet(80, 36);
    outlineRect(g, 4, 4, 72, 18, "#5a3a22");
    rect(g, 6, 6, 68, 3, "#7a5230");
    rect(g, 6, 18, 68, 2, "#3e2614");
    outlineRect(g, 10, 22, 6, 12, "#3e2614");
    outlineRect(g, 64, 22, 6, 12, "#3e2614");
    return c;
  }
  function bakePaper() {
    const { c, g } = makeSheet(10, 8);
    outlineRect(g, 0, 0, 10, 8, "#f4f0d8");
    rect(g, 2, 2, 6, 1, "#1a1208");
    rect(g, 2, 4, 5, 1, "#1a1208");
    return c;
  }
  function bakeBall() {
    const { c, g } = makeSheet(6, 6);
    outlineRect(g, 0, 0, 6, 6, "#f4f0d8");
    plot(g, 2, 2, "#d8d0b0");
    return c;
  }

  function bakeChar(id, pose, frame) {
    const spec = CAST[id];
    const { c, g } = makeSheet(32, 48);
    const walk = pose === "walk" || pose === "run";
    const sit = pose === "sit";
    const legShift = walk ? (frame ? 2 : -2) : 0;
    const armShift = walk ? (frame ? -1 : 1) : 0;
    // hair / cap
    outlineRect(g, 8, 2, 16, 6, spec.hair);
    rect(g, 10, 3, 12, 2, spec.hairHi);
    rect(g, 9, 6, 14, 2, spec.hairSh);
    if (spec.cap) {
      outlineRect(g, 7, 3, 18, 4, "#1f8a4c");
      rect(g, 20, 5, 6, 2, "#146338");
    }
    if (id === "vet") {
      rect(g, 8, 2, 16, 3, spec.hair);
      rect(g, 7, 5, 2, 6, spec.hairSh);
      rect(g, 23, 5, 2, 6, spec.hairSh);
    }
    // head
    outlineRect(g, 9, 7, 14, 12, spec.skin);
    rect(g, 11, 8, 10, 2, spec.skinHi);
    rect(g, 10, 16, 12, 2, spec.skinSh);
    // eyes
    if (spec.glasses) {
      outlineRect(g, 11, 11, 4, 3, "#dce6ff");
      outlineRect(g, 17, 11, 4, 3, "#dce6ff");
      plot(g, 12, 12, "#1a1a1a");
      plot(g, 18, 12, "#1a1a1a");
      rect(g, 15, 12, 2, 1, OUT);
    } else {
      rect(g, 12, 12, 2, 2, "#1a1a1a");
      rect(g, 18, 12, 2, 2, "#1a1a1a");
    }
    plot(g, 15, 15, spec.skinSh);
    if (spec.headphones) {
      outlineRect(g, 6, 10, 3, 8, "#222");
      outlineRect(g, 23, 10, 3, 8, "#222");
      rect(g, 8, 8, 16, 2, "#333");
    }
    if (spec.headset) {
      outlineRect(g, 23, 11, 3, 6, "#222");
      rect(g, 20, 16, 6, 1, "#444");
    }
    // neck + collar
    rect(g, 14, 19, 4, 3, spec.skin);
    outlineRect(g, 10, 21, 12, 3, spec.suit ? "#e8eefc" : spec.shirtHi);
    // torso
    outlineRect(g, 8, 23, 16, 12, spec.shirt);
    rect(g, 10, 24, 12, 2, spec.shirtHi);
    rect(g, 10, 32, 12, 2, spec.shirtSh);
    if (spec.vest) {
      rect(g, 9, 24, 3, 10, "#2a2e38");
      rect(g, 20, 24, 3, 10, "#2a2e38");
    }
    if (spec.suit) {
      rect(g, 15, 24, 2, 10, "#c9a227");
      rect(g, 8, 23, 3, 12, spec.shirtSh);
      rect(g, 21, 23, 3, 12, spec.shirtSh);
    }
    // arms / hands
    outlineRect(g, 4, 24 + armShift, 4, 10, spec.shirt);
    outlineRect(g, 24, 24 - armShift, 4, 10, spec.shirt);
    outlineRect(g, 4, 33 + armShift, 4, 3, spec.skin);
    outlineRect(g, 24, 33 - armShift, 4, 3, spec.skin);
    // legs / shoes
    if (sit) {
      outlineRect(g, 10, 35, 5, 6, spec.pants);
      outlineRect(g, 17, 35, 5, 6, spec.pants);
      outlineRect(g, 9, 40, 7, 3, "#1b1826");
      outlineRect(g, 16, 40, 7, 3, "#1b1826");
    } else {
      outlineRect(g, 10 + (legShift < 0 ? legShift : 0), 35, 5, 9, spec.pants);
      outlineRect(g, 17 + (legShift > 0 ? legShift : 0), 35, 5, 9, spec.pants);
      outlineRect(g, 9 + (legShift < 0 ? legShift : 0), 43, 7, 3, "#1b1826");
      outlineRect(g, 16 + (legShift > 0 ? legShift : 0), 43, 7, 3, "#1b1826");
    }
    return c;
  }

  const SPRITES = { chars: {} };
  function bootSprites() {
    SPRITES.chair = bakeChair(false);
    SPRITES.bossChair = bakeChair(true);
    SPRITES.chairArms = bakeChairArms(false);
    SPRITES.bossArms = bakeChairArms(true);
    SPRITES.desk = bakeDesk(false);
    SPRITES.bossDesk = bakeDesk(true);
    SPRITES.monitor = bakeMonitor();
    SPRITES.table = bakeTable();
    SPRITES.paper = bakePaper();
    SPRITES.ball = bakeBall();
    DESK_ORDER.forEach((id) => {
      SPRITES.chars[id] = {
        sit: bakeChar(id, "sit", 0),
        stand: bakeChar(id, "stand", 0),
        walk0: bakeChar(id, "walk", 0),
        walk1: bakeChar(id, "walk", 1),
        run0: bakeChar(id, "run", 0),
        run1: bakeChar(id, "run", 1),
      };
    });
  }
  bootSprites();

  function blit(sprite, x, y, scale) {
    const s = scale || 3;
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(sprite, px(x), px(y), sprite.width * s, sprite.height * s);
  }
  function importantFinding(id, finding) {
    const textValue = String(finding || "");
    if (id === "news") return /cpi|fed|fomc|earnings|sec |fda|halt|surge|plunge/i.test(textValue);
    if (id === "chart") return /breakout|OFFLINE/i.test(textValue);
    if (id === "vet") return /pass|approve|fail|skip/i.test(textValue);
    if (id === "size") return /red|yellow|risk/i.test(textValue);
    if (id === "social") return /chatter \+[2-9]|chatter \+1\.[5-9]/i.test(textValue);
    return false;
  }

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
    if (session.includes("OPEN") || session.includes("DEMO")) return "OPEN";
    if ((latest.account || {}).market_open) return "OPEN";
    const h = etHour();
    if (h >= 4 && h < 10) return "PRE-MARKET";
    if (h >= 10 && h < 16) return "OPEN";
    if (h >= 16 && h < 20) return "AFTER HOURS";
    return "CLOSED";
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
      return (m.symbol || "BTC") + " S " + Number(lv.support || 0).toFixed(1) + " R " + Number(lv.resistance || 0).toFixed(1) + " VWAP " + Number(lv.vwap || 0).toFixed(1);
    }
    if (id === "size") {
      const meter = ((data.size || {}).risk_meter) || {};
      return "Risk used " + Number(meter.value || 0).toFixed(0) + "% · daily buffer " + Math.max(0, 3 - Number(meter.drawdown_pct || 0)).toFixed(2) + "%";
    }
    if (id === "vet") return (data.vet && (data.vet.summary || data.vet.verdict)) || "Vet checklist pending";
    const t = ((data.chief || {}).ticket) || {};
    const learn = latest.learning_summary || {};
    return "Last " + (t.status || "IDLE") + " " + (t.ticker || "") + " · " + Number(learn.closed_trades || 0) + " closed";
  }

  function pushLog(line, bottom) {
    if (typeof window.pushActivity === "function") window.pushActivity(line, bottom ? { bottom: true } : undefined);
  }

  function aislePath(from, to) {
    return [
      { x: from.x, y: from.y },
      { x: from.x, y: 470 },
      { x: to.x, y: 470 },
      { x: to.x, y: to.y },
    ];
  }

  function startWalk(id, dest, mode) {
    const ag = agents[id];
    ag.mode = mode || "walk";
    ag.path = aislePath({ x: ag.x, y: ag.y }, dest);
    ag.pathI = 0;
  }

  function snapHome(id) {
    const ag = agents[id];
    ag.mode = "sit";
    ag.x = desks[id].seatX;
    ag.y = desks[id].seatY;
    ag.path = [];
    ag.pathI = 0;
  }

  function everyoneHome() {
    DESK_ORDER.forEach(snapHome);
  }

  function startMeeting(trigger) {
    if (meeting.active) return;
    runJob = null;
    cancelPlay();
    papers = [];
    meeting = { active: true, phase: reduced() ? "talk" : "walk", started: performance.now(), speaker: 0, nextSpeak: performance.now() + 400, trigger: trigger || "manual", pipelineAtStart: ((latest.active_pipeline || {}).stage || "IDLE") };
    if (reduced()) {
      DESK_ORDER.forEach((id) => {
        agents[id].mode = "sit";
        agents[id].x = MEETING_SEATS[id].x;
        agents[id].y = MEETING_SEATS[id].y;
      });
    } else {
      DESK_ORDER.forEach((id) => startWalk(id, MEETING_SEATS[id], "walk"));
    }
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
      pushLog("Meeting Note · " + (note.speeches && note.speeches.Cray ? note.speeches.Cray : "desk recap") + " · pending proposals " + pending + " (never auto-applied)", true);
    }).catch(() => {
      pushLog("Meeting Note · desk recap · proposals still require Eli approval", true);
    });
    meeting.active = false;
    meeting.phase = "idle";
    nextMeetingAt = performance.now() + 60 * 60 * 1000;
    if (reduced()) everyoneHome();
    else DESK_ORDER.forEach((id) => startWalk(id, { x: desks[id].seatX, y: desks[id].seatY }, "walk"));
  }

  function interruptMeeting(reasonId) {
    if (!meeting.active) return;
    meeting.active = false;
    meeting.phase = "idle";
    if (reduced()) everyoneHome();
    else DESK_ORDER.forEach((id) => startWalk(id, { x: desks[id].seatX, y: desks[id].seatY }, "run"));
    pushLog((CAST[reasonId] ? CAST[reasonId].name : "Desk") + " sprinted back — live setup");
  }

  function startPaperRun(id) {
    if (id === "chief" || reduced() || lockedSerious() || meeting.active) return;
    if (runJob) return;
    runJob = { id: id, phase: "to", t: 0 };
    startWalk(id, { x: desks.chief.seatX - 40, y: desks.chief.seatY }, "run");
    elijah.state = "SETUP";
    elijah.lookDesk = id;
    elijah.until = performance.now() + 2600;
  }

  function cancelPlay() {
    play.kind = null;
    DESK_ORDER.forEach((id) => { agents[id].spin = 0; agents[id].duck = 0; agents[id].bonk = 0; });
  }

  function maybePlay(now) {
    if (reduced() || lockedSerious() || meeting.active || runJob) {
      if (lockedSerious()) cancelPlay();
      return;
    }
    if (play.kind) {
      play.t += 0.03;
      if (play.kind === "toss" && play.t >= 1) {
        const target = agents[play.to];
        const roll = Math.random();
        if (roll < 0.34) target.duck = now + 700;
        else if (roll < 0.67) target.bonk = now + 700;
        else {
          play.from = play.to;
          play.to = play.from === "news" ? "social" : "news";
          play.t = 0;
          return;
        }
        play.kind = null;
        play.nextAt = now + 16000 + Math.random() * 18000;
      }
      if (play.kind === "spin" && now > play.until) {
        play.kind = null;
        play.nextAt = now + 16000 + Math.random() * 18000;
      }
      if (play.kind === "snack" && play.t >= 1) {
        snapHome(play.from);
        play.kind = null;
        play.nextAt = now + 18000 + Math.random() * 16000;
      }
      return;
    }
    if (now < play.nextAt) return;
    const kinds = ["toss", "spin", "snack", "bump"];
    const kind = kinds[Math.floor(Math.random() * kinds.length)];
    const ids = DESK_ORDER.filter((id) => id !== "chief");
    const a = ids[Math.floor(Math.random() * ids.length)];
    let b = ids[Math.floor(Math.random() * ids.length)];
    if (b === a) b = ids[(ids.indexOf(a) + 1) % ids.length];
    play = { kind: kind, from: a, to: b, t: 0, until: now + 900, nextAt: now + 20000 };
    if (kind === "spin") agents[a].spin = now + 800;
    if (kind === "snack") startWalk(a, { x: desks[b].seatX + 20, y: desks[b].seatY }, "walk");
    if (kind === "bump") agents[a].bonk = now + 500;
  }

  function stepWalkers(now) {
    DESK_ORDER.forEach((id) => {
      const ag = agents[id];
      if (!ag.path.length) return;
      const dest = ag.path[Math.min(ag.pathI, ag.path.length - 1)];
      const speed = ag.mode === "run" ? 4.2 : 2.2;
      const dx = dest.x - ag.x;
      const dy = dest.y - ag.y;
      const dist = Math.hypot(dx, dy);
      if (dist < speed) {
        ag.x = dest.x;
        ag.y = dest.y;
        ag.pathI += 1;
        if (ag.pathI >= ag.path.length) {
          ag.path = [];
          ag.mode = "sit";
        }
      } else {
        ag.x += (dx / dist) * speed;
        ag.y += (dy / dist) * speed;
        ag.frame = Math.floor(now / (ag.mode === "run" ? 90 : 140)) % 2;
      }
    });
    if (meeting.active && meeting.phase === "walk" && DESK_ORDER.every((id) => agents[id].mode === "sit")) {
      meeting.phase = "talk";
      meeting.nextSpeak = now + 200;
    }
    if (runJob) {
      const ag = agents[runJob.id];
      if (runJob.phase === "to" && ag.mode === "sit") {
        runJob.phase = "slap";
        papers.push({ t: 0, x1: ag.x, y1: ag.y, x2: desks.chief.seatX, y2: desks.chief.seatY - 10, slap: true });
        elijah.state = "SETUP";
        setTimeout(() => {
          if (!runJob) return;
          startWalk(runJob.id, { x: desks[runJob.id].seatX, y: desks[runJob.id].seatY }, "run");
          runJob.phase = "back";
        }, 280);
      } else if (runJob.phase === "back" && ag.mode === "sit") {
        runJob = null;
      }
    }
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
            elijah.state = lockedSerious() ? "LOCKED" : "SETUP";
            elijah.lookDesk = id;
            elijah.until = now + 2600;
            if (importantFinding(id, finding)) {
              startPaperRun(id);
              if (meeting.active && meeting.trigger !== "demo" && meeting.trigger !== "corner") interruptMeeting(id);
            }
          }
          pushLog(CAST[id].name + ": " + finding);
        }
      }
      ag.cursor = (ag.cursor + 0.03) % 1;
      ag.scroll = (ag.scroll + 0.012) % 1;
      ag.articleScroll += reduced() ? 0 : 0.18;
      ag.typed = Math.min(5, ag.typed + 0.02);
      ag.vetTick = Math.min(7, ag.vetTick + 0.018);
      if (ag.speech && now > ag.speechUntil) ag.speechAlpha = Math.max(0, ag.speechAlpha - 0.04);
      else if (ag.speech) ag.speechAlpha = Math.min(1, ag.speechAlpha + 0.08);
      if (ag.speechAlpha <= 0 && now > ag.speechUntil) ag.speech = "";
    });
    if (elijah.until && now > elijah.until && elijah.state !== "LOCKED") elijah.state = "IDLE";
    if (tradeFx.until && now > tradeFx.until) tradeFx.mode = null;
    papers.forEach((p) => { p.t = Math.min(1, p.t + 0.03); });
    papers = papers.filter((p) => p.t < 1);
    confetti.forEach((c) => { c.y += c.vy; c.x += c.vx; c.life -= 1; });
    confetti = confetti.filter((c) => c.life > 0);
    if (!reduced()) stepWalkers(now);
    maybePlay(now);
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
    const pipeline = latest.active_pipeline || {};
    if (
      meeting.active &&
      meeting.trigger !== "demo" &&
      meeting.trigger !== "corner" &&
      pipeline.stage &&
      pipeline.stage !== "IDLE" &&
      meeting.pipelineAtStart &&
      pipeline.stage !== meeting.pipelineAtStart
    ) {
      interruptMeeting("chief");
    }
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
        cancelPlay();
        if (meeting.active) interruptMeeting("vet");
        startPaperRun("vet");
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
    if (kind === "open") {
      elijah.state = "LOCKED";
      cancelPlay();
    }
    if (kind === "close" && win) {
      elijah.state = "WIN";
      elijah.until = performance.now() + 1600;
      if (!reduced()) {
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
        play = { kind: "highfive", from: "vet", to: "size", t: 0, until: performance.now() + 900, nextAt: play.nextAt };
      }
    } else if (kind === "close") {
      elijah.state = "LOSS";
      elijah.until = performance.now() + 1400;
    }
    if (typeof window.playDeskSound === "function") window.playDeskSound(kind === "close" && win ? "win" : "ping");
  }
  window.floorTradeFx = triggerTradeFx;
  window.floorCallMeeting = function () { startMeeting("demo"); };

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
    fill(0, 248, W, 6, "#ff4fd8");
    fill(0, 254, W, 4, "#3df0ff");
    for (let y = 258; y < H; y += 16) {
      for (let x = 0; x < W; x += 16) {
        fill(x, y, 16, 16, ((x + y) / 16) % 2 === 0 ? "#3a2a4a" : "#433254");
        fill(x, y, 16, 1, "#2a1e38");
      }
    }
    fill(20, 270, 28, 70, "#4a5568");
    fill(24, 278, 20, 8, "#39ff88");
    fill(40, 40, 240, 120, "#e8eefc");
    fill(40, 40, 240, 2, OUT);
    text("KEY LEVELS", 52, 58, "#1a1208", 11);
    const chart = live().chart || {};
    (chart.monitors || []).slice(0, 3).forEach((m, i) => {
      const lv = m.levels || m;
      text((m.symbol || "") + " S " + Number(lv.support || 0).toFixed(1) + " R " + Number(lv.resistance || 0).toFixed(1), 52, 78 + i * 18, "#1a1208", 10);
    });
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
  }

  function drawGiantScreen() {
    const screen = screenState();
    const big = (screen.desks && screen.desks.big_screen) || {};
    const symbol = big.symbol || screen.active_symbol || "NVDA";
    const bars = big.bars || screen.active_bars || [];
    const price = Number(big.price || (bars.length ? bars[bars.length - 1].close : 0));
    fill(560, 28, 460, 190, "#0a0f18");
    fill(566, 34, 448, 178, "#05080f");
    text(symbol + " · GIANT WALL SCREEN", 576, 50, "#9fffe0", 12);
    const badge = big.source_badge || screen.source_label || (screen.real_data ? "LIVE" : "OFFLINE / STALE");
    text(badge, 860, 50, screen.real_data ? "#39ff88" : "#ffbf3c", 10);
    text(big.price_timestamp || screen.price_timestamp || etNow(), 576, 66, "#8ea0c4", 10);
    drawCandles(bars, 574, 74, 360, 126, {});
    text(price ? price.toFixed(2) : "OFFLINE", 946, 140, screen.real_data ? "#ffbf3c" : "#ff4d6d", 14);
  }

  function drawMonitor(x, y, w, h, glow, active) {
    fill(x + w / 2 - 3, y + h, 6, 16, "#3a4258");
    fill(x + w / 2 - 12, y + h + 14, 24, 5, "#2a3348");
    fill(x - 2, y - 2, w + 4, h + 4, "#1a2233");
    fill(x, y, w, h, active ? "#0b1a14" : "#071018");
    ctx.strokeStyle = active ? "#fff6c2" : (glow || "#3df0ff");
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
  }

  function charSprite(id, ag) {
    const pack = SPRITES.chars[id];
    if (ag.mode === "run") return ag.frame ? pack.run1 : pack.run0;
    if (ag.mode === "walk") return ag.frame ? pack.walk1 : pack.walk0;
    if (ag.mode === "stand") return pack.stand;
    return pack.sit;
  }

  function drawSeated(id) {
    const ag = agents[id];
    const spec = desks[id];
    const boss = id === "chief";
    const sitting = !meeting.active && ag.mode === "sit";
    const atMeeting = meeting.active && ag.mode === "sit";
    const x = sitting ? spec.seatX : ag.x;
    const y = sitting ? spec.seatY : ag.y;
    const duck = agents[id].duck > performance.now() ? 6 : 0;
    const sc = atMeeting ? 2 : 3;
    if (sitting || atMeeting) {
      blit(boss && sitting ? SPRITES.bossChair : SPRITES.chair, x, y - (sc === 3 ? 18 : 10), sc);
      blit(charSprite(id, { mode: "sit", frame: 0 }), x + (sc === 3 ? 16 : 10), y - (sc === 3 ? 96 : 64) + duck, sc);
      blit(boss && sitting ? SPRITES.bossArms : SPRITES.chairArms, x, y - (sc === 3 ? 18 : 10), sc);
      if (sitting) {
        fill(x + 8, y + 70, 78, 16, "#c9a227");
        text(CAST[id].name.toUpperCase(), x + 14, y + 82, "#1a1208", 11);
      }
    } else {
      blit(charSprite(id, ag), x, y - 120 + duck, 3);
    }
    if (agents[id].spin > performance.now()) {
      fill(x + 28, y + 10, 10, 10, "#fff6c2");
    }
    if (agents[id].bonk > performance.now()) {
      text("!", x + 40, y - 110, "#ffbf3c", 16);
    }
    if (hoverId === id) text(CAST[id].name + " · " + CAST[id].role, spec.x + 8, spec.y - 8, "#fff6c2", 12);
  }

  function drawDeskFront(id) {
    const spec = desks[id];
    blit(id === "chief" ? SPRITES.bossDesk : SPRITES.desk, spec.x + 24, spec.y + 108, 3);
  }

  function drawSpeech(id) {
    const ag = agents[id];
    if (!ag.speech || ag.speechAlpha <= 0) return;
    const label = clipText(ag.speech, meeting.active ? 42 : 28);
    const x = (ag.mode === "sit" ? ag.x : ag.x) + 8;
    const y = ag.y - 78;
    ctx.globalAlpha = ag.speechAlpha;
    fill(x, y, Math.min(260, 16 + label.length * 6), 18, "#f4f0d8");
    fill(x, y, Math.min(260, 16 + label.length * 6), 1, OUT);
    text(label, x + 6, y + 13, "#1a1208", 10);
    ctx.globalAlpha = 1;
  }

  function drawNewsDesk() {
    const spec = desks.news;
    const ag = agents.news;
    const news = live().news || {};
    const headlines = news.headlines || [];
    const article = news.article || {};
    const sentiment = news.sentiment || [];
    const mons = [[spec.x, spec.y, 120, 72], [spec.x + 130, spec.y - 6, 140, 78], [spec.x + 280, spec.y, 120, 72]];
    mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    headlines.slice(0, 4).forEach((h, i) => text(clipText(h.title, 16), spec.x + 4, spec.y + 16 + i * 14, "#d7ffe8", 9));
    if (!headlines.length) text("FETCHING RSS", spec.x + 8, spec.y + 40, "#ffbf3c", 9);
    const body = String(article.body || article.title || "Opening live article…");
    (body.match(/.{1,18}/g) || []).slice(0, 6).forEach((ln, i) => text(ln, spec.x + 136, spec.y + 8 + i * 14, "#d7ffe8", 9));
    sentiment.slice(0, 4).forEach((row, i) => text(row.symbol, spec.x + 286, spec.y + 18 + i * 16, "#b8ffd4", 9));
  }

  function drawSocialDesk() {
    const spec = desks.social;
    const ag = agents.social;
    const social = live().social || {};
    const posts = social.posts || [];
    const reddit = social.reddit || [];
    const mentions = social.mentions || [];
    const mons = [[spec.x, spec.y, 120, 72], [spec.x + 130, spec.y - 6, 140, 78], [spec.x + 280, spec.y, 120, 72]];
    mons.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    posts.slice(0, 4).forEach((p, i) => text(clipText((p.source_label || "") + " " + (p.text || ""), 16), spec.x + 4, spec.y + 16 + i * 14, "#ffe0b8", 8));
    if (!posts.length) text("Loading social…", spec.x + 6, spec.y + 40, "#ffbf3c", 9);
    reddit.slice(0, 4).forEach((r, i) => text(clipText((r.source_label || r.subreddit || "") + " " + r.title, 16), spec.x + 134, spec.y + 10 + i * 18, "#f4e4c8", 8));
    const bars = (mentions[0] && mentions[0].bars) || mentions.map((m) => Number(m.count || 0));
    const maxV = Math.max.apply(null, (bars.length ? bars : [1]).concat([1]));
    (bars.length ? bars : [1, 1, 1, 1]).slice(-8).forEach((v, i) => {
      const bh = Math.max(4, (v / maxV) * 56);
      fill(spec.x + 286 + i * 12, spec.y + 74 - bh, 9, bh, "#ff9f43");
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
    const boxes = [[spec.x, spec.y, 130, 74], [spec.x + 140, spec.y - 6, 140, 80], [spec.x + 290, spec.y, 130, 74]];
    boxes.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, ag.monitor === i));
    boxes.forEach((m, i) => {
      const mon = chartMonitor(i);
      drawCandles(mon.bars || [], m[0] + 2, m[1] + 22, m[2] - 4, m[3] - 26, { levels: mon.levels || mon, zoomRecent: 28 });
      text(clipText((mon.label || mon.symbol || "CHART") + " " + (mon.price_timestamp || ""), 22), m[0] + 4, m[1] + 12, "#d7ffe8", 8);
      text(mon.last ? Number(mon.last).toFixed(2) : "OFFLINE", m[0] + 4, m[1] + m[3] - 6, mon.live === false ? "#ffbf3c" : "#fff6c2", 9);
    });
  }

  function drawSizeDesk() {
    const spec = desks.size;
    const size = live().size || {};
    const steps = size.steps || [];
    const meter = size.risk_meter || {};
      drawMonitor(spec.x, spec.y, 180, 78, spec.color, true);
      drawMonitor(spec.x + 190, spec.y - 6, 190, 84, spec.color, false);
    steps.slice(0, 6).forEach((st, i) => {
      text(st.label, spec.x + 8, spec.y + 16 + i * 13, "#9fe7ff", 9);
      text(clipText(st.value, 14), spec.x + 88, spec.y + 16 + i * 13, "#e8eefc", 9);
    });
    const val = Number(meter.value || 0);
    fill(spec.x + 204, spec.y + 28, 160, 14, "#1a2233");
    fill(spec.x + 204, spec.y + 28, Math.max(4, val / 100 * 160), 14, meter.color === "red" ? "#ff4d6d" : "#39ff88");
    text((meter.color || "green").toUpperCase() + " " + val.toFixed(0) + "%", spec.x + 204, spec.y + 62, "#e8eefc", 11);
  }

  function drawVetDesk() {
    const spec = desks.vet;
    const vet = live().vet || {};
      drawMonitor(spec.x, spec.y, 230, 80, spec.color, true);
      drawMonitor(spec.x + 240, spec.y - 4, 150, 84, spec.color, false);
    (vet.items || []).slice(0, 6).forEach((it, i) => {
      const col = it.status === "pass" ? "#39ff88" : it.status === "fail" ? "#ff4d6d" : "#ffbf3c";
      text((it.status === "pass" ? "✓ " : "· ") + clipText(it.label, 24), spec.x + 6, spec.y + 16 + i * 13, col, 9);
    });
    text(vet.verdict || "PENDING", spec.x + 250, spec.y + 36, "#f0ddff", 14);
  }

  function drawChiefDesk() {
    const spec = desks.chief;
    const chief = live().chief || {};
    const ticket = chief.ticket || {};
    const boxes = [[spec.x, spec.y - 4, 140, 72], [spec.x + 150, spec.y - 8, 150, 76], [spec.x + 310, spec.y - 4, 140, 72]];
    boxes.forEach((m, i) => drawMonitor(m[0], m[1], m[2], m[3], spec.color, agents.chief.monitor === i));
    text("ORDER TICKET", spec.x + 6, spec.y + 12, "#ffe7b0", 9);
    text((ticket.side || "—") + " " + (ticket.ticker || ""), spec.x + 6, spec.y + 28, "#fff6c2", 11);
    text((ticket.status || "") + " QTY " + (ticket.qty || 0), spec.x + 6, spec.y + 44, "#e8eefc", 9);
    text("IN " + Number(ticket.entry || 0).toFixed(2), spec.x + 6, spec.y + 58, "#9fffe0", 9);
    const pnl = chief.pnl || {};
    text("LIVE P&L", spec.x + 318, spec.y + 16, "#ffe7b0", 9);
    text("U " + Number(pnl.unrealized || 0).toFixed(2), spec.x + 318, spec.y + 36, "#39ff88", 11);
    fill(spec.x + 470, spec.y + 70, 10, 36, "#c9a227");
    fill(spec.x + 456, spec.y + 62, 36, 10, "#ffe08a");
    fill(spec.x + 500, spec.y + 78, 18, 28, "#1f8a4c");
    fill(spec.x + 504, spec.y + 64, 12, 16, "#39c46a");
    if (elijah.state === "LOCKED") {
      fill(spec.x + 200, spec.y + 20, 70, 16, "#fff6c2");
      text("LOCKED IN", spec.x + 206, spec.y + 32, "#1a1208", 10);
    } else if (elijah.state === "IDLE" && agents.chief.mode === "sit" && !meeting.active) {
      text("feet up", spec.x + 210, spec.y + 28, "#ffe7b0", 9);
    }
  }

  function drawMeetingCorner() {
    fill(MEETING.x, MEETING.y, MEETING.w, MEETING.h, "#2a2038");
    blit(SPRITES.table, MEETING.x + 130, MEETING.y + 28, 2);
    text("MEETING", MEETING.x + 168, MEETING.y + 18, "#ffe7b0", 12);
    if (meeting.active) text("IN SESSION", MEETING.x + 160, MEETING.y + 96, "#39ff88", 11);
  }

  function drawPapers() {
    papers.forEach((p) => {
      const t = p.t;
      const x = p.x1 + (p.x2 - p.x1) * t;
      const y = p.y1 + (p.y2 - p.y1) * t - Math.sin(t * Math.PI) * 40;
      blit(SPRITES.paper, x, y, 3);
    });
    if (play.kind === "toss") {
      const a = desks[play.from];
      const b = desks[play.to];
      const t = play.t;
      const x = a.seatX + (b.seatX - a.seatX) * t;
      const y = a.seatY + (b.seatY - a.seatY) * t - Math.sin(t * Math.PI) * 50;
      blit(SPRITES.ball, x, y, 3);
    }
    if (!reduced()) confetti.forEach((c) => fill(c.x, c.y, 4, 4, c.color));
  }

  function hitTest(mx, my) {
    for (const id of DESK_ORDER) {
      const d = desks[id];
      if (mx >= d.x - 6 && mx <= d.x + d.w && my >= d.y - 36 && my <= d.y + 210) return id;
    }
    if (mx >= 560 && mx <= 1020 && my >= 28 && my <= 218) return "screen";
    if (mx >= 40 && mx <= 280 && my >= 40 && my <= 160) return "whiteboard";
    if (mx >= MEETING.x && mx <= MEETING.x + MEETING.w && my >= MEETING.y && my <= MEETING.y + MEETING.h) return "meeting";
    return null;
  }
  function canvasPoint(ev) {
    const rect = canvas.getBoundingClientRect();
    return { x: ((ev.clientX - rect.left) / rect.width) * W, y: ((ev.clientY - rect.top) / rect.height) * H };
  }
  function tooltipText(id) {
    if (CAST[id]) return CAST[id].name + " · " + CAST[id].role + " desk";
    if (id === "screen") return "Giant Wall Screen · live candles and trade levels";
    if (id === "whiteboard") return "Whiteboard · live support and resistance";
    if (id === "meeting") return "Corner meeting table · real-data team huddle";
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
    zoomTitle.textContent = titles[id] || "LIVE DESK MONITORS";
    let html = "";
    if (id === "news") {
      const news = data.news || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · HEADLINE FEED · ${escapeHtml(news.source)}</h3><div class="zoom-scroll">`;
      (news.headlines || []).forEach((h) => {
        html += `<div class="headline-row"><strong>${escapeHtml(h.title)}</strong><div class="muted-line">${escapeHtml(h.source)} · ${escapeHtml(h.symbol || "")} · ${escapeHtml(h.published || "")}</div></div>`;
      });
      html += `</div></section>`;
      const art = news.article || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · ARTICLE READER</h3><div class="zoom-scroll"><p><strong>${escapeHtml(art.title || "Waiting for article")}</strong></p>`;
      (art.key_lines || []).forEach((ln) => { html += `<div class="key-line">${escapeHtml(ln)}</div>`; });
      html += `<p>${escapeHtml(art.body || "")}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · SENTIMENT</h3><div class="zoom-scroll">`;
      (news.sentiment || []).forEach((row) => { html += `<div class="headline-row"><strong>${escapeHtml(row.symbol)}</strong> ${Number(row.score || 0)}</div>`; });
      html += `</div></section>`;
    } else if (id === "social") {
      const social = data.social || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · STOCKTWITS · ${escapeHtml(social.source)}</h3><div class="zoom-scroll">`;
      (social.posts || []).forEach((p) => {
        html += `<div class="post-row"><strong>@${escapeHtml(p.handle)}</strong><div>${escapeHtml(p.text)}</div><div class="muted-line">${escapeHtml(p.source_label || p.source)} · ${escapeHtml(p.created_at)}</div></div>`;
      });
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 2 · COMMUNITY · ${escapeHtml(social.reddit_source)}</h3><div class="zoom-scroll">`;
      (social.reddit || []).forEach((r) => {
        html += `<div class="reddit-row"><span class="upvote-badge">▲ ${Number(r.upvotes || 0)}</span> ${escapeHtml(r.source_label || ("r/" + r.subreddit))}<div><strong>${escapeHtml(r.title)}</strong></div></div>`;
      });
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
          <p>Support ${Number((mon.levels || mon).support || 0).toFixed(4)} · Resistance ${Number((mon.levels || mon).resistance || 0).toFixed(4)} · VWAP ${Number((mon.levels || mon).vwap || 0).toFixed(4)}</p></div></section>`;
      });
    } else if (id === "size") {
      const size = data.size || {};
      const meter = size.risk_meter || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · LIVE CALCULATOR</h3><div class="zoom-scroll">`;
      (size.steps || []).forEach((st) => { html += `<div class="headline-row"><strong>${escapeHtml(st.label)}</strong> ${escapeHtml(st.value)}</div>`; });
      html += `<p>ATR ${Number(size.atr || 0).toFixed(4)} · 1% risk $${Number(size.risk_dollars || 0).toFixed(2)}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · RISK METER</h3><div class="zoom-scroll"><p>${escapeHtml(((meter.color || "green").toUpperCase()))} ${Number(meter.value || 0).toFixed(1)}%</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · SIZE OUTPUT</h3><div class="zoom-scroll"><p>${escapeHtml(size.size_label || "")}</p></div></section>`;
    } else if (id === "vet") {
      const vet = data.vet || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · CHECKLIST</h3><div class="zoom-scroll">`;
      (vet.items || []).forEach((it) => { html += `<div class="check-row"><strong>${escapeHtml(it.label)}</strong><div>${escapeHtml(it.observed)}</div><div class="muted-line">${escapeHtml(it.reason)}</div></div>`; });
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 2 · VERDICT</h3><div class="zoom-scroll"><p>${escapeHtml(vet.verdict || "")}</p><p>${escapeHtml(vet.summary || "")}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 3 · INPUTS</h3><div class="zoom-scroll"><p>Pass ${vet.pass_count || 0} / ${vet.total || 6}</p></div></section>`;
    } else if (id === "chief") {
      const chief = data.chief || {};
      const t = chief.ticket || {};
      const pnl = chief.pnl || {};
      html += `<section class="zoom-monitor"><h3>MONITOR 1 · ORDER TICKET</h3><div class="zoom-scroll"><p><strong>${escapeHtml(t.side)} ${escapeHtml(t.ticker)}</strong> · ${escapeHtml(t.status)}</p><p>Qty ${escapeHtml(t.qty)} · Entry ${Number(t.entry || 0).toFixed(4)}</p><p>Stop ${Number(t.stop || 0).toFixed(4)} · Target ${Number(t.target || 0).toFixed(4)}</p></div></section>`;
      html += `<section class="zoom-monitor"><h3>MONITOR 2 · POSITIONS</h3><div class="zoom-scroll">`;
      (chief.positions || []).forEach((p) => { html += `<div class="pos-row"><strong>${escapeHtml(p.symbol)}</strong> ${escapeHtml(p.qty)}</div>`; });
      if (!(chief.positions || []).length) html += `<p>No open positions on the live/paper book.</p>`;
      html += `</div></section><section class="zoom-monitor"><h3>MONITOR 3 · P&amp;L</h3><div class="zoom-scroll"><p>Unrealized ${Number(pnl.unrealized || 0).toFixed(2)}</p><p>Equity $${Number(pnl.equity || 0).toLocaleString()}</p></div></section>`;
    }
    zoomBody.innerHTML = html;
    if (id === "chart") paintZoomCharts();
  }

  function paintZoomCharts() {
    zoomBody.querySelectorAll("canvas.zoom-chart").forEach((cv) => {
      const mon = chartMonitor(Number(cv.getAttribute("data-idx") || 0));
      const c = cv.getContext("2d");
      c.imageSmoothingEnabled = false;
      c.fillStyle = "#05080f";
      c.fillRect(0, 0, cv.width, cv.height);
      const bars = mon.bars || [];
      if (!bars.length) {
        c.fillStyle = "#ffbf3c";
        c.font = "13px 'Share Tech Mono', monospace";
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
        c.fillStyle = Number(b.close) >= Number(b.open) ? "#39ff88" : "#ff4d6d";
        c.fillRect(cx - 3, Math.min(yOf(b.open), yOf(b.close)), 6, Math.max(1, Math.abs(yOf(b.close) - yOf(b.open))));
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
    else if (id === "meeting") startMeeting("corner");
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
    drawRoom();
    drawGiantScreen();
    drawMeetingCorner();
    drawNewsDesk();
    drawSocialDesk();
    drawChartDesk();
    drawSizeDesk();
    drawVetDesk();
    drawChiefDesk();
    DESK_ORDER.forEach((id) => drawDeskFront(id));
    DESK_ORDER.forEach((id) => drawSeated(id));
    DESK_ORDER.forEach((id) => drawSpeech(id));
    drawPapers();
    if (tradeFx.mode === "close" && !tradeFx.win && !reduced()) {
      ctx.globalAlpha = 0.18;
      fill(0, 0, W, H, "#ff4d6d");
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

  window.floorOnState = function (st) {
    latest = st || latest;
    renderMobileLabels();
    if (zoomDesk && !zoomRoot.hidden) renderZoom(zoomDesk);
  };
  window.floorOnPipeline = function () { startPaperRun("news"); };
  window.floorInspect = inspect;
  window.floorOpenZoom = openZoom;
  requestAnimationFrame(frame);
})();
