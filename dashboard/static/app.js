/* AI Trading Desk — pixel floor telemetry, ticker tape, sidebar, inspector */

const state = {
  mode: "DEMO",
  kill_switch: false,
  account: null,
  agents: {},
  equity_history: [],
  tape_symbol: "NVDA",
  candles: [],
  volume_feed: [],
  decisions: [],
  active_pipeline: { stage: "IDLE", symbol: null },
  stats: {},
  earnings: {},
  department_health: {},
  runtime: {},
  learning_summary: {},
  market_screen: { tickers: [], bars: {}, active_symbol: "NVDA", desks: {}, real_data: false },
  live_desks: { news: {}, social: {}, chart: {}, size: {}, vet: {}, chief: {}, source_flags: {} },
};

window.deskState = state;
window.floorReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function fmtMoney(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "$0.00";
  return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtSigned(v, prefix = "", suffix = "") {
  const n = Number(v || 0);
  const sign = n >= 0 ? "+" : "-";
  return sign + prefix + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + suffix;
}

function announce(message) {
  const live = document.getElementById("floor-live-status");
  if (live && message) live.textContent = message;
}

function tickerRows() {
  return (state.market_screen && state.market_screen.tickers) || [];
}

function renderHeader() {
  const badge = document.getElementById("mode-badge");
  badge.textContent = state.mode || "DEMO";
  badge.className = "pill " + (state.mode === "PAPER" ? "pill-paper" : "pill-demo");

  const acct = state.account || {};
  const session = acct.market_session || (acct.market_open ? "OPEN" : "CLOSED");
  const marketEl = document.getElementById("market-status");
  marketEl.textContent = session;
  marketEl.className = "pill pill-market";

  const killBtn = document.getElementById("kill-switch-btn");
  killBtn.textContent = state.kill_switch ? "KILL SWITCH: ON" : "KILL SWITCH";
  killBtn.classList.toggle("active", Boolean(state.kill_switch));
  killBtn.setAttribute("aria-pressed", state.kill_switch ? "true" : "false");
}

function renderTickerTape() {
  const track = document.getElementById("ticker-tape-track");
  const rows = tickerRows();
  if (!rows.length) {
    track.innerHTML = "<span>WAITING FOR REAL WATCHLIST QUOTES…</span>";
    return;
  }
  const html = rows.map((row) => {
    const chg = Number(row.change_pct || 0);
    const arrow = chg >= 0 ? "▲" : "▼";
    const cls = chg >= 0 ? "up" : "down";
    return `<button type="button" class="${cls}" data-symbol="${row.symbol}">${row.symbol} $${Number(row.price || 0).toFixed(2)} ${arrow}${Math.abs(chg).toFixed(2)}%</button>`;
  }).join("");
  track.innerHTML = html + html;
  track.querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("click", () => focusSymbol(btn.getAttribute("data-symbol")));
  });
}

function healthFor(deptId) {
  const depts = (state.department_health && state.department_health.departments) || {};
  return depts[deptId] || { health_pct: 100, update_needed_pct: 0 };
}

function agentState(name) {
  const agent = (state.agents && state.agents[name]) || {};
  const st = agent.state || "IDLE";
  return st === "IDLE" || st === "COMPLETE" ? (st === "COMPLETE" ? "ACTIVE" : "IDLE") : "ACTIVE";
}

