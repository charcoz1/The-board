/* Trading City HQ — 2400×1500 living nocturnal financial city with camera pan/zoom. */

(function () {
  const WORLD_W = 2400;
  const WORLD_H = 1500;
  const MIN_ZOOM = 0.32;
  const MAX_ZOOM = 2.2;

  const BUILDINGS = {
    scanner: { id: "volume_scanner", x: 150, y: 330, w: 390, h: 530, color: "#22d3ee", title: "VOLUME SCANNER TOWER" },
    capitol: { id: "skeptic", x: 930, y: 200, w: 540, h: 500, color: "#fbbf24", title: "THE CAPITOL" },
    exchange: { id: "alpaca", x: 1880, y: 340, w: 380, h: 510, color: "#3b82f6", title: "ALPACA EXCHANGE" },
    catalyst: { id: "news_catalyst", x: 190, y: 980, w: 450, h: 400, color: "#c084fc", title: "CATALYST NEWSROOM HQ" },
    tactician: { id: "tactician", x: 1480, y: 980, w: 450, h: 400, color: "#f59e0b", title: "TACTICIAN WAR ROOM" },
    memory: { id: "memory", x: 980, y: 990, w: 250, h: 300, color: "#a78bfa", title: "AI MEMORY VAULT" },
  };

  const LANDMARKS = {
    capitol: { key: "capitol", x: 930, y: 200, w: 540, h: 500, title: "Capitol / President" },
    scanner: { key: "scanner", x: 150, y: 330, w: 390, h: 530, title: "Volume Scanner Tower" },
    catalyst: { key: "catalyst", x: 190, y: 980, w: 450, h: 400, title: "Catalyst Newsroom" },
    tactician: { key: "tactician", x: 1480, y: 980, w: 450, h: 400, title: "Tactician War Room" },
    exchange: { key: "exchange", x: 1880, y: 340, w: 380, h: 510, title: "Alpaca Exchange" },
    memory: { key: "memory", x: 980, y: 990, w: 250, h: 300, title: "AI Memory Vault" },
    plaza: { key: "plaza", x: 860, y: 700, w: 520, h: 160, title: "Bull & Bear Plaza" },
    stalls: { key: "stalls", x: 548, y: 868, w: 250, h: 100, title: "Wall St. Coffee & Ramen" },
    monorail: { key: "monorail", x: 80, y: 232, w: 2240, h: 58, title: "Maglev Monorail" },
    harbor: { key: "harbor", x: 0, y: 1456, w: 2400, h: 44, title: "Waterfront Harbor" },
  };

  const JUMPS = {
    overview: { x: 1200, y: 760, zoom: 0.55 },
    capitol: { x: 1200, y: 575, zoom: 1.85 },
    scanner: { x: 345, y: 690, zoom: 1.9 },
    catalyst: { x: 415, y: 1235, zoom: 1.9 },
    tactician: { x: 1705, y: 1235, zoom: 1.9 },
    exchange: { x: 2070, y: 680, zoom: 1.7 },
    memory: { x: 1105, y: 1140, zoom: 1.7 },
    plaza: { x: 1120, y: 790, zoom: 1.55 },
    stalls: { x: 700, y: 920, zoom: 1.95 },
    monorail: { x: 1200, y: 260, zoom: 1.35 },
    harbor: { x: 1200, y: 1460, zoom: 1.45 },
  };

  const ROADS_H = [
    { y: 292, h: 78 },
    { y: 868, h: 92 },
    { y: 1392, h: 78 },
  ];
  const ROADS_V = [
    { x: 78, w: 78 },
    { x: 668, w: 78 },
    { x: 1162, w: 78 },
    { x: 1768, w: 78 },
    { x: 2268, w: 78 },
  ];

  const city = {
    t: 0,
    lastTs: 0,
    packets: [],
    beams: [],
    sparks: [],
    cars: [],
    stars: [],
    lastStage: "IDLE",
    dragging: false,
    lastPtr: null,
    pinchDist: 0,
    keys: {},
    hoverJump: "overview",
    sim: null,
    pedestrians: [],
    boats: [],
    rain: [],
    steam: [],
    atmosphere: "CLEAR",
    reducedMotion: false,
    inspector: null,
    pointerDown: null,
    dragged: false,
    chopper: { x: 2068, y: 318, flying: false, t: 0, rotor: 0 },
    monorailX: 120,
    lessonPulse: 0,
    lastLessonCount: 0,
  };

  const cam = { x: 1200, y: 760, zoom: 0.55, tx: 1200, ty: 760, tz: 0.55 };

  function clamp(v, a, b) {
    return Math.max(a, Math.min(b, v));
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function hash(n) {
    const x = Math.sin(n * 127.1) * 43758.5453;
    return x - Math.floor(x);
  }

  function liveDesk() {
    return window.deskState || {};
  }

  function desk() {
    if (city.sim && city.sim.active) return city.sim.state;
    return liveDesk();
  }

  function marketClosed() {
    const acct = liveDesk().account || {};
    const mode = liveDesk().mode || "DEMO";
    return mode !== "DEMO" && !acct.market_open;
  }

  function agentBusy(name) {
    if (city.sim && city.sim.active) {
      return city.sim.activeAgent === name || city.sim.stage === "IDLE";
    }
    const ag = (liveDesk().agents || {})[name] || {};
    if (["SCANNING", "ANALYZING", "COMPUTING", "DELIBERATING"].includes(ag.state)) return true;
    return true;
  }

  function typingRate(name) {
    if (city.sim && city.sim.active && city.sim.activeAgent === name) return 22;
    const ag = (liveDesk().agents || {})[name] || {};
    if (["SCANNING", "ANALYZING", "COMPUTING", "DELIBERATING"].includes(ag.state)) return 18;
    return marketClosed() ? 6 : 8;
  }

  function bubbleText(id) {
    const state = desk();
    const p = state.active_pipeline || {};
    const agents = state.agents || {};
    if (city.sim && city.sim.active && city.sim.bubbles[id]) return city.sim.bubbles[id];
    if (marketClosed() && !(city.sim && city.sim.active)) {
      if (id === "skeptic") return "Market closed — standing by for US open";
      return "Monitoring watchlist";
    }
    if (id === "volume_scanner") {
      const a = p.anomaly;
      const ag = agents.volume_scanner || {};
      if (a && a.symbol) return "Scanning " + a.symbol + ": RVOL " + Number(a.relative_volume).toFixed(1) + "x";
      if (ag.active_symbol) return "Scanning " + ag.active_symbol + "...";
      return ag.last_summary || "Scanning watchlist for RVOL spikes";
    }
    if (id === "news_catalyst") {
      const c = p.catalyst;
      const ag = agents.news_catalyst || {};
      if (c && c.symbol) {
        const sent = Number(c.sentiment_score || 0);
        const sign = sent >= 0 ? "+" : "";
        if (c.catalyst_category === "earnings") return "Earnings beat " + sign + sent.toFixed(2) + " sentiment";
        return "Reading " + c.symbol + " " + (c.catalyst_category || "news");
      }
      if (ag.active_symbol) return "Checking " + ag.active_symbol + " catalyst...";
      return "Awaiting scanner handoff";
    }
    if (id === "tactician") {
      const pl = p.plan;
      if (pl) {
        return (
          "Entry $" + Number(pl.entry_price).toFixed(2) +
          " | SL $" + Number(pl.stop_loss).toFixed(2) +
          " | R:R " + Number(pl.risk_reward_ratio).toFixed(1)
        );
      }
      const ag = agents.tactician || {};
      if (ag.active_symbol) return "Planning " + ag.active_symbol + " entry/SL/TP";
      return "Awaiting catalyst handoff";
    }
    if (id === "skeptic") {
      const v = p.verdict;
      if (v && p.symbol) {
        if (v.command === "BUY" || v.command === "SELL") {
          return "APPROVED: " + v.command + " " + p.symbol + " (" + v.confidence + "%)";
        }
        return "SKIP " + p.symbol + " (" + v.confidence + "%)";
      }
      const ag = agents.skeptic || {};
      if (ag.active_symbol) return "Deliberating " + ag.active_symbol + "...";
      return "President standing by";
    }
    return "";
  }

  function seedWorld() {
    city.stars = [];
    for (let i = 0; i < 160; i++) {
      city.stars.push({
        x: hash(i + 1) * WORLD_W,
        y: hash(i + 9) * 280,
        r: 0.4 + hash(i + 3) * 1.4,
        p: hash(i + 7) * Math.PI * 2,
      });
    }
    city.cars = [];
    const lanes = [
      { axis: "h", y: 318, dir: 1, speed: 46 },
      { axis: "h", y: 348, dir: -1, speed: 38 },
      { axis: "h", y: 896, dir: 1, speed: 52 },
      { axis: "h", y: 932, dir: -1, speed: 41 },
      { axis: "h", y: 1418, dir: 1, speed: 36 },
      { axis: "h", y: 1446, dir: -1, speed: 44 },
      { axis: "v", x: 104, dir: 1, speed: 40 },
      { axis: "v", x: 134, dir: -1, speed: 34 },
      { axis: "v", x: 694, dir: 1, speed: 42 },
      { axis: "v", x: 1188, dir: -1, speed: 39 },
      { axis: "v", x: 1794, dir: 1, speed: 37 },
      { axis: "v", x: 2294, dir: -1, speed: 43 },
    ];
    lanes.forEach((lane, i) => {
      for (let k = 0; k < 3; k++) {
        city.cars.push({
          axis: lane.axis,
          x: lane.axis === "h" ? hash(i * 10 + k) * WORLD_W : lane.x,
          y: lane.axis === "v" ? hash(i * 10 + k + 2) * WORLD_H : lane.y,
          dir: lane.dir,
          speed: lane.speed + k * 4,
          color: k === 0 ? "#67e8f9" : k === 1 ? "#fbbf24" : "#f472b6",
          van: k === 2,
        });
      }
    });
    city.pedestrians = [];
    for (let i = 0; i < 18; i++) {
      city.pedestrians.push({
        x: 80 + hash(i + 21) * 2200,
        y: i % 2 ? 868 : 1390,
        dir: i % 3 === 0 ? -1 : 1,
        speed: 18 + (i % 5) * 3,
        item: i % 2 ? "case" : "coffee",
        hue: i % 3 === 0 ? "#67e8f9" : i % 3 === 1 ? "#fbbf24" : "#f9a8d4",
      });
    }
    city.boats = [
      { x: 180, y: 1476, speed: 28, color: "#67e8f9" },
      { x: 920, y: 1482, speed: 22, color: "#fbbf24" },
      { x: 1680, y: 1474, speed: 34, color: "#a78bfa" },
    ];
    city.rain = [];
    for (let i = 0; i < 90; i++) {
      city.rain.push({
        x: hash(i + 40) * WORLD_W,
        y: hash(i + 80) * WORLD_H,
        len: 8 + hash(i + 3) * 10,
        speed: 220 + hash(i + 11) * 140,
      });
    }
    city.steam = [];
  }

  function canvasMetrics(canvas) {
    const wrap = canvas.parentElement;
    const cssW = Math.max(wrap ? wrap.clientWidth : 0, canvas.clientWidth, 320);
    const cssH = Math.max(wrap ? wrap.clientHeight : 0, canvas.clientHeight, 420);
    return { cssW, cssH };
  }

  function screenToWorld(sx, sy, viewW, viewH) {
    return {
      x: cam.x + (sx - viewW / 2) / cam.zoom,
      y: cam.y + (sy - viewH / 2) / cam.zoom,
    };
  }

  function fitZoom() {
    const viewW = city.viewW || 1200;
    const viewH = city.viewH || 640;
    return clamp(Math.min(viewW / WORLD_W, viewH / WORLD_H) * 0.98, MIN_ZOOM, 0.85);
  }

  function clampCamera() {
    const viewW = city.viewW || 1200;
    const viewH = city.viewH || 640;
    // Clamp destination against target zoom so close-up jumps are not pulled
    // back toward the overview while the camera is still lerping in.
    const zoom = Math.max(cam.tz || cam.zoom, MIN_ZOOM);
    const halfW = viewW / (2 * zoom);
    const halfH = viewH / (2 * zoom);
    if (halfW * 2 >= WORLD_W) cam.tx = WORLD_W / 2;
    else cam.tx = clamp(cam.tx, halfW, WORLD_W - halfW);
    if (halfH * 2 >= WORLD_H) cam.ty = WORLD_H / 2;
    else cam.ty = clamp(cam.ty, halfH, WORLD_H - halfH);
    cam.tz = clamp(cam.tz, Math.min(MIN_ZOOM, fitZoom()), MAX_ZOOM);
  }

  function jumpTo(name, instant) {
    const key = name && JUMPS[name] ? name : "overview";
    const j = JUMPS[key];
    cam.tx = key === "overview" ? WORLD_W / 2 : j.x;
    cam.ty = key === "overview" ? WORLD_H / 2 : j.y;
    cam.tz = key === "overview" ? fitZoom() : j.zoom;
    if (instant !== false) {
      cam.x = cam.tx;
      cam.y = cam.ty;
      cam.zoom = cam.tz;
    }
    city.hoverJump = name;
    document.querySelectorAll(".city-jump-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-jump") === key);
    });
  }

  window.cityJumpTo = jumpTo;

  function announceCity(message) {
    const live = document.getElementById("city-live-status");
    if (live && message) live.textContent = message;
  }

  function inspectorCopy(key) {
    const state = desk();
    const agents = state.agents || {};
    const learn = state.learning_summary || liveDesk().learning_summary || {};
    const p = state.active_pipeline || {};
    if (key === "memory") {
      const lessons = (learn.recent_lessons || []).slice(0, 3).join(" · ") || "Awaiting first closed-trade lesson";
      return {
        title: "AI Memory Vault",
        lines: [
          "Learned lessons: " + (learn.total_lessons || 0),
          "Market regime: " + (learn.market_regime || "QUIET"),
          "Adaptation score: " + (learn.adaptation_score || 0),
          lessons,
        ],
      };
    }
    if (key === "plaza") {
      return {
        title: "Bull & Bear Neon Plaza",
        lines: [
          "Cyber-bull and cyber-bear statues watching the tape.",
          "Holographic fountain is live. Traders with briefcases and coffee are on the sidewalks.",
          "Desk win rate: " + Number((state.stats || {}).win_rate_pct || 0).toFixed(1) + "%",
        ],
      };
    }
    if (key === "stalls") {
      return {
        title: "Wall St. Coffee & Late-Night Ramen",
        lines: [
          "24/7 coffee cart steaming on the west corner.",
          "Late-night ramen stand glowing on the east curb.",
          "City session: " + ((state.account || {}).market_session || "DEMO_LIVE"),
        ],
      };
    }
    if (key === "monorail") {
      return {
        title: "Elevated Maglev Monorail",
        lines: [
          "Neon transit looping the upper skyline with lit windows.",
          "Station stops: Scanner, Capitol, Exchange.",
          "Active ticker: " + (p.symbol || state.tape_symbol || "NVDA"),
        ],
      };
    }
    if (key === "harbor") {
      return {
        title: "Waterfront Harbor",
        lines: [
          "Dark-blue harbor with reflected neon and cruising boats.",
          "Equity: $" + Number((state.account || {}).equity || 0).toLocaleString(),
        ],
      };
    }
    const map = {
      capitol: ["skeptic", "Capitol / President"],
      scanner: ["volume_scanner", "Volume Scanner Tower"],
      catalyst: ["news_catalyst", "Catalyst Newsroom"],
      tactician: ["tactician", "Tactician War Room"],
      exchange: ["alpaca", "Alpaca Exchange"],
    };
    const pair = map[key] || ["skeptic", "Landmark"];
    const ag = agents[pair[0]] || {};
    const lines = [
      "Status: " + (ag.state || (key === "exchange" ? "READY" : "IDLE")),
      "Thought: " + (ag.last_summary || bubbleText(pair[0] === "alpaca" ? "skeptic" : pair[0]) || "Standing by"),
      "Symbol: " + (ag.active_symbol || p.symbol || "---"),
    ];
    if (key === "capitol" && p.verdict) {
      lines.push("Verdict: " + p.verdict.command + " (" + p.verdict.confidence + "%)");
    }
    if (key === "exchange") {
      const exec = p.execution || {};
      lines.push(exec.executed ? "Last fill: " + (exec.order_id || "FILLED") : "No live fill this cycle");
    }
    return { title: pair[1], lines: lines };
  }

  function openInspector(key, silent) {
    const copy = inspectorCopy(key);
    city.inspector = key;
    const panel = document.getElementById("city-inspector");
    const title = document.getElementById("inspector-title");
    const body = document.getElementById("inspector-body");
    if (!panel || !title || !body) return;
    title.textContent = copy.title;
    body.innerHTML = copy.lines.map((line) => "<p>" + line + "</p>").join("");
    panel.hidden = false;
    if (!silent) announceCity(copy.title + " inspector opened");
  }

  function closeInspector() {
    city.inspector = null;
    const panel = document.getElementById("city-inspector");
    if (panel) panel.hidden = true;
  }

  function inspectLandmark(key, instant) {
    if (JUMPS[key]) jumpTo(key, instant === true);
    openInspector(key);
    const wrap = document.getElementById("city-canvas-wrap");
    if (wrap && wrap.scrollIntoView) wrap.scrollIntoView({ block: "nearest", behavior: city.reducedMotion ? "auto" : "smooth" });
  }

  window.cityInspect = inspectLandmark;

  function hitLandmark(wx, wy) {
    const keys = Object.keys(LANDMARKS);
    for (let i = keys.length - 1; i >= 0; i--) {
      const lm = LANDMARKS[keys[i]];
      if (wx >= lm.x && wx <= lm.x + lm.w && wy >= lm.y && wy <= lm.y + lm.h) return lm.key;
      if (lm.key === "stalls" && wx >= 1640 && wx <= 1860 && wy >= 868 && wy <= 968) return "stalls";
    }
    return null;
  }

  window.cityOnLearning = function (learn) {
    const count = Number((learn && learn.total_lessons) || 0);
    if (count > city.lastLessonCount) city.lessonPulse = 1;
    city.lastLessonCount = count;
    if (city.inspector === "memory") openInspector("memory");
  };

  function spawnCourier(fromKey, toKey, color, symbol) {
    const a = BUILDINGS[fromKey];
    const b = BUILDINGS[toKey];
    if (!a || !b) return;
    city.packets.push({
      x: a.x + a.w / 2,
      y: a.y + a.h - 8,
      tx: b.x + b.w / 2,
      ty: b.y + b.h - 8,
      progress: 0,
      color: color,
      symbol: symbol || "",
    });
  }

  window.cityOnPipeline = function (pipeline) {
    if (city.sim && city.sim.active) return;
    const stage = pipeline && pipeline.stage;
    if (!stage || stage === city.lastStage) {
      if (stage === "SKEPTIC_VERDICT" && pipeline.execution && pipeline.execution.executed) {
        city.beams.push({
          progress: 0,
          color: pipeline.verdict && pipeline.verdict.command === "SELL" ? "#ff4d6d" : "#00f59b",
        });
      }
      return;
    }
    city.lastStage = stage;
    const symbol = pipeline.symbol || "";
    if (stage === "VOLUME_SCANNER") spawnCourier("scanner", "catalyst", "#22d3ee", symbol);
    if (stage === "NEWS_CATALYST") spawnCourier("catalyst", "tactician", "#c084fc", symbol);
    if (stage === "TACTICIAN") spawnCourier("tactician", "capitol", "#fbbf24", symbol);
    if (stage === "SKEPTIC_VERDICT" && pipeline.execution && pipeline.execution.executed) {
      spawnCourier("capitol", "exchange", "#00f59b", symbol);
      city.beams.push({
        progress: 0,
        color: pipeline.verdict && pipeline.verdict.command === "SELL" ? "#ff4d6d" : "#00f59b",
      });
      launchChopper();
    }
  };

  function launchChopper() {
    city.chopper.flying = true;
    city.chopper.t = 0;
    city.chopper.x = 2068;
    city.chopper.y = 318;
  }

  function startVisualSim() {
    const badge = document.getElementById("city-sim-badge");
    if (badge) badge.hidden = false;
    city.sim = {
      active: true,
      t0: performance.now(),
      stage: "VOLUME_SCANNER",
      activeAgent: "volume_scanner",
      bubbles: {
        volume_scanner: "Scanning NVDA: RVOL 3.6x",
        news_catalyst: "Awaiting scanner handoff",
        tactician: "Awaiting catalyst handoff",
        skeptic: "President standing by",
      },
      state: {
        mode: "DEMO",
        account: liveDesk().account || { equity: 100000, market_open: true },
        agents: liveDesk().agents || {},
        volume_feed: liveDesk().volume_feed || [{ symbol: "NVDA", relative_volume: 3.6 }],
        decisions: liveDesk().decisions || [],
        tape_symbol: "NVDA",
        active_pipeline: {
          symbol: "NVDA",
          stage: "VOLUME_SCANNER",
          anomaly: { symbol: "NVDA", relative_volume: 3.6, vwap_deviation_pct: 1.1 },
          catalyst: null,
          plan: null,
          verdict: null,
          execution: null,
        },
      },
    };
    jumpTo("scanner");
  }

  function tickVisualSim(now) {
    if (!city.sim || !city.sim.active) return;
    const elapsed = (now - city.sim.t0) / 1000;
    const sim = city.sim;
    const p = sim.state.active_pipeline;
    if (elapsed < 2.2) {
      sim.stage = "VOLUME_SCANNER";
      sim.activeAgent = "volume_scanner";
      p.stage = "VOLUME_SCANNER";
    } else if (elapsed < 3.0) {
      if (sim.stage !== "COURIER_1") {
        sim.stage = "COURIER_1";
        spawnCourier("scanner", "catalyst", "#22d3ee", "NVDA");
        jumpTo("overview");
      }
    } else if (elapsed < 5.4) {
      if (sim.stage !== "NEWS_CATALYST") {
        sim.stage = "NEWS_CATALYST";
        sim.activeAgent = "news_catalyst";
        p.stage = "NEWS_CATALYST";
        p.catalyst = { symbol: "NVDA", catalyst_category: "earnings", sentiment_score: 0.82, is_verified_catalyst: true };
        sim.bubbles.news_catalyst = "Earnings beat +0.82 sentiment";
        jumpTo("catalyst");
      }
    } else if (elapsed < 6.2) {
      if (sim.stage !== "COURIER_2") {
        sim.stage = "COURIER_2";
        spawnCourier("catalyst", "tactician", "#c084fc", "NVDA");
        jumpTo("overview");
      }
    } else if (elapsed < 8.6) {
      if (sim.stage !== "TACTICIAN") {
        sim.stage = "TACTICIAN";
        sim.activeAgent = "tactician";
        p.stage = "TACTICIAN";
        p.plan = { entry_price: 142.5, stop_loss: 140.1, take_profit: 148.26, risk_reward_ratio: 2.4 };
        sim.bubbles.tactician = "Entry $142.50 | SL $140.10 | R:R 2.4";
        jumpTo("tactician");
      }
    } else if (elapsed < 9.4) {
      if (sim.stage !== "COURIER_3") {
        sim.stage = "COURIER_3";
        spawnCourier("tactician", "capitol", "#fbbf24", "NVDA");
        jumpTo("overview");
      }
    } else if (elapsed < 11.2) {
      if (sim.stage !== "SKEPTIC_VERDICT") {
        sim.stage = "SKEPTIC_VERDICT";
        sim.activeAgent = "skeptic";
        p.stage = "SKEPTIC_VERDICT";
        p.verdict = { command: "BUY", confidence: 86 };
        p.execution = { executed: true };
        sim.bubbles.skeptic = "APPROVED: BUY NVDA (86%)";
        jumpTo("capitol");
      }
    } else if (elapsed < 13.4) {
      if (sim.stage !== "EXECUTE") {
        sim.stage = "EXECUTE";
        spawnCourier("capitol", "exchange", "#00f59b", "NVDA");
        city.beams.push({ progress: 0, color: "#00f59b" });
        launchChopper();
        jumpTo("exchange");
      }
    } else {
      sim.active = false;
      const badge = document.getElementById("city-sim-badge");
      if (badge) badge.hidden = true;
      jumpTo("overview");
    }
  }

  function drawSky(ctx) {
    const sky = ctx.createLinearGradient(0, 0, 0, WORLD_H);
    sky.addColorStop(0, "#050816");
    sky.addColorStop(0.22, "#0c1430");
    sky.addColorStop(0.55, "#10182c");
    sky.addColorStop(1, "#070b16");
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, WORLD_W, WORLD_H);

    city.stars.forEach((s) => {
      const tw = 0.3 + 0.7 * (0.5 + 0.5 * Math.sin(city.t * 2.1 + s.p));
      ctx.globalAlpha = tw;
      ctx.fillStyle = "#e8f1ff";
      ctx.beginPath();
      ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.globalAlpha = 1;

    ctx.fillStyle = "rgba(255, 236, 180, 0.9)";
    ctx.beginPath();
    ctx.arc(2140, 92, 28, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "rgba(12, 20, 48, 0.55)";
    ctx.beginPath();
    ctx.arc(2152, 86, 24, 0, Math.PI * 2);
    ctx.fill();
  }

  function drawDistantSkyline(ctx) {
    for (let i = 0; i < 28; i++) {
      const x = 20 + i * 86;
      const w = 48 + (i % 5) * 10;
      const h = 90 + ((i * 37) % 140);
      const y = 292 - h;
      ctx.fillStyle = i % 2 ? "#0a1228" : "#0d1733";
      ctx.fillRect(x, y, w, h);
      if (i % 4 === 0) {
        ctx.strokeStyle = "rgba(148, 163, 184, 0.55)";
        ctx.beginPath();
        ctx.moveTo(x + w / 2, y);
        ctx.lineTo(x + w / 2, y - 22);
        ctx.stroke();
        ctx.fillStyle = Math.sin(city.t * 6 + i) > 0 ? "#ff4d6d" : "#7f1d1d";
        ctx.beginPath();
        ctx.arc(x + w / 2, y - 24, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }
      if (i % 5 === 0) {
        ctx.strokeStyle = "rgba(251, 191, 36, 0.45)";
        ctx.strokeRect(x + 8, y + 8, w - 16, 10);
        ctx.fillStyle = "rgba(251, 191, 36, 0.2)";
        ctx.fillRect(x + 8, y + 8, w - 16, 10);
      }
      for (let wy = y + 10; wy < 284; wy += 10) {
        for (let wx = x + 5; wx < x + w - 6; wx += 8) {
          const on = hash(wx * 0.17 + wy * 0.31 + i) > 0.38 || Math.sin(city.t * 1.3 + wx + wy) > 0.55;
          ctx.fillStyle = on ? "rgba(255, 214, 120, 0.72)" : "rgba(255, 214, 120, 0.12)";
          ctx.fillRect(wx, wy, 3.2, 4.2);
        }
      }
    }
  }

  function drawGround(ctx) {
    ctx.fillStyle = "#0a1220";
    ctx.fillRect(0, 280, WORLD_W, WORLD_H - 280);
    ctx.fillStyle = "#0d1628";
    ctx.fillRect(0, 280, WORLD_W, 18);
  }

  function drawPark(ctx, x, y, w, h) {
    ctx.fillStyle = "#12301f";
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, w, h, 16);
    else ctx.rect(x, y, w, h);
    ctx.fill();
    ctx.fillStyle = "#1a4a2c";
    ctx.fillRect(x + 10, y + h / 2 - 4, w - 20, 8);
    for (let i = 0; i < 7; i++) {
      const tx = x + 24 + (i % 4) * ((w - 48) / 3);
      const ty = y + 28 + Math.floor(i / 4) * 42;
      ctx.fillStyle = "#3b2a18";
      ctx.fillRect(tx - 2, ty + 10, 4, 14);
      ctx.fillStyle = i % 2 ? "#1f7a45" : "#166534";
      ctx.beginPath();
      ctx.arc(tx, ty + 6, 12, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#22c55e";
      ctx.beginPath();
      ctx.arc(tx - 4, ty + 2, 7, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function drawRoads(ctx) {
    ROADS_H.forEach((r) => {
      ctx.fillStyle = "#151b28";
      ctx.fillRect(0, r.y, WORLD_W, r.h);
      ctx.strokeStyle = "rgba(34, 211, 238, 0.55)";
      ctx.lineWidth = 2;
      ctx.shadowColor = "#22d3ee";
      ctx.shadowBlur = 8;
      ctx.beginPath();
      ctx.moveTo(0, r.y + 8);
      ctx.lineTo(WORLD_W, r.y + 8);
      ctx.moveTo(0, r.y + r.h - 8);
      ctx.lineTo(WORLD_W, r.y + r.h - 8);
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.setLineDash([18, 16]);
      ctx.strokeStyle = "rgba(251, 191, 36, 0.7)";
      ctx.lineWidth = 2.2;
      ctx.beginPath();
      ctx.moveTo(0, r.y + r.h / 2);
      ctx.lineTo(WORLD_W, r.y + r.h / 2);
      ctx.stroke();
      ctx.setLineDash([]);
    });
    ROADS_V.forEach((r) => {
      ctx.fillStyle = "#151b28";
      ctx.fillRect(r.x, 280, r.w, WORLD_H - 280);
      ctx.strokeStyle = "rgba(34, 211, 238, 0.45)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(r.x + 8, 280);
      ctx.lineTo(r.x + 8, WORLD_H);
      ctx.moveTo(r.x + r.w - 8, 280);
      ctx.lineTo(r.x + r.w - 8, WORLD_H);
      ctx.stroke();
      ctx.setLineDash([16, 14]);
      ctx.strokeStyle = "rgba(251, 191, 36, 0.62)";
      ctx.beginPath();
      ctx.moveTo(r.x + r.w / 2, 280);
      ctx.lineTo(r.x + r.w / 2, WORLD_H);
      ctx.stroke();
      ctx.setLineDash([]);
    });

    const crosses = [
      [78, 292], [668, 292], [1162, 292], [1768, 292],
      [78, 868], [668, 868], [1162, 868], [1768, 868],
      [78, 1392], [668, 1392], [1162, 1392], [1768, 1392],
    ];
    crosses.forEach(([x, y]) => {
      ctx.fillStyle = "rgba(226, 232, 240, 0.55)";
      for (let i = 0; i < 6; i++) {
        ctx.fillRect(x + 10, y + 14 + i * 10, 18, 5);
        ctx.fillRect(x + 50, y + 14 + i * 10, 18, 5);
      }
    });
  }

  function drawStreetlamps(ctx) {
    const lamps = [];
    for (let x = 180; x < WORLD_W - 80; x += 160) {
      lamps.push({ x: x, y: 286 });
      lamps.push({ x: x + 40, y: 860 });
      lamps.push({ x: x, y: 1386 });
    }
    lamps.forEach((lp, i) => {
      const glow = ctx.createRadialGradient(lp.x, lp.y + 18, 4, lp.x, lp.y + 18, 54);
      glow.addColorStop(0, "rgba(255, 214, 140, 0.28)");
      glow.addColorStop(1, "rgba(255, 214, 140, 0)");
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(lp.x, lp.y + 18, 54, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#334155";
      ctx.fillRect(lp.x - 2, lp.y - 28, 4, 46);
      ctx.fillStyle = "#fde68a";
      ctx.shadowColor = "#fbbf24";
      ctx.shadowBlur = 12;
      ctx.beginPath();
      ctx.arc(lp.x, lp.y - 30, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
      if (i % 9 === 0) {
        ctx.fillStyle = "#1e293b";
      }
    });
  }

  function drawBillboard(ctx, x, y, w, h) {
    const state = desk();
    const acct = state.account || {};
    const p = state.active_pipeline || {};
    const equity = acct.equity != null ? Number(acct.equity).toLocaleString("en-US", { maximumFractionDigits: 0 }) : "100000";
    const feed = state.volume_feed || [];
    const symbols = feed.slice(0, 4).map((v) => v.symbol + " " + Number(v.relative_volume).toFixed(1) + "x").join("   ");
    const text = "  LIVE EQ $" + equity + "   ·   ACTIVE " + (p.symbol || state.tape_symbol || "NVDA") + "   ·   " + (symbols || "NVDA  SMCI  AAPL  TSLA") + "   ·   ";
    ctx.fillStyle = "#07101f";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 3;
    ctx.shadowColor = "#22d3ee";
    ctx.shadowBlur = 16;
    ctx.strokeRect(x, y, w, h);
    ctx.shadowBlur = 0;
    ctx.save();
    ctx.beginPath();
    ctx.rect(x + 4, y + 4, w - 8, h - 8);
    ctx.clip();
    ctx.fillStyle = "#67e8f9";
    ctx.font = "800 16px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    const offset = (city.t * 48) % (ctx.measureText(text).width || 1);
    ctx.fillText(text + text, x + 10 - offset, y + h / 2 + 6);
    ctx.restore();
  }

  function drawFillerTower(ctx, x, y, w, h, hue) {
    ctx.fillStyle = hue;
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = "rgba(148, 163, 184, 0.25)";
    ctx.strokeRect(x, y, w, h);
    for (let wy = y + 10; wy < y + h - 8; wy += 12) {
      for (let wx = x + 6; wx < x + w - 8; wx += 10) {
        const on = hash(wx + wy * 3) > 0.42 || Math.sin(city.t * 1.6 + wx * 0.2) > 0.7;
        ctx.fillStyle = on ? "rgba(255, 220, 140, 0.7)" : "rgba(255, 220, 140, 0.12)";
        ctx.fillRect(wx, wy, 4, 6);
      }
    }
  }

  function drawWindows(ctx, x, y, w, h) {
    for (let wy = y + 12; wy < y + h - 10; wy += 14) {
      for (let wx = x + 10; wx < x + w - 12; wx += 14) {
        const on = hash(wx * 0.2 + wy) > 0.35 || Math.sin(city.t * 1.5 + wx + wy) > 0.62;
        ctx.fillStyle = on ? "rgba(255, 214, 120, 0.78)" : "rgba(255, 214, 120, 0.14)";
        ctx.fillRect(wx, wy, 6, 8);
      }
    }
  }

  function drawKeyboard(ctx, x, y, w, color, rate) {
    ctx.fillStyle = "#08101c";
    ctx.fillRect(x, y, w, 16);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.4;
    ctx.shadowColor = color;
    ctx.shadowBlur = 8;
    ctx.strokeRect(x, y, w, 16);
    ctx.shadowBlur = 0;
    const keys = 12;
    for (let i = 0; i < keys; i++) {
      const kx = x + 4 + i * ((w - 8) / keys);
      const press = Math.sin(city.t * rate + i * 0.9) > 0.2;
      ctx.fillStyle = press ? color : "rgba(180, 210, 255, 0.28)";
      ctx.fillRect(kx, y + 4, 8, 8);
      if (press && Math.random() < 0.18) {
        city.sparks.push({ x: kx + 3, y: y, life: 1, color: color });
      }
    }
  }

  function drawMiniCandles(ctx, x, y, w, h, color) {
    ctx.fillStyle = "#07101c";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = color;
    ctx.strokeRect(x, y, w, h);
    for (let i = 0; i < 8; i++) {
      const cx = x + 8 + i * ((w - 16) / 8);
      const up = Math.sin(city.t * 1.4 + i) > 0;
      const bh = 8 + Math.abs(Math.sin(city.t + i * 0.7)) * (h - 18);
      ctx.strokeStyle = up ? "#00f59b" : "#ff4d6d";
      ctx.beginPath();
      ctx.moveTo(cx, y + 6);
      ctx.lineTo(cx, y + h - 6);
      ctx.stroke();
      ctx.fillStyle = up ? "#00f59b" : "#ff4d6d";
      ctx.fillRect(cx - 3, y + h - 10 - bh, 6, bh);
    }
  }

  function drawVolumeBars(ctx, x, y, w, h, color) {
    ctx.fillStyle = "#07101c";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = color;
    ctx.strokeRect(x, y, w, h);
    for (let i = 0; i < 9; i++) {
      const bh = 8 + Math.abs(Math.sin(city.t * 2.2 + i * 0.8)) * (h - 16);
      ctx.fillStyle = i === 6 ? "#fbbf24" : color;
      ctx.fillRect(x + 6 + i * ((w - 12) / 9), y + h - 6 - bh, 8, bh);
    }
  }

  function drawCharacter(ctx, cx, deskY, opts) {
    const busy = opts.busy;
    const rate = opts.rate;
    const bob = Math.sin(city.t * (busy ? 6.2 : 2.2)) * (busy ? 2.4 : 1.1);
    const type = Math.sin(city.t * rate);
    const scale = opts.president ? 1.55 : 1.38;
    const headY = deskY - 58 * scale + bob;
    const skin = "#f1d2b0";

    ctx.fillStyle = opts.president ? "#3a2a10" : "#1a2444";
    ctx.fillRect(cx - 18 * scale, deskY - 10, 36 * scale, 30);
    ctx.fillStyle = opts.president ? "#5a3d12" : "#24365f";
    ctx.beginPath();
    ctx.ellipse(cx, deskY - 28 + bob * 0.25, 20 * scale, 24 * scale, 0, 0, Math.PI * 2);
    ctx.fill();

    if (opts.president) {
      ctx.fillStyle = "#1e293b";
      ctx.fillRect(cx - 16, deskY - 40, 32, 22);
      ctx.fillStyle = "#f8fafc";
      ctx.fillRect(cx - 5, deskY - 40, 10, 16);
      ctx.fillStyle = "#fbbf24";
      ctx.beginPath();
      ctx.moveTo(cx, deskY - 38);
      ctx.lineTo(cx - 4, deskY - 22);
      ctx.lineTo(cx + 4, deskY - 22);
      ctx.closePath();
      ctx.fill();
    }

    ctx.fillStyle = skin;
    ctx.beginPath();
    ctx.arc(cx + Math.sin(city.t * 1.4) * 1.4, headY, opts.president ? 16 : 14.5, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = opts.president ? "#2a1c08" : "#1a1a22";
    ctx.beginPath();
    ctx.arc(cx, headY - 6, opts.president ? 15.2 : 13.8, Math.PI, 0);
    ctx.fill();

    if (opts.glasses) {
      ctx.strokeStyle = "#e2e8f0";
      ctx.lineWidth = 1.4;
      ctx.strokeRect(cx - 10, headY - 2, 8, 6);
      ctx.strokeRect(cx + 2, headY - 2, 8, 6);
      ctx.beginPath();
      ctx.moveTo(cx - 2, headY + 1);
      ctx.lineTo(cx + 2, headY + 1);
      ctx.stroke();
    }
    if (opts.headphones) {
      ctx.strokeStyle = "#22d3ee";
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(cx, headY, 14, Math.PI * 1.05, Math.PI * 1.95);
      ctx.stroke();
      ctx.fillStyle = "#0ea5e9";
      ctx.fillRect(cx - 16, headY - 2, 5, 10);
      ctx.fillRect(cx + 11, headY - 2, 5, 10);
    }

    const faceGlow = ctx.createRadialGradient(cx, headY + 6, 2, cx, headY + 10, 22);
    faceGlow.addColorStop(0, opts.glow || "rgba(34, 211, 238, 0.28)");
    faceGlow.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = faceGlow;
    ctx.beginPath();
    ctx.arc(cx, headY + 8, 22, 0, Math.PI * 2);
    ctx.fill();

    ctx.strokeStyle = skin;
    ctx.lineWidth = 5.4;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(cx - 16, deskY - 30);
    ctx.lineTo(cx - 28, deskY - 2 + type * 4.2);
    ctx.moveTo(cx + 16, deskY - 30);
    ctx.lineTo(cx + 28, deskY - 2 - type * 4.2);
    ctx.stroke();
    ctx.fillStyle = skin;
    ctx.beginPath();
    ctx.arc(cx - 28, deskY - 2 + type * 4.2, 5.4, 0, Math.PI * 2);
    ctx.arc(cx + 28, deskY - 2 - type * 4.2, 5.4, 0, Math.PI * 2);
    ctx.fill();
  }

  function drawBubble(ctx, x, y, text, color) {
    if (!text) return;
    ctx.font = "800 13px JetBrains Mono, monospace";
    const label = text.length > 42 ? text.slice(0, 41) + "…" : text;
    const tw = ctx.measureText(label).width + 18;
    const bx = x - tw / 2;
    const by = y - 28;
    ctx.fillStyle = "rgba(8, 14, 30, 0.94)";
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(bx, by, tw, 24, 6);
    else ctx.rect(bx, by, tw, 24);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#f8fbff";
    ctx.textAlign = "center";
    ctx.fillText(label, x, by + 16);
  }

  function drawGlassInterior(ctx, b, floorY, glassH) {
    const gx = b.x + 16;
    const gy = floorY - glassH;
    const gw = b.w - 32;
    ctx.fillStyle = "rgba(8, 16, 36, 0.55)";
    ctx.fillRect(gx, gy, gw, glassH);
    const glass = ctx.createLinearGradient(gx, gy, gx + gw, gy + glassH);
    glass.addColorStop(0, "rgba(125, 211, 252, 0.10)");
    glass.addColorStop(0.5, "rgba(255, 255, 255, 0.04)");
    glass.addColorStop(1, "rgba(34, 211, 238, 0.08)");
    ctx.fillStyle = glass;
    ctx.fillRect(gx, gy, gw, glassH);
    ctx.strokeStyle = "rgba(186, 230, 253, 0.55)";
    ctx.lineWidth = 2;
    ctx.strokeRect(gx, gy, gw, glassH);
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.beginPath();
    ctx.moveTo(gx + 18, gy + 8);
    ctx.lineTo(gx + gw * 0.35, gy + glassH - 10);
    ctx.stroke();
    return { gx, gy, gw, glassH };
  }

  function drawCapitol(ctx) {
    const b = BUILDINGS.capitol;
    const ground = b.y + b.h;
    ctx.fillStyle = "#1a1408";
    ctx.fillRect(b.x - 18, ground - 18, b.w + 36, 18);
    ctx.fillStyle = "#2a2110";
    for (let i = 0; i < 6; i++) {
      ctx.fillRect(b.x + 28 + i * 84, b.y + 118, 22, b.h - 136);
    }
    const body = ctx.createLinearGradient(b.x, b.y, b.x, ground);
    body.addColorStop(0, "#3b2f14");
    body.addColorStop(1, "#1a140c");
    ctx.fillStyle = body;
    ctx.fillRect(b.x, b.y + 110, b.w, b.h - 110);
    ctx.fillStyle = "#fbbf24";
    ctx.beginPath();
    ctx.ellipse(b.x + b.w / 2, b.y + 108, 118, 78, 0, Math.PI, 0);
    ctx.fill();
    ctx.fillStyle = "#fde68a";
    ctx.beginPath();
    ctx.ellipse(b.x + b.w / 2, b.y + 108, 92, 58, 0, Math.PI, 0);
    ctx.fill();
    ctx.fillStyle = "#fbbf24";
    ctx.fillRect(b.x + b.w / 2 - 6, b.y + 18, 12, 28);
    ctx.beginPath();
    ctx.arc(b.x + b.w / 2, b.y + 16, 8, 0, Math.PI * 2);
    ctx.fill();
    ctx.shadowColor = "#fbbf24";
    ctx.shadowBlur = 24;
    ctx.strokeStyle = "#fde68a";
    ctx.lineWidth = 2;
    ctx.strokeRect(b.x, b.y + 110, b.w, b.h - 110);
    ctx.shadowBlur = 0;

    drawWindows(ctx, b.x + 8, b.y + 128, b.w - 16, 90);
    const glass = drawGlassInterior(ctx, b, ground - 8, 268);
    ctx.fillStyle = "rgba(251, 191, 36, 0.12)";
    ctx.beginPath();
    ctx.arc(b.x + b.w / 2, ground - 28, 46, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#fbbf24";
    ctx.stroke();
    ctx.fillStyle = "#fde68a";
    ctx.font = "800 11px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText("PRESIDENTIAL SEAL", b.x + b.w / 2, ground - 24);

    drawMiniCandles(ctx, glass.gx + 18, glass.gy + 16, 110, 70, "#fbbf24");
    drawMiniCandles(ctx, glass.gx + 140, glass.gy + 12, 120, 78, "#fde68a");
    drawMiniCandles(ctx, glass.gx + 272, glass.gy + 16, 110, 70, "#fbbf24");
    const verdict = (desk().active_pipeline || {}).verdict;
    const conf = verdict && verdict.confidence != null ? verdict.confidence : 0;
    ctx.fillStyle = "#1f2937";
    ctx.fillRect(glass.gx + glass.gw - 108, glass.gy + 28, 88, 12);
    ctx.fillStyle = "#00f59b";
    ctx.fillRect(glass.gx + glass.gw - 108, glass.gy + 28, 88 * (conf / 100), 12);
    ctx.fillStyle = "#fde68a";
    ctx.font = "700 11px JetBrains Mono, monospace";
    ctx.fillText("CONF " + (conf || "--") + "%", glass.gx + glass.gw - 64, glass.gy + 22);

    const deskY = ground - 86;
    ctx.fillStyle = "#5b3a16";
    ctx.beginPath();
    ctx.ellipse(b.x + b.w / 2, deskY + 12, 168, 24, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#7c4a1e";
    ctx.fillRect(b.x + b.w / 2 - 168, deskY - 8, 336, 20);

    drawCharacter(ctx, b.x + b.w / 2, deskY, {
      president: true,
      busy: agentBusy("skeptic"),
      rate: typingRate("skeptic"),
      glow: "rgba(251, 191, 36, 0.35)",
    });
    drawKeyboard(ctx, b.x + b.w / 2 - 62, deskY + 2, 124, "#fbbf24", typingRate("skeptic"));

    const cmd = verdict && verdict.command ? verdict.command : "IDLE";
    const stampColor = cmd === "BUY" ? "#00f59b" : cmd === "SELL" ? "#ff4d6d" : "#94a3b8";
    ctx.save();
    ctx.translate(b.x + b.w - 78, glass.gy + 36);
    ctx.rotate(-0.12);
    ctx.strokeStyle = stampColor;
    ctx.lineWidth = 3;
    ctx.strokeRect(-40, -16, 80, 32);
    ctx.fillStyle = stampColor;
    ctx.font = "800 13px JetBrains Mono, monospace";
    ctx.fillText(cmd, 0, 5);
    ctx.restore();

    ctx.fillStyle = "#fde68a";
    ctx.font = "800 16px JetBrains Mono, monospace";
    ctx.fillText("THE CAPITOL · PRESIDENT", b.x + b.w / 2, b.y + 96);
    drawBubble(ctx, b.x + b.w / 2, glass.gy + 108, bubbleText("skeptic"), "#fbbf24");
  }

  function drawScanner(ctx) {
    const b = BUILDINGS.scanner;
    const ground = b.y + b.h;
    const body = ctx.createLinearGradient(b.x, b.y, b.x, ground);
    body.addColorStop(0, "#10243a");
    body.addColorStop(1, "#0b1628");
    ctx.fillStyle = body;
    ctx.fillRect(b.x, b.y + 40, b.w, b.h - 40);
    ctx.strokeStyle = b.color;
    ctx.lineWidth = 2;
    ctx.shadowColor = b.color;
    ctx.shadowBlur = 16;
    ctx.strokeRect(b.x, b.y + 40, b.w, b.h - 40);
    ctx.shadowBlur = 0;
    ctx.fillStyle = "#0ea5e9";
    ctx.fillRect(b.x + b.w / 2 - 8, b.y, 16, 44);
    ctx.save();
    ctx.translate(b.x + b.w / 2, b.y + 8);
    ctx.rotate(city.t * 1.8);
    ctx.strokeStyle = "#67e8f9";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(0, 0, 28, -0.9, 0.9);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(30, 0);
    ctx.stroke();
    ctx.restore();
    drawWindows(ctx, b.x + 8, b.y + 56, b.w - 16, 150);
    const glass = drawGlassInterior(ctx, b, ground - 8, 250);

    for (let i = 0; i < 4; i++) {
      const rx = glass.gx + 12 + i * 28;
      ctx.fillStyle = "#0b1220";
      ctx.fillRect(rx, glass.gy + 16, 22, 150);
      for (let k = 0; k < 8; k++) {
        ctx.fillStyle = Math.sin(city.t * 8 + i + k) > 0 ? "#22d3ee" : "#164e63";
        ctx.fillRect(rx + 4, glass.gy + 24 + k * 16, 14, 6);
      }
    }

    drawVolumeBars(ctx, glass.gx + 128, glass.gy + 16, 100, 72, "#22d3ee");
    drawVolumeBars(ctx, glass.gx + 240, glass.gy + 16, 100, 72, "#67e8f9");
    const deskY = ground - 86;
    ctx.fillStyle = "#1e293b";
    ctx.beginPath();
    ctx.ellipse(b.x + 250, deskY + 10, 124, 18, 0, 0, Math.PI * 2);
    ctx.fill();
    drawCharacter(ctx, b.x + 250, deskY, {
      busy: agentBusy("volume_scanner"),
      rate: typingRate("volume_scanner"),
      headphones: true,
      glow: "rgba(34, 211, 238, 0.38)",
    });
    drawKeyboard(ctx, b.x + 188, deskY + 2, 124, "#22d3ee", typingRate("volume_scanner"));
    ctx.fillStyle = b.color;
    ctx.font = "800 14px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText(b.title, b.x + b.w / 2, b.y + 34);
    drawBubble(ctx, b.x + 250, glass.gy + 108, bubbleText("volume_scanner"), b.color);
  }

  function drawCatalyst(ctx) {
    const b = BUILDINGS.catalyst;
    const ground = b.y + b.h;
    ctx.fillStyle = "#1a1230";
    ctx.fillRect(b.x, b.y + 36, b.w, b.h - 36);
    ctx.strokeStyle = b.color;
    ctx.lineWidth = 2;
    ctx.shadowColor = b.color;
    ctx.shadowBlur = 14;
    ctx.strokeRect(b.x, b.y + 36, b.w, b.h - 36);
    ctx.shadowBlur = 0;
    ctx.strokeStyle = "#e9d5ff";
    ctx.beginPath();
    ctx.arc(b.x + b.w - 48, b.y + 18, 22, Math.PI, 0);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(b.x + b.w - 48, b.y + 18);
    ctx.lineTo(b.x + b.w - 48, b.y + 40);
    ctx.stroke();

    ctx.save();
    ctx.beginPath();
    ctx.rect(b.x + 10, b.y + 44, b.w - 20, 18);
    ctx.clip();
    ctx.fillStyle = "rgba(168, 85, 247, 0.25)";
    ctx.fillRect(b.x + 10, b.y + 44, b.w - 20, 18);
    const headlines = [];
    const decisions = desk().decisions || [];
    if (decisions[0] && decisions[0].catalyst && decisions[0].catalyst.top_headlines) {
      headlines.push.apply(headlines, decisions[0].catalyst.top_headlines);
    }
    if (!headlines.length) headlines.push("CITY WIRE  ·  NVDA earnings chatter  ·  futures steady");
    const text = headlines.join("   ◆   ") + "   ◆   ";
    ctx.fillStyle = "#f3e8ff";
    ctx.font = "700 11px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    const offset = (city.t * 40) % (ctx.measureText(text).width || 1);
    ctx.fillText(text + text, b.x + 14 - offset, b.y + 57);
    ctx.restore();

    drawWindows(ctx, b.x + 8, b.y + 70, b.w - 16, 70);
    const glass = drawGlassInterior(ctx, b, ground - 8, 230);
    ctx.fillStyle = "#111827";
    ctx.fillRect(glass.gx + 10, glass.gy + 12, 150, 54);
    ctx.fillRect(glass.gx + 170, glass.gy + 12, 150, 54);
    ctx.fillStyle = "#c084fc";
    ctx.font = "700 10px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    ctx.fillText("NEWS DESK LIVE", glass.gx + 18, glass.gy + 34);
    ctx.fillText("FILINGS / 8-K", glass.gx + 178, glass.gy + 34);

    const sent = ((desk().active_pipeline || {}).catalyst || {}).sentiment_score;
    const s = sent == null ? 0.2 : Number(sent);
    ctx.strokeStyle = "#334155";
    ctx.lineWidth = 8;
    ctx.beginPath();
    ctx.arc(glass.gx + glass.gw - 48, glass.gy + 48, 26, Math.PI, 0);
    ctx.stroke();
    ctx.strokeStyle = s >= 0 ? "#00f59b" : "#ff4d6d";
    ctx.beginPath();
    ctx.arc(glass.gx + glass.gw - 48, glass.gy + 48, 26, Math.PI, Math.PI + Math.PI * ((s + 1) / 2));
    ctx.stroke();

    drawMiniCandles(ctx, glass.gx + 150, glass.gy + 78, 96, 64, "#c084fc");
    drawMiniCandles(ctx, glass.gx + 258, glass.gy + 78, 96, 64, "#e9d5ff");
    const deskY = ground - 82;
    ctx.fillStyle = "#312e81";
    ctx.fillRect(b.x + 140, deskY - 6, 220, 18);
    drawCharacter(ctx, b.x + 250, deskY, {
      busy: agentBusy("news_catalyst"),
      rate: typingRate("news_catalyst") + 2,
      glasses: true,
      glow: "rgba(192, 132, 252, 0.38)",
    });
    drawKeyboard(ctx, b.x + 188, deskY + 2, 124, "#c084fc", typingRate("news_catalyst") + 2);
    ctx.fillStyle = b.color;
    ctx.font = "800 14px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText(b.title, b.x + b.w / 2, b.y + 28);
    drawBubble(ctx, b.x + 250, glass.gy + 100, bubbleText("news_catalyst"), b.color);
  }

  function drawTactician(ctx) {
    const b = BUILDINGS.tactician;
    const ground = b.y + b.h;
    ctx.fillStyle = "#1c160c";
    ctx.fillRect(b.x, b.y + 36, b.w, b.h - 36);
    ctx.strokeStyle = b.color;
    ctx.lineWidth = 2;
    ctx.shadowColor = b.color;
    ctx.shadowBlur = 14;
    ctx.strokeRect(b.x, b.y + 36, b.w, b.h - 36);
    ctx.shadowBlur = 0;
    drawWindows(ctx, b.x + 8, b.y + 50, b.w - 16, 80);
    const glass = drawGlassInterior(ctx, b, ground - 8, 230);

    ctx.fillStyle = "#111827";
    ctx.fillRect(glass.gx + 16, glass.gy + 14, glass.gw - 32, 70);
    const plan = (desk().active_pipeline || {}).plan;
    ctx.strokeStyle = "#fbbf24";
    ctx.beginPath();
    ctx.moveTo(glass.gx + 28, glass.gy + 62);
    for (let i = 0; i < 18; i++) {
      ctx.lineTo(glass.gx + 28 + i * 20, glass.gy + 48 - Math.sin(city.t + i * 0.4) * 12);
    }
    ctx.stroke();
    ctx.fillStyle = "#00f59b";
    ctx.fillRect(glass.gx + 28, glass.gy + 22, glass.gw - 56, 3);
    ctx.fillStyle = "#ff4d6d";
    ctx.fillRect(glass.gx + 28, glass.gy + 68, glass.gw - 56, 3);
    ctx.fillStyle = "#fde68a";
    ctx.font = "700 10px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    ctx.fillText(plan ? "ENTRY $" + Number(plan.entry_price).toFixed(2) : "ENTRY / SL / TP BANDS", glass.gx + 28, glass.gy + 20);
    ctx.fillText(plan ? "SL $" + Number(plan.stop_loss).toFixed(2) + "   TP $" + Number(plan.take_profit).toFixed(2) : "1% RISK WALL CHART", glass.gx + 28, glass.gy + 80);

    const deskY = ground - 82;
    ctx.fillStyle = "#3f2a12";
    ctx.fillRect(b.x + 130, deskY - 6, 230, 18);
    ctx.fillStyle = "#f8fafc";
    ctx.fillRect(b.x + 348, deskY - 24, 18, 18);
    ctx.fillStyle = "#7c2d12";
    ctx.fillRect(b.x + 350, deskY - 22, 14, 9);
    drawCharacter(ctx, b.x + 250, deskY, {
      busy: agentBusy("tactician"),
      rate: typingRate("tactician"),
      glow: "rgba(245, 158, 11, 0.35)",
    });
    drawKeyboard(ctx, b.x + 188, deskY + 2, 124, "#f59e0b", typingRate("tactician"));
    ctx.fillStyle = b.color;
    ctx.font = "800 14px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText(b.title, b.x + b.w / 2, b.y + 28);
    drawBubble(ctx, b.x + 250, glass.gy + 100, bubbleText("tactician"), b.color);
  }

  function drawExchange(ctx) {
    const b = BUILDINGS.exchange;
    const ground = b.y + b.h;
    ctx.fillStyle = "#0f1b33";
    ctx.fillRect(b.x, b.y + 70, b.w, b.h - 70);
    ctx.fillStyle = "#1d4ed8";
    ctx.beginPath();
    ctx.moveTo(b.x - 10, b.y + 78);
    ctx.lineTo(b.x + b.w / 2, b.y + 18);
    ctx.lineTo(b.x + b.w + 10, b.y + 78);
    ctx.closePath();
    ctx.fill();
    for (let i = 0; i < 5; i++) {
      ctx.fillStyle = "#93c5fd";
      ctx.fillRect(b.x + 28 + i * 68, b.y + 90, 22, b.h - 120);
    }
    ctx.strokeStyle = b.color;
    ctx.lineWidth = 2;
    ctx.shadowColor = b.color;
    ctx.shadowBlur = 16;
    ctx.strokeRect(b.x, b.y + 70, b.w, b.h - 70);
    ctx.shadowBlur = 0;
    ctx.fillStyle = "#07101f";
    ctx.fillRect(b.x + 24, b.y + 100, b.w - 48, 28);
    ctx.fillStyle = "#93c5fd";
    ctx.font = "800 13px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    const tick = "ALPACA  ·  NY4  ·  " + ((desk().active_pipeline || {}).symbol || "READY");
    ctx.fillText(tick, b.x + b.w / 2, b.y + 119);
    drawGlassInterior(ctx, b, ground - 8, 180);
    ctx.fillStyle = "#dbeafe";
    ctx.font = "800 14px JetBrains Mono, monospace";
    ctx.fillText("TRADE FLOOR", b.x + b.w / 2, ground - 90);
    ctx.fillStyle = "#93c5fd";
    ctx.font = "700 12px JetBrains Mono, monospace";
    ctx.fillText("BRACKET ORDERS · IEX", b.x + b.w / 2, ground - 68);
    ctx.fillStyle = b.color;
    ctx.font = "800 14px JetBrains Mono, monospace";
    ctx.fillText(b.title, b.x + b.w / 2, b.y + 12);
    drawHelipad(ctx);
  }

  function drawHelipad(ctx) {
    const hx = 2068;
    const hy = 328;
    ctx.strokeStyle = "#93c5fd";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(hx, hy, 22, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = "#dbeafe";
    ctx.font = "800 11px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText("H", hx, hy + 4);
    const chop = city.chopper;
    ctx.save();
    ctx.translate(chop.x, chop.y);
    ctx.fillStyle = "#e2e8f0";
    ctx.fillRect(-12, -4, 24, 8);
    ctx.fillStyle = "#38bdf8";
    ctx.fillRect(8, -3, 8, 6);
    ctx.strokeStyle = "#f8fafc";
    ctx.lineWidth = 2;
    const spin = city.reducedMotion ? 0.4 : chop.rotor;
    ctx.beginPath();
    ctx.moveTo(Math.cos(spin) * 16, Math.sin(spin) * 4 - 8);
    ctx.lineTo(Math.cos(spin + Math.PI) * 16, Math.sin(spin + Math.PI) * 4 - 8);
    ctx.stroke();
    ctx.restore();
  }

  function drawMemoryVault(ctx) {
    const b = BUILDINGS.memory;
    const learn = (desk().learning_summary || liveDesk().learning_summary || {});
    const pulse = city.lessonPulse > 0 ? 18 + city.lessonPulse * 16 : 10;
    ctx.fillStyle = "#140f28";
    ctx.fillRect(b.x, b.y + 28, b.w, b.h - 28);
    ctx.strokeStyle = b.color;
    ctx.lineWidth = 2;
    ctx.shadowColor = b.color;
    ctx.shadowBlur = pulse;
    ctx.strokeRect(b.x, b.y + 28, b.w, b.h - 28);
    ctx.shadowBlur = 0;
    const cx = b.x + b.w / 2;
    const cy = b.y + 150;
    const glow = ctx.createRadialGradient(cx, cy, 8, cx, cy, 54);
    glow.addColorStop(0, "rgba(196, 181, 253, 0.95)");
    glow.addColorStop(1, "rgba(76, 29, 149, 0)");
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(cx, cy, 54, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#c4b5fd";
    ctx.beginPath();
    ctx.moveTo(cx, cy - 28);
    ctx.lineTo(cx + 22, cy);
    ctx.lineTo(cx, cy + 28);
    ctx.lineTo(cx - 22, cy);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#ede9fe";
    ctx.font = "800 12px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText(b.title, cx, b.y + 22);
    ctx.fillStyle = "#ddd6fe";
    ctx.font = "700 11px JetBrains Mono, monospace";
    ctx.fillText((learn.total_lessons || 0) + " LESSONS", cx, b.y + b.h - 36);
    ctx.fillText(learn.market_regime || "QUIET", cx, b.y + b.h - 18);
  }

  function drawPlaza(ctx) {
    const x = 860;
    const y = 700;
    const w = 520;
    const h = 160;
    ctx.fillStyle = "#10261c";
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, w, h, 18);
    else ctx.rect(x, y, w, h);
    ctx.fill();
    for (let i = 0; i < 6; i++) {
      const tx = x + 36 + i * 80;
      ctx.fillStyle = "#3b2a18";
      ctx.fillRect(tx, y + 28, 5, 18);
      ctx.fillStyle = i % 2 ? "#22c55e" : "#166534";
      ctx.beginPath();
      ctx.arc(tx + 2, y + 24, 12, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(x + 70, y + 118, 36, 8);
    ctx.fillRect(x + 410, y + 118, 36, 8);
    // Bull
    ctx.fillStyle = "#00f59b";
    ctx.shadowColor = "#00f59b";
    ctx.shadowBlur = 16;
    ctx.fillRect(x + 118, y + 78, 54, 22);
    ctx.fillRect(x + 160, y + 64, 18, 16);
    ctx.fillRect(x + 124, y + 98, 8, 16);
    ctx.fillRect(x + 154, y + 98, 8, 16);
    ctx.shadowBlur = 0;
    // Bear
    ctx.fillStyle = "#ff4d6d";
    ctx.shadowColor = "#ff4d6d";
    ctx.shadowBlur = 16;
    ctx.fillRect(x + 348, y + 80, 50, 22);
    ctx.beginPath();
    ctx.arc(x + 348, y + 78, 12, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillRect(x + 356, y + 100, 8, 16);
    ctx.fillRect(x + 382, y + 100, 8, 16);
    ctx.shadowBlur = 0;
    // Fountain
    const fx = x + w / 2;
    const fy = y + 92;
    ctx.strokeStyle = "rgba(125, 211, 252, 0.8)";
    ctx.lineWidth = 2;
    for (let i = 0; i < 3; i++) {
      const r = 10 + i * 10 + (city.reducedMotion ? 0 : (city.t * 18 + i * 8) % 10);
      ctx.beginPath();
      ctx.ellipse(fx, fy + 18, r, r * 0.35, 0, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.fillStyle = "#67e8f9";
    ctx.fillRect(fx - 4, fy - 18, 8, 28);
    ctx.fillStyle = "#e0f2fe";
    ctx.font = "800 11px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText("BULL & BEAR PLAZA", fx, y + 48);
  }

  function drawStall(ctx, x, y, title, accent) {
    ctx.fillStyle = "#1f1630";
    ctx.fillRect(x, y + 18, 92, 52);
    ctx.fillStyle = accent;
    for (let i = 0; i < 6; i++) {
      ctx.fillStyle = i % 2 ? accent : "#f8fafc";
      ctx.fillRect(x + i * 16, y + 8, 16, 12);
    }
    ctx.fillStyle = "#0b1220";
    ctx.fillRect(x + 8, y + 28, 76, 18);
    ctx.fillStyle = accent;
    ctx.font = "800 9px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.shadowColor = accent;
    ctx.shadowBlur = 10;
    ctx.fillText(title, x + 46, y + 41);
    ctx.shadowBlur = 0;
    if (!city.reducedMotion) {
      for (let i = 0; i < 3; i++) {
        const sy = y + 6 - ((city.t * 18 + i * 9) % 22);
        ctx.fillStyle = "rgba(226, 232, 240, " + (0.45 - i * 0.1) + ")";
        ctx.beginPath();
        ctx.arc(x + 30 + i * 12, sy, 3.2, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  function drawStalls(ctx) {
    drawStall(ctx, 560, 888, "WALL ST COFFEE", "#fbbf24");
    drawStall(ctx, 1688, 888, "LATE RAMEN", "#fb7185");
  }

  function drawHarbor(ctx, dt) {
    const y = 1458;
    const water = ctx.createLinearGradient(0, y, 0, WORLD_H);
    water.addColorStop(0, "#08203a");
    water.addColorStop(1, "#04101f");
    ctx.fillStyle = water;
    ctx.fillRect(0, y, WORLD_W, WORLD_H - y);
    ctx.strokeStyle = "rgba(56, 189, 248, 0.35)";
    ctx.beginPath();
    for (let x = 0; x <= WORLD_W; x += 18) {
      const yy = y + 10 + Math.sin((city.reducedMotion ? 0 : city.t) * 2 + x * 0.04) * 3;
      if (x === 0) ctx.moveTo(x, yy);
      else ctx.lineTo(x, yy);
    }
    ctx.stroke();
    city.boats.forEach((boat) => {
      if (!city.reducedMotion) {
        boat.x += boat.speed * dt;
        if (boat.x > WORLD_W + 30) boat.x = -30;
      }
      ctx.fillStyle = boat.color;
      ctx.shadowColor = boat.color;
      ctx.shadowBlur = 10;
      ctx.beginPath();
      ctx.moveTo(boat.x, boat.y);
      ctx.lineTo(boat.x + 22, boat.y);
      ctx.lineTo(boat.x + 16, boat.y + 8);
      ctx.lineTo(boat.x + 4, boat.y + 8);
      ctx.closePath();
      ctx.fill();
      ctx.shadowBlur = 0;
    });
  }

  function drawMonorail(ctx, dt) {
    ctx.strokeStyle = "rgba(148, 163, 184, 0.7)";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(40, 258);
    ctx.lineTo(WORLD_W - 40, 258);
    ctx.stroke();
    ctx.strokeStyle = "rgba(34, 211, 238, 0.55)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(40, 252);
    ctx.lineTo(WORLD_W - 40, 252);
    ctx.stroke();
    [345, 1200, 2070].forEach((sx) => {
      ctx.fillStyle = "#0f172a";
      ctx.fillRect(sx - 16, 246, 32, 18);
      ctx.fillStyle = "#67e8f9";
      ctx.fillRect(sx - 10, 250, 20, 4);
    });
    if (!city.reducedMotion) {
      city.monorailX += 70 * dt;
      if (city.monorailX > WORLD_W + 80) city.monorailX = -120;
    }
    const tx = city.monorailX;
    ctx.fillStyle = "#082f49";
    ctx.strokeStyle = "#67e8f9";
    ctx.shadowColor = "#22d3ee";
    ctx.shadowBlur = 14;
    ctx.fillRect(tx, 236, 108, 20);
    ctx.strokeRect(tx, 236, 108, 20);
    ctx.shadowBlur = 0;
    for (let i = 0; i < 5; i++) {
      ctx.fillStyle = "#fde68a";
      ctx.fillRect(tx + 8 + i * 18, 241, 10, 8);
    }
  }

  function drawPedestrians(ctx, dt) {
    city.pedestrians.forEach((p) => {
      if (!city.reducedMotion) {
        p.x += p.dir * p.speed * dt;
        if (p.x > WORLD_W + 10) p.x = -10;
        if (p.x < -10) p.x = WORLD_W + 10;
      }
      ctx.fillStyle = p.hue;
      ctx.fillRect(p.x, p.y, 5, 10);
      ctx.beginPath();
      ctx.arc(p.x + 2.5, p.y - 3, 3, 0, Math.PI * 2);
      ctx.fill();
      if (p.item === "case") {
        ctx.fillStyle = "#f8fafc";
        ctx.fillRect(p.x + 5, p.y + 4, 5, 4);
      } else {
        ctx.fillStyle = "#fde68a";
        ctx.fillRect(p.x - 3, p.y + 3, 3, 4);
      }
    });
  }

  function drawRain(ctx, dt) {
    if (city.atmosphere !== "CYBER RAIN") return;
    ctx.strokeStyle = "rgba(125, 211, 252, 0.45)";
    ctx.lineWidth = 1.2;
    city.rain.forEach((drop) => {
      if (!city.reducedMotion) {
        drop.y += drop.speed * dt;
        drop.x += 18 * dt;
        if (drop.y > WORLD_H) {
          drop.y = -10;
          drop.x = (drop.x + 80) % WORLD_W;
        }
      }
      ctx.beginPath();
      ctx.moveTo(drop.x, drop.y);
      ctx.lineTo(drop.x - 2, drop.y + drop.len);
      ctx.stroke();
      if (drop.y > 1400) {
        ctx.strokeStyle = "rgba(125, 211, 252, 0.25)";
        ctx.beginPath();
        ctx.ellipse(drop.x, 1478, 6, 2, 0, 0, Math.PI * 2);
        ctx.stroke();
        ctx.strokeStyle = "rgba(125, 211, 252, 0.45)";
      }
    });
  }

  function tickChopper(dt) {
    const chop = city.chopper;
    chop.rotor += city.reducedMotion ? 0 : dt * 18;
    if (!chop.flying) return;
    if (city.reducedMotion) {
      chop.flying = false;
      chop.x = 2068;
      chop.y = 318;
      return;
    }
    chop.t += dt;
    chop.x = 2068 - chop.t * 220;
    chop.y = 318 - Math.sin(Math.min(chop.t, 1.2) * Math.PI) * 70;
    if (chop.x < 200) {
      chop.flying = false;
      chop.x = 2068;
      chop.y = 318;
    }
  }

  function drawCars(ctx, dt) {
    city.cars.forEach((car) => {
      if (!city.reducedMotion && car.axis === "h") {
        car.x += car.dir * car.speed * dt;
        if (car.x > WORLD_W + 30) car.x = -30;
        if (car.x < -30) car.x = WORLD_W + 30;
      } else if (!city.reducedMotion) {
        car.y += car.dir * car.speed * dt;
        if (car.y > WORLD_H + 30) car.y = 290;
        if (car.y < 290) car.y = WORLD_H + 30;
      }
      ctx.save();
      ctx.translate(car.x, car.y);
      if (car.axis === "v") ctx.rotate(car.dir > 0 ? Math.PI / 2 : -Math.PI / 2);
      else if (car.dir < 0) ctx.rotate(Math.PI);
      ctx.fillStyle = car.van ? "#22d3ee" : car.color;
      ctx.shadowColor = car.color;
      ctx.shadowBlur = 10;
      ctx.fillRect(-12, -6, car.van ? 28 : 22, 12);
      ctx.fillStyle = "#0f172a";
      ctx.fillRect(-6, -4, 8, 8);
      ctx.shadowBlur = 0;
      ctx.restore();
    });
  }

  function drawPackets(ctx, dt) {
    for (let i = city.packets.length - 1; i >= 0; i--) {
      const pk = city.packets[i];
      pk.progress += dt * 0.28;
      if (pk.progress >= 1) {
        city.packets.splice(i, 1);
        continue;
      }
      const midY = 910;
      let x;
      let y;
      if (pk.progress < 0.35) {
        const t = pk.progress / 0.35;
        x = pk.x;
        y = lerp(pk.y, midY, t);
      } else if (pk.progress < 0.7) {
        const t = (pk.progress - 0.35) / 0.35;
        x = lerp(pk.x, pk.tx, t);
        y = midY;
      } else {
        const t = (pk.progress - 0.7) / 0.3;
        x = pk.tx;
        y = lerp(midY, pk.ty, t);
      }
      ctx.fillStyle = "#082f49";
      ctx.strokeStyle = pk.color;
      ctx.lineWidth = 2;
      ctx.shadowColor = pk.color;
      ctx.shadowBlur = 16;
      ctx.fillRect(x - 16, y - 8, 32, 16);
      ctx.strokeRect(x - 16, y - 8, 32, 16);
      ctx.shadowBlur = 0;
      ctx.fillStyle = "#fff";
      ctx.beginPath();
      ctx.arc(x + 10, y, 3, 0, Math.PI * 2);
      ctx.fill();
      if (pk.symbol) {
        ctx.fillStyle = pk.color;
        ctx.font = "800 11px JetBrains Mono, monospace";
        ctx.textAlign = "center";
        ctx.fillText(pk.symbol, x, y - 14);
      }
    }
  }

  function drawBeams(ctx, dt) {
    const a = BUILDINGS.capitol;
    const b = BUILDINGS.exchange;
    for (let i = city.beams.length - 1; i >= 0; i--) {
      const beam = city.beams[i];
      beam.progress += dt * 0.7;
      if (beam.progress >= 1) {
        city.beams.splice(i, 1);
        continue;
      }
      const x1 = a.x + a.w / 2;
      const y1 = a.y + 180;
      const x2 = b.x + b.w / 2;
      const y2 = b.y + 160;
      const px = lerp(x1, x2, beam.progress);
      const py = lerp(y1, y2, beam.progress);
      ctx.strokeStyle = beam.color;
      ctx.lineWidth = 4;
      ctx.shadowColor = beam.color;
      ctx.shadowBlur = 18;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(px, py);
      ctx.stroke();
      ctx.fillStyle = "#fff";
      ctx.beginPath();
      ctx.arc(px, py, 6, 0, Math.PI * 2);
      ctx.fill();
      ctx.shadowBlur = 0;
    }
  }

  function drawSparks(ctx) {
    for (let i = city.sparks.length - 1; i >= 0; i--) {
      const s = city.sparks[i];
      s.life -= 0.08;
      s.y -= 0.8;
      if (s.life <= 0) {
        city.sparks.splice(i, 1);
        continue;
      }
      ctx.globalAlpha = s.life;
      ctx.fillStyle = s.color;
      ctx.fillRect(s.x, s.y, 2.4, 2.4);
      ctx.globalAlpha = 1;
    }
  }

  function drawMinimap(ctx, viewW, viewH) {
    const mw = Math.max(112, Math.min(188, viewW * 0.28));
    const mh = mw * (WORLD_H / WORLD_W);
    const mx = viewW - mw - 10;
    const my = viewH - mh - 10;
    ctx.fillStyle = "rgba(4, 8, 20, 0.82)";
    ctx.strokeStyle = "rgba(34, 211, 238, 0.55)";
    ctx.lineWidth = 1.4;
    ctx.fillRect(mx, my, mw, mh);
    ctx.strokeRect(mx, my, mw, mh);
    const sx = mw / WORLD_W;
    const sy = mh / WORLD_H;
    Object.values(BUILDINGS).forEach((b) => {
      ctx.fillStyle = b.color;
      ctx.fillRect(mx + b.x * sx, my + b.y * sy, Math.max(6, b.w * sx), Math.max(5, b.h * sy));
    });
    ctx.fillStyle = "#00f59b";
    ctx.fillRect(mx + 860 * sx, my + 700 * sy, 520 * sx, 18 * sy);
    const vw = (viewW / cam.zoom) * sx;
    const vh = (viewH / cam.zoom) * sy;
    const vx = mx + (cam.x - viewW / (2 * cam.zoom)) * sx;
    const vy = my + (cam.y - viewH / (2 * cam.zoom)) * sy;
    ctx.strokeStyle = "#f8fafc";
    ctx.save();
    ctx.beginPath();
    ctx.rect(mx, my, mw, mh);
    ctx.clip();
    ctx.strokeRect(vx, vy, vw, vh);
    ctx.restore();
    city.minimap = { mx, my, mw, mh };
  }

  function drawWorld(ctx, dt) {
    drawSky(ctx);
    drawDistantSkyline(ctx);
    drawGround(ctx);
    drawPark(ctx, 560, 430, 90, 150);
    drawPark(ctx, 760, 500, 150, 120);
    drawPark(ctx, 1260, 500, 160, 120);
    drawPark(ctx, 700, 1120, 180, 140);
    drawPark(ctx, 1260, 1120, 180, 140);
    drawPlaza(ctx);
    drawRoads(ctx);
    drawStreetlamps(ctx);
    drawFillerTower(ctx, 560, 390, 90, 250, "#10182c");
    drawFillerTower(ctx, 760, 360, 110, 280, "#121a32");
    drawFillerTower(ctx, 1480, 370, 100, 270, "#10182c");
    drawFillerTower(ctx, 1600, 400, 90, 240, "#131c34");
    drawFillerTower(ctx, 900, 1040, 70, 180, "#10182c");
    drawBillboard(ctx, 760, 318, 280, 36);
    drawBillboard(ctx, 1488, 318, 250, 36);
    drawScanner(ctx);
    drawCapitol(ctx);
    drawExchange(ctx);
    drawCatalyst(ctx);
    drawTactician(ctx);
    drawMemoryVault(ctx);
    drawStalls(ctx);
    drawHarbor(ctx, dt);
    drawMonorail(ctx, dt);
    drawCars(ctx, dt);
    drawPedestrians(ctx, dt);
    drawPackets(ctx, dt);
    drawBeams(ctx, dt);
    drawSparks(ctx);
    tickChopper(dt);
    if (city.lessonPulse > 0) city.lessonPulse = Math.max(0, city.lessonPulse - dt * 0.8);
    drawRain(ctx, dt);
  }

  function bindControls(canvas) {
    const wrap = canvas.parentElement;
    wrap.addEventListener("pointerdown", (ev) => {
      const rect = canvas.getBoundingClientRect();
      const sx = ev.clientX - rect.left;
      const sy = ev.clientY - rect.top;
      const mm = city.minimap;
      if (mm && sx >= mm.mx && sx <= mm.mx + mm.mw && sy >= mm.my && sy <= mm.my + mm.mh) {
        cam.tx = ((sx - mm.mx) / mm.mw) * WORLD_W;
        cam.ty = ((sy - mm.my) / mm.mh) * WORLD_H;
        clampCamera();
        return;
      }
      city.dragging = true;
      city.dragged = false;
      city.pointerDown = { x: ev.clientX, y: ev.clientY, sx: sx, sy: sy };
      city.lastPtr = { x: ev.clientX, y: ev.clientY };
      wrap.classList.add("dragging");
      wrap.setPointerCapture(ev.pointerId);
    });
    wrap.addEventListener("pointermove", (ev) => {
      if (!city.dragging || !city.lastPtr) return;
      const dx = ev.clientX - city.lastPtr.x;
      const dy = ev.clientY - city.lastPtr.y;
      if (Math.hypot(dx, dy) > 3) city.dragged = true;
      cam.tx -= dx / cam.zoom;
      cam.ty -= dy / cam.zoom;
      cam.x = cam.tx;
      cam.y = cam.ty;
      city.lastPtr = { x: ev.clientX, y: ev.clientY };
      clampCamera();
    });
    const endDrag = (ev) => {
      if (city.pointerDown && !city.dragged && ev && ev.clientX != null) {
        const rect = canvas.getBoundingClientRect();
        const world = screenToWorld(ev.clientX - rect.left, ev.clientY - rect.top, city.viewW, city.viewH);
        const hit = hitLandmark(world.x, world.y);
        if (hit) inspectLandmark(hit, false);
      }
      city.dragging = false;
      city.lastPtr = null;
      city.pointerDown = null;
      wrap.classList.remove("dragging");
    };
    wrap.addEventListener("pointerup", endDrag);
    wrap.addEventListener("pointercancel", endDrag);
    wrap.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        const rect = canvas.getBoundingClientRect();
        const sx = ev.clientX - rect.left;
        const sy = ev.clientY - rect.top;
        const before = screenToWorld(sx, sy, city.viewW, city.viewH);
        const factor = ev.deltaY < 0 ? 1.08 : 0.92;
        cam.tz = clamp(cam.tz * factor, MIN_ZOOM, MAX_ZOOM);
        cam.zoom = cam.tz;
        const after = screenToWorld(sx, sy, city.viewW, city.viewH);
        cam.tx += before.x - after.x;
        cam.ty += before.y - after.y;
        cam.x = cam.tx;
        cam.y = cam.ty;
        clampCamera();
      },
      { passive: false }
    );
    wrap.addEventListener(
      "touchstart",
      (ev) => {
        if (ev.touches.length === 2) {
          const a = ev.touches[0];
          const b = ev.touches[1];
          city.pinchDist = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
        }
      },
      { passive: true }
    );
    wrap.addEventListener(
      "touchmove",
      (ev) => {
        if (ev.touches.length === 2) {
          ev.preventDefault();
          const a = ev.touches[0];
          const b = ev.touches[1];
          const dist = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
          if (city.pinchDist) {
            cam.tz = clamp(cam.tz * (dist / city.pinchDist), MIN_ZOOM, MAX_ZOOM);
            cam.zoom = cam.tz;
          }
          city.pinchDist = dist;
        }
      },
      { passive: false }
    );

    window.addEventListener("keydown", (ev) => {
      const tag = (ev.target && ev.target.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      const key = ev.key.toLowerCase();
      city.keys[key] = true;
      if (ev.key === "+" || ev.key === "=") {
        cam.tz = clamp(cam.tz * 1.12, MIN_ZOOM, MAX_ZOOM);
        ev.preventDefault();
      } else if (ev.key === "-" || ev.key === "_") {
        cam.tz = clamp(cam.tz * 0.9, MIN_ZOOM, MAX_ZOOM);
        ev.preventDefault();
      } else if (ev.key === "0") {
        jumpTo("overview", false);
        ev.preventDefault();
      } else if (ev.key === "Escape") {
        closeInspector();
      } else if ((ev.key === "Enter" || ev.key === " ") && document.activeElement === canvas) {
        inspectLandmark(city.hoverJump && city.hoverJump !== "overview" ? city.hoverJump : "capitol", false);
        ev.preventDefault();
      }
    });
    window.addEventListener("keyup", (ev) => {
      city.keys[ev.key.toLowerCase()] = false;
    });

    document.querySelectorAll(".city-jump-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const jump = btn.getAttribute("data-jump");
        jumpTo(jump, false);
        if (jump && jump !== "overview") {
          openInspector(jump);
          const wrap = document.getElementById("city-canvas-wrap");
          if (wrap && wrap.scrollIntoView) wrap.scrollIntoView({ block: "nearest", behavior: city.reducedMotion ? "auto" : "smooth" });
        } else closeInspector();
      });
    });
    document.querySelectorAll(".landmark-chip").forEach((btn) => {
      btn.addEventListener("click", () => inspectLandmark(btn.getAttribute("data-landmark"), false));
    });
    const inspectorClose = document.getElementById("inspector-close");
    if (inspectorClose) inspectorClose.addEventListener("click", closeInspector);

    const weatherBtn = document.getElementById("city-weather-btn");
    if (weatherBtn) {
      weatherBtn.addEventListener("click", () => {
        city.atmosphere = city.atmosphere === "CLEAR" ? "CYBER RAIN" : "CLEAR";
        weatherBtn.textContent = city.atmosphere;
        weatherBtn.setAttribute("aria-pressed", city.atmosphere === "CYBER RAIN" ? "true" : "false");
        announceCity("Atmosphere set to " + city.atmosphere);
      });
    }

    const motionBtn = document.getElementById("city-motion-btn");
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    function applyReducedMotion(on) {
      city.reducedMotion = Boolean(on);
      document.body.classList.toggle("reduced-motion", city.reducedMotion);
      if (motionBtn) {
        motionBtn.setAttribute("aria-pressed", city.reducedMotion ? "true" : "false");
        motionBtn.textContent = city.reducedMotion ? "MOTION CALMED" : "REDUCED MOTION";
      }
    }
    applyReducedMotion(media.matches);
    if (media.addEventListener) media.addEventListener("change", (ev) => applyReducedMotion(ev.matches));
    if (motionBtn) {
      motionBtn.addEventListener("click", () => applyReducedMotion(!city.reducedMotion));
    }
    const simBtn = document.getElementById("city-sim-btn");
    if (simBtn) simBtn.addEventListener("click", startVisualSim);
    const fsBtn = document.getElementById("city-fullscreen-btn");
    if (fsBtn) {
      fsBtn.addEventListener("click", async () => {
        const panel = document.querySelector(".city-panel");
        if (!panel) return;
        try {
          if (!document.fullscreenElement) await panel.requestFullscreen();
          else await document.exitFullscreen();
        } catch (e) {}
      });
    }
  }

  function applyKeys(dt) {
    const step = 420 * dt / cam.zoom;
    if (city.keys.w || city.keys.arrowup) cam.ty -= step;
    if (city.keys.s || city.keys.arrowdown) cam.ty += step;
    if (city.keys.a || city.keys.arrowleft) cam.tx -= step;
    if (city.keys.d || city.keys.arrowright) cam.tx += step;
    clampCamera();
  }

  function drawCity(ts) {
    const canvas = document.getElementById("city-canvas");
    if (!canvas) {
      requestAnimationFrame(drawCity);
      return;
    }
    const { cssW, cssH } = canvasMetrics(canvas);
    const resized = city.viewW !== cssW || city.viewH !== cssH;
    city.viewW = cssW;
    city.viewH = cssH;
    if (!city.bound) {
      seedWorld();
      bindControls(canvas);
      city.bound = true;
      const requestedJump = new URLSearchParams(location.search).get("jump");
      jumpTo(requestedJump && JUMPS[requestedJump] ? requestedJump : "overview");
      if (new URLSearchParams(location.search).get("sim") === "1") startVisualSim();
    } else if (resized && city.hoverJump === "overview") {
      jumpTo("overview");
    }
    if (cssW < 20 || cssH < 20) {
      requestAnimationFrame(drawCity);
      return;
    }
    const dpr = window.devicePixelRatio || 1;
    const bw = Math.round(cssW * dpr);
    const bh = Math.round(cssH * dpr);
    if (canvas.width !== bw || canvas.height !== bh) {
      canvas.width = bw;
      canvas.height = bh;
    }
    canvas.style.width = cssW + "px";
    canvas.style.height = cssH + "px";

    const now = ts || performance.now();
    const dt = city.lastTs ? Math.min(0.05, (now - city.lastTs) / 1000) : 0.016;
    city.lastTs = now;
    city.t += dt;
    tickVisualSim(now);
    applyKeys(dt);
    cam.x = lerp(cam.x, cam.tx, 0.12);
    cam.y = lerp(cam.y, cam.ty, 0.12);
    cam.zoom = lerp(cam.zoom, cam.tz, city.reducedMotion ? 1 : 0.12);
    if (city.inspector && Math.floor(city.t * 2) !== city._inspectorTick) {
      city._inspectorTick = Math.floor(city.t * 2);
      openInspector(city.inspector, true);
    }

    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);
    ctx.save();
    ctx.translate(cssW / 2, cssH / 2);
    ctx.scale(cam.zoom, cam.zoom);
    ctx.translate(-cam.x, -cam.y);
    drawWorld(ctx, dt);
    ctx.restore();
    drawMinimap(ctx, cssW, cssH);
    if (city.sim && city.sim.active) {
      ctx.fillStyle = "rgba(251, 191, 36, 0.92)";
      ctx.fillRect(12, 12, 108, 22);
      ctx.fillStyle = "#04120c";
      ctx.font = "800 11px JetBrains Mono, monospace";
      ctx.textAlign = "center";
      ctx.fillText("VISUAL SIM", 66, 27);
    }
    requestAnimationFrame(drawCity);
  }

  requestAnimationFrame(drawCity);
})();