function renderBotCards() {
  const desks = (state.market_screen && state.market_screen.desks) || {};
  const live = state.live_desks || {};
  const mapping = [
    ["chief", "skeptic", live.chief],
    ["news", "news_catalyst", live.news],
    ["social", "news_catalyst", live.social],
    ["chart", "volume_scanner", live.chart],
    ["size", "tactician", live.size],
    ["vet", "skeptic", live.vet],
  ];
  mapping.forEach(([cardId, agentName, desk]) => {
    const card = document.querySelector(`.bot-card[data-bot="${cardId}"]`);
    if (!card) return;
    const health = healthFor(agentName);
    const liveState = agentState(agentName);
    const pill = card.querySelector('[data-role="state"]');
    pill.textContent = liveState;
    pill.className = "bot-pill" + (liveState === "IDLE" ? " idle" : "");
    let metric = (desk && desk.summary) || "";
    if (cardId === "size" && desk) {
      metric = `${desk.size_label || "SIZE"} · ATR ${Number(desk.atr || 0).toFixed(2)} · meter ${(desk.risk_meter && desk.risk_meter.color) || "green"}`;
    } else if (cardId === "chart" && desk) {
      const mon = ((desk.monitors || [])[0]) || {};
      metric = `${mon.label || "BTC-USD 1m"} · last ${Number(mon.last || 0).toFixed(2)}`;
    } else if (cardId === "news" && desk) {
      const top = ((desk.headlines || [])[0] || {}).title || "Live headlines";
      metric = String(top).slice(0, 64);
    } else if (cardId === "social" && desk) {
      const spike = ((desk.mentions || [])[0]) || {};
      metric = spike.symbol ? `$${spike.symbol} chatter ${Number(spike.spike || 1).toFixed(1)}x` : `${(desk.posts || []).length} live posts`;
    } else if (cardId === "vet" && desk) {
      metric = desk.summary || "Vetting live checklist";
    } else if (cardId === "chief" && desk) {
      const ticket = desk.ticket || {};
      metric = ticket.ticker ? `${ticket.status || ""} ${ticket.side || ""} ${ticket.qty || ""} ${ticket.ticker}` : (desk.summary || "Standing by");
    }
    card.querySelector('[data-role="metric"]').textContent = metric;
    card.querySelector('[data-role="health"]').textContent = health.health_pct + "%";
    card.querySelector('[data-role="update"]').textContent = health.update_needed_pct + "%";
    card.querySelector('[data-role="health-bar"]').style.width = health.health_pct + "%";
    card.querySelector('[data-role="update-bar"]').style.width = health.update_needed_pct + "%";
  });
}

function renderBalance() {
  const acct = state.account || {};
  const earn = state.earnings || {};
  const equity = Number(earn.current_equity != null ? earn.current_equity : acct.equity || 100000);
  document.getElementById("balance-equity").textContent = fmtMoney(equity);

  const total = Number(earn.total_pnl != null ? earn.total_pnl : equity - 100000);
  const totalPct = Number(earn.total_pnl_pct != null ? earn.total_pnl_pct : 0);
  const day = Number(earn.day_pnl != null ? earn.day_pnl : acct.day_pnl || 0);
  const dayPct = Number(earn.day_pnl_pct != null ? earn.day_pnl_pct : acct.day_pnl_pct || 0);

  const setPnl = (id, value, prefix, suffix) => {
    const el = document.getElementById(id);
    el.textContent = fmtSigned(value, prefix, suffix);
    el.className = "mono " + (value >= 0 ? "pos" : "neg");
  };
  setPnl("balance-total-pnl", total, "$", "");
  setPnl("balance-total-pct", totalPct, "", "%");
  setPnl("balance-day-pnl", day, "$", "");
  setPnl("balance-day-pct", dayPct, "", "%");
  drawEquityChart();
}

function renderAnalysis() {
  const screen = state.market_screen || {};
  const desks = screen.desks || {};
  const learn = state.learning_summary || {};
  const symbol = screen.active_symbol || "NVDA";
  const source = screen.source_label || (screen.real_data ? "REAL DATA" : "DEMO CANDLES");
  document.getElementById("analysis-symbol").textContent = symbol + " · " + source;
  document.getElementById("stage-symbol").textContent = symbol;
  document.getElementById("stage-source").textContent = source;
  document.getElementById("stage-pipeline").textContent = (state.active_pipeline && state.active_pipeline.stage) || "IDLE";

  const chief = desks.chief || {};
  const verdict = chief.command
    ? `${chief.command} ${chief.symbol || symbol} (${chief.confidence || 0}%) — ${chief.reasoning || chief.summary || ""}`
    : (chief.reasoning || chief.summary || "Chief standing by for the next real setup.");
  document.getElementById("analysis-verdict").textContent = verdict;

  const list = document.getElementById("analysis-lessons");
  const lessons = learn.recent_lessons || [];
  list.innerHTML = "";
  if (!lessons.length) {
    const li = document.createElement("li");
    li.textContent = "Collecting first closed-trade outcomes…";
    list.appendChild(li);
  } else {
    lessons.forEach((lesson) => {
      const li = document.createElement("li");
      li.textContent = lesson;
      list.appendChild(li);
    });
  }

  const acct = state.account || {};
  const open = (acct.open_positions && acct.open_positions.length) || 0;
  const wins = Number((learn.wins != null ? learn.wins : state.stats.wins) || 0);
  const losses = Number((learn.losses != null ? learn.losses : state.stats.losses) || 0);
  const session = acct.market_session || (acct.market_open ? "OPEN" : "MARKET CLOSED");
  document.getElementById("desk-status-strip").textContent =
    `LIVE DESK • ${open} OPEN • ${wins}W ${losses}L • ${session}`;
}

function drawEquityChart() {
  const canvas = document.getElementById("equity-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth || 320;
  const cssH = canvas.clientHeight || 88;
  canvas.width = Math.floor(cssW * dpr);
  canvas.height = Math.floor(cssH * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cssW, cssH);

  const pts = (state.equity_history || []).map((p) => Number(p.equity)).filter((n) => n > 0);
  if (pts.length < 2) {
    ctx.strokeStyle = "rgba(57,255,136,0.35)";
    ctx.beginPath();
    ctx.moveTo(0, cssH * 0.6);
    ctx.lineTo(cssW, cssH * 0.55);
    ctx.stroke();
    return;
  }
  const min = Math.min.apply(null, pts);
  const max = Math.max.apply(null, pts);
  const span = Math.max(1, max - min);
  ctx.beginPath();
  pts.forEach((v, i) => {
    const x = (i / (pts.length - 1)) * cssW;
    const y = cssH - 8 - ((v - min) / span) * (cssH - 16);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = "#39ff88";
  ctx.lineWidth = 2;
  ctx.shadowColor = "#39ff88";
  ctx.shadowBlur = 8;
  ctx.stroke();
  ctx.shadowBlur = 0;
  ctx.lineTo(cssW, cssH);
  ctx.lineTo(0, cssH);
  ctx.closePath();
  const grad = ctx.createLinearGradient(0, 0, 0, cssH);
  grad.addColorStop(0, "rgba(57,255,136,0.35)");
  grad.addColorStop(1, "rgba(57,255,136,0.02)");
  ctx.fillStyle = grad;
  ctx.fill();
}

function renderAll() {
  renderHeader();
  renderTickerTape();
  renderBotCards();
  renderBalance();
  renderAnalysis();
  if (typeof window.floorOnState === "function") window.floorOnState(state);
}

function applySnapshot(snap) {
  Object.assign(state, snap);
  if (snap.market_screen) state.market_screen = snap.market_screen;
  if (snap.live_desks) state.live_desks = snap.live_desks;
  renderAll();
}

function handleEvent(msg) {
  const { type, data } = msg;
  if (type === "snapshot") {
    applySnapshot(data);
  } else if (type === "account_update") {
    state.account = data.account;
    if (data.equity_point) {
      state.equity_history.push(data.equity_point);
      if (state.equity_history.length > 120) state.equity_history.shift();
    }
    if (data.stats) state.stats = data.stats;
    if (data.earnings) state.earnings = data.earnings;
    if (data.department_health) state.department_health = data.department_health;
    if (data.learning_summary) state.learning_summary = data.learning_summary;
    renderAll();
  } else if (type === "agent_status") {
    state.agents[data.name] = data;
    renderBotCards();
    if (typeof window.floorOnState === "function") window.floorOnState(state);
  } else if (type === "volume_anomaly") {
    state.volume_feed.unshift(data);
    if (state.volume_feed.length > 25) state.volume_feed.pop();
  } else if (type === "tape_candles") {
    state.tape_symbol = data.symbol;
    state.candles = data.candles || [];
  } else if (type === "pipeline_stage") {
    if (data.department_health) state.department_health = data.department_health;
    if (data.earnings) state.earnings = data.earnings;
    if (data.learning_summary) state.learning_summary = data.learning_summary;
    const pipeline = Object.assign({}, data);
    delete pipeline.department_health;
    delete pipeline.earnings;
    delete pipeline.learning_summary;
    state.active_pipeline = pipeline;
    if (typeof window.floorOnPipeline === "function") window.floorOnPipeline(pipeline);
    renderAll();
    announce("Pipeline " + (pipeline.stage || "IDLE") + (pipeline.symbol ? " on " + pipeline.symbol : ""));
  } else if (type === "decision") {
    state.decisions.unshift(data.record);
    if (state.decisions.length > 40) state.decisions.pop();
    if (data.stats) state.stats = data.stats;
    if (data.earnings) state.earnings = data.earnings;
    if (data.department_health) state.department_health = data.department_health;
    if (data.learning_summary) state.learning_summary = data.learning_summary;
    renderAll();
  } else if (type === "kill_switch") {
    state.kill_switch = Boolean(data.active);
    renderHeader();
  } else if (type === "learning_update") {
    state.learning_summary = data || {};
    renderAnalysis();
  } else if (type === "market_screen") {
    state.market_screen = data || state.market_screen;
    renderAll();
  } else if (type === "live_desks") {
    state.live_desks = data || state.live_desks;
    renderAll();
  }
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(proto + "//" + location.host + "/ws");
  const dot = document.getElementById("ws-status");
  ws.onopen = () => dot.classList.remove("offline");
  ws.onmessage = (ev) => {
    try { handleEvent(JSON.parse(ev.data)); } catch (e) { console.error("WS parse error", e); }
  };
  ws.onclose = () => {
    dot.classList.add("offline");
    setTimeout(connectWS, 2000);
  };
}

async function focusSymbol(symbol) {
  if (!symbol) return;
  try {
    const resp = await fetch("/api/market-screen/focus", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol }),
    });
    const data = await resp.json();
    state.market_screen = data;
    renderAll();
    announce(symbol + " loaded on the giant wall screen");
  } catch (e) {
    console.error(e);
  }
}
window.focusSymbol = focusSymbol;

function setupSearch() {
  const input = document.getElementById("ticker-search");
  const box = document.getElementById("search-suggest");
  const form = document.getElementById("ticker-search-form");
  function renderSuggest() {
    const q = input.value.trim().toUpperCase();
    const rows = tickerRows().filter((r) => !q || String(r.symbol).includes(q));
    if (!rows.length) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    box.innerHTML = rows.slice(0, 8).map((r) =>
      `<button type="button" data-symbol="${r.symbol}"><span>${r.symbol}</span><span>$${Number(r.price).toFixed(2)}</span></button>`
    ).join("");
    box.querySelectorAll("button").forEach((btn) => {
      btn.addEventListener("click", () => {
        focusSymbol(btn.getAttribute("data-symbol"));
        box.hidden = true;
        input.value = btn.getAttribute("data-symbol");
      });
    });
  }
  input.addEventListener("input", renderSuggest);
  input.addEventListener("focus", renderSuggest);
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const q = input.value.trim().toUpperCase();
    if (q) focusSymbol(q);
    box.hidden = true;
  });
  document.addEventListener("click", (ev) => {
    if (!form.contains(ev.target)) box.hidden = true;
  });
}

document.getElementById("kill-switch-btn").addEventListener("click", async () => {
  const resp = await fetch("/api/kill-switch", { method: "POST" });
  const data = await resp.json();
  state.kill_switch = Boolean(data.kill_switch);
  renderHeader();
});

document.getElementById("motion-btn").addEventListener("click", () => {
  window.floorReducedMotion = !window.floorReducedMotion;
  document.body.classList.toggle("reduced-motion", window.floorReducedMotion);
  const btn = document.getElementById("motion-btn");
  btn.setAttribute("aria-pressed", window.floorReducedMotion ? "true" : "false");
});

document.querySelectorAll(".bot-card").forEach((card) => {
  const open = () => {
    if (typeof window.floorInspect === "function") window.floorInspect(card.getAttribute("data-bot"));
  };
  card.addEventListener("click", open);
  card.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      open();
    }
  });
});

window.addEventListener("resize", () => drawEquityChart());

setupSearch();

fetch("/api/state", { cache: "no-store" })
  .then((r) => r.json())
  .then((snap) => applySnapshot(snap))
  .catch(() => {});

fetch("/api/market-screen", { cache: "no-store" })
  .then((r) => r.json())
  .then((screen) => {
    state.market_screen = screen;
    renderAll();
  })
  .catch(() => {});

fetch("/api/live-desks", { cache: "no-store" })
  .then((r) => r.json())
  .then((desks) => {
    state.live_desks = desks;
    renderAll();
  })
  .catch(() => {});

connectWS();
