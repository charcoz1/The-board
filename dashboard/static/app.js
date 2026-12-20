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
if (window.floorReducedMotion) {
  document.body.classList.add("reduced-motion");
}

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
  const mode = state.mode || "PAPER";
  const badge = document.getElementById("mode-badge");
  if (badge) {
    badge.textContent = mode === "DEMO" ? "PAPER" : mode;
    badge.className = "pill sr-only " + (mode === "LIVE" ? "pill-live" : "pill-paper");
  }

  const acct = state.account || {};
  const session = acct.market_session || (acct.market_open ? "OPEN" : "CLOSED");
  const closed = String(session).toUpperCase().indexOf("OPEN") < 0;
  const marketEl = document.getElementById("market-status");
  if (marketEl) {
    marketEl.textContent = closed ? "CLOSED" : "OPEN";
    marketEl.className = "pill pill-market sr-only";
  }
  const sessionBadge = document.getElementById("session-badge");
  if (sessionBadge) sessionBadge.textContent = (mode === "LIVE" ? "LIVE" : "PAPER") + " · " + (closed ? "CLOSED" : "OPEN");

  const killBtn = document.getElementById("kill-switch-btn");
  if (killBtn) {
    killBtn.textContent = state.kill_switch ? "KILL SWITCH: ON" : "KILL SWITCH";
    killBtn.classList.toggle("active", Boolean(state.kill_switch));
    killBtn.setAttribute("aria-pressed", state.kill_switch ? "true" : "false");
  }
}

let tapeOffset = 0;
let tapeWidth = 0;
function renderTickerTape() {
  const track = document.getElementById("ticker-tape-track");
  if (!track) return;
  const rows = tickerRows();
  if (!rows.length) {
    track.innerHTML = "<span>WAITING FOR REAL WATCHLIST QUOTES…</span>";
    return;
  }
  const html = rows.map((row) => {
    const chg = Number(row.change_pct || 0);
    const arrow = chg >= 0 ? "▲" : "▼";
    const cls = chg >= 0 ? "up" : "down";
    const stamp = row.price_timestamp ? " · " + row.price_timestamp : "";
    const badge = row.source_badge || (row.live === false ? "OFFLINE / STALE" : "");
    return `<button type="button" class="${cls}" data-symbol="${row.symbol}" title="${row.symbol} ${badge}${stamp}">${row.symbol} $${Number(row.price || 0).toFixed(2)} ${arrow}${Math.abs(chg).toFixed(2)}%${stamp}</button>`;
  }).join("");
  track.innerHTML = html + html;
  track.style.animation = "none";
  tapeWidth = track.scrollWidth / 2;
  track.querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("click", () => focusSymbol(btn.getAttribute("data-symbol")));
  });
}
function stepTicker() {
  const track = document.getElementById("ticker-tape-track");
  if (track && tapeWidth > 0 && !window.floorReducedMotion) {
    tapeOffset = (tapeOffset + 0.45) % tapeWidth;
    track.style.transform = "translate3d(" + (-tapeOffset) + "px,0,0)";
  }
  requestAnimationFrame(stepTicker);
}
requestAnimationFrame(stepTicker);

function healthFor(deptId) {
  const depts = (state.department_health && state.department_health.departments) || {};
  return depts[deptId] || { health_pct: 100, update_needed_pct: 0 };
}

function freshnessFor(cardId, desk) {
  const live = state.live_desks || {};
  const stamp = (desk && (desk.updated_at || desk.price_timestamp)) || live.updated_at;
  if (cardId === "social") {
    const posts = ((live.social || {}).posts || []).length;
    const reddit = ((live.social || {}).reddit || []).length;
    return Math.max(35, Math.min(100, 40 + posts * 2 + reddit * 2));
  }
  if (cardId === "chart") {
    const mon = (((live.chart || {}).monitors || [])[0]) || {};
    return mon.live === false ? 28 : 92;
  }
  if (cardId === "news") return ((live.news || {}).headlines || []).length ? 90 : 40;
  if (stamp) return 88;
  return Math.max(40, Number((healthFor("skeptic") || {}).health_pct || 70));
}

const activityLines = [];
window.pushActivity = function (line, opts) {
  const now = new Date().toLocaleTimeString("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" });
  const row = now + ", " + line;
  if (opts && opts.bottom) activityLines.push(row);
  else activityLines.unshift(row);
  if (activityLines.length > 40) {
    if (opts && opts.bottom) activityLines.shift();
    else activityLines.pop();
  }
  const box = document.getElementById("activity-log");
  if (box) box.innerHTML = activityLines.map((item) => `<div>${item}</div>`).join("");
};

let soundMuted = true;
let audioCtx = null;
window.playDeskSound = function (kind) {
  if (soundMuted) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.connect(gain); gain.connect(audioCtx.destination);
    osc.frequency.value = kind === "win" ? 880 : kind === "click" ? 420 : 660;
    gain.gain.value = 0.04;
    osc.start();
    osc.stop(audioCtx.currentTime + (kind === "win" ? 0.18 : 0.07));
  } catch (e) {}
};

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
      const last = mon.last ? Number(mon.last).toFixed(2) : "OFFLINE / STALE";
      metric = `${mon.label || "BTC-USD 1m"} · last ${last} · ${mon.price_timestamp || ""} · ${mon.source_badge || mon.source || ""}`;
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
      const status = String(ticket.status || "");
      const side = String(ticket.side || "");
      if (status.indexOf("CLOSED") >= 0 || side === "IDLE" || ticket.label === "CLOSED · IDLE") {
        metric = ticket.label || status || "CLOSED · IDLE";
      } else {
        metric = ticket.ticker ? `${ticket.side || ticket.status || "IDLE"} ${ticket.ticker}` : (desk.summary || "Standing by");
      }
    }
    card.querySelector('[data-role="metric"]').textContent = metric;
    card.querySelector('[data-role="health"]').textContent = health.health_pct + "%";
    const fresh = freshnessFor(cardId, desk);
    card.querySelector('[data-role="update"]').textContent = fresh + "%";
    card.querySelector('[data-role="health-bar"]').style.width = health.health_pct + "%";
    card.querySelector('[data-role="update-bar"]').style.width = fresh + "%";
    const status = (desk && desk.agent_status) || "";
    card.classList.toggle("agent-error", status === "ERROR");
    if (status === "ERROR") {
      pill.textContent = "ERROR";
      pill.className = "bot-pill error-badge";
      card.querySelector('[data-role="metric"]').textContent = "ERROR · " + ((desk && desk.agent_error) || "schema validation failed twice");
    }
  });
}

function renderBalance() {
  const acct = state.account || {};
  const earn = state.earnings || {};
  const equity = Number(earn.current_equity != null ? earn.current_equity : acct.equity || 100000);
  const eqEl = document.getElementById("balance-equity") || document.getElementById("hud-equity");
  if (!eqEl) return;
  const hudEq = document.getElementById("hud-equity");
  const prev = Number(eqEl.getAttribute("data-equity") || equity);
  eqEl.setAttribute("data-equity", String(equity));
  if (Math.abs(equity - prev) > 0.009 && !window.floorReducedMotion) {
    const start = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - start) / 500);
      eqEl.textContent = fmtMoney(prev + (equity - prev) * t);
      if (t < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    if (typeof window.floorTradeFx === "function") window.floorTradeFx("close", equity >= prev);
  } else {
    eqEl.textContent = fmtMoney(equity);
  }
  if (hudEq) hudEq.textContent = fmtMoney(equity);

  const total = Number(earn.total_pnl != null ? earn.total_pnl : equity - 100000);
  const totalPct = Number(earn.total_pnl_pct != null ? earn.total_pnl_pct : 0);
  const day = Number(earn.day_pnl != null ? earn.day_pnl : acct.day_pnl || 0);
  const dayPct = Number(earn.day_pnl_pct != null ? earn.day_pnl_pct : acct.day_pnl_pct || 0);

  const setPnl = (id, value, prefix, suffix) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = fmtSigned(value, prefix, suffix);
    const hidden = el.classList.contains("sr-only") ? " sr-only" : "";
    el.className = "mono " + (value >= 0 ? "pos" : "neg") + hidden;
  };
  setPnl("balance-total-pnl", total, "$", "");
  setPnl("balance-total-pct", totalPct, "", "%");
  setPnl("balance-day-pnl", day, "$", "");
  setPnl("balance-day-pct", dayPct, "", "%");
  setPnl("hud-day-pnl", day, "$", "");
  drawEquityChart();
}

function renderAnalysis() {
  const screen = state.market_screen || {};
  const desks = screen.desks || {};
  const learn = state.learning_summary || {};
  const symbol = screen.active_symbol || "NVDA";
  const source = screen.source_label || (screen.real_data ? "REAL DATA" : "DEMO CANDLES");
  const analysisSymbol = document.getElementById("analysis-symbol");
  if (analysisSymbol) analysisSymbol.textContent = symbol + " · " + source;
  const stageSymbol = document.getElementById("stage-symbol");
  if (stageSymbol) stageSymbol.textContent = symbol;
  const stamp = screen.price_timestamp || ((screen.desks || {}).big_screen || {}).price_timestamp || "";
  const stageSource = document.getElementById("stage-source");
  if (stageSource) stageSource.textContent = source + (stamp ? " · " + stamp : "");
  const stagePipeline = document.getElementById("stage-pipeline");
  if (stagePipeline) stagePipeline.textContent = (state.active_pipeline && state.active_pipeline.stage) || "IDLE";

  const analysisVerdict = document.getElementById("analysis-verdict");
  if (analysisVerdict) analysisVerdict.textContent =
    "Bots never change their own rules. Proposals wait for Eli's approval.";

  const versionEl = document.getElementById("learn-version");
  const countEl = document.getElementById("learn-count");
  const pendingEl = document.getElementById("learn-pending");
  const driftEl = document.getElementById("learn-drift");
  const sampleEl = document.getElementById("learn-sample");
  const journalCount = Number(learn.journal_trade_count != null ? learn.journal_trade_count : learn.closed_trades || 0);
  if (versionEl) versionEl.textContent = learn.active_strategy_version || "v1.0";
  if (countEl) countEl.textContent = String(journalCount);
  if (pendingEl) pendingEl.textContent = String(learn.pending_proposals || 0);
  const driftPaused = Boolean(learn.drift_paused || (learn.drift && learn.drift.drift_paused));
  if (driftEl) {
    driftEl.textContent = driftPaused ? "DRIFT PAUSED" : "OK";
    driftEl.className = "mono sr-only " + (driftPaused ? "neg" : "accent-emerald");
  }
  if (sampleEl) {
    sampleEl.textContent = journalCount < 50
      ? `${journalCount} / 50 trades — NOT ENOUGH DATA`
      : `${journalCount} journal trades · expectancy ${Number(learn.expectancy || 0).toFixed(2)}R`;
  }
  const banner = document.getElementById("drift-banner");
  if (banner) banner.hidden = !driftPaused;

  const acct = state.account || {};
  const open = (acct.open_positions && acct.open_positions.length) || 0;
  const wins = Number((learn.wins != null ? learn.wins : state.stats.wins) || 0);
  const losses = Number((learn.losses != null ? learn.losses : state.stats.losses) || 0);
  const session = acct.market_session || (acct.market_open ? "OPEN" : "MARKET CLOSED");
  const strip = document.getElementById("desk-status-strip");
  if (strip) strip.textContent = `LIVE DESK • ${open} OPEN • ${wins}W ${losses}L • ${session}`;
}

function drawEquityChart() {
  const canvas = document.getElementById("equity-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;
  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth || 320;
  const cssH = canvas.clientHeight || 88;
  canvas.width = Math.floor(cssW * dpr);
  canvas.height = Math.floor(cssH * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cssW, cssH);

  const pts = (state.equity_history || []).map((p) => Number(p.equity)).filter((n) => n > 0);
  if (pts.length < 2) {
    ctx.strokeStyle = "rgba(24,242,122,0.35)";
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
  ctx.strokeStyle = "#18f27a";
  ctx.lineWidth = 2;
  ctx.shadowColor = "#18f27a";
  ctx.shadowBlur = 8;
  ctx.stroke();
  ctx.shadowBlur = 0;
  ctx.lineTo(cssW, cssH);
  ctx.lineTo(0, cssH);
  ctx.closePath();
  const grad = ctx.createLinearGradient(0, 0, 0, cssH);
  grad.addColorStop(0, "rgba(24,242,122,0.35)");
  grad.addColorStop(1, "rgba(24,242,122,0.02)");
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
    const what = ((state.live_desks.chart || {}).what_i_see) || ((state.live_desks.cognition || {}).what_i_see);
    if (what && what !== window._lastWhatISee) {
      window._lastWhatISee = what;
      pushActivity("AJ what_i_see: " + what);
    }
    const banner = ((state.live_desks.chief || {}).similar_trades_banner) || ((state.live_desks.cognition || {}).similar_trades_banner);
    if (banner && banner !== window._lastSimilarBanner) {
      window._lastSimilarBanner = banner;
      pushActivity("Elijah " + banner);
    }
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
  if (!input || !box || !form) return;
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

const killSwitchBtn = document.getElementById("kill-switch-btn");
if (killSwitchBtn) killSwitchBtn.addEventListener("click", async () => {
  const resp = await fetch("/api/kill-switch", { method: "POST" });
  const data = await resp.json();
  state.kill_switch = Boolean(data.kill_switch);
  renderHeader();
});

const soundBtn = document.getElementById("sound-btn");
if (soundBtn) soundBtn.addEventListener("click", () => {
  soundMuted = !soundMuted;
  soundBtn.textContent = soundMuted ? "Sound" : "Sound On";
  soundBtn.setAttribute("aria-label", soundMuted ? "SOUND MUTED" : "SOUND ON");
  soundBtn.setAttribute("title", soundMuted ? "SOUND MUTED" : "SOUND ON");
  soundBtn.setAttribute("aria-pressed", soundMuted ? "false" : "true");
});

const testFxBtn = document.getElementById("test-trade-fx-btn");
if (testFxBtn) testFxBtn.addEventListener("click", () => {
  if (typeof window.floorTradeFx === "function") window.floorTradeFx("test", true);
  announce("Trade FX preview");
});

const motionBtnEl = document.getElementById("motion-btn");
if (motionBtnEl) motionBtnEl.addEventListener("click", () => {
  window.floorReducedMotion = !window.floorReducedMotion;
  document.body.classList.toggle("reduced-motion", window.floorReducedMotion);
  const btn = document.getElementById("motion-btn");
  btn.setAttribute("aria-pressed", window.floorReducedMotion ? "true" : "false");
  btn.textContent = window.floorReducedMotion ? "Motion On" : "Motion";
  btn.setAttribute("aria-label", window.floorReducedMotion ? "REDUCED MOTION ON" : "REDUCED MOTION");
});
if (window.floorReducedMotion) {
  const motionBtn = document.getElementById("motion-btn");
  motionBtn.setAttribute("aria-pressed", "true");
  motionBtn.textContent = "Motion On";
  motionBtn.setAttribute("aria-label", "REDUCED MOTION ON");
}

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

document.querySelectorAll("[data-click]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = document.getElementById(btn.getAttribute("data-click"));
    if (target) target.click();
  });
});

window.addEventListener("resize", () => drawEquityChart());

const learningLabState = { tab: "stats", payload: null };

function badgeFor(bucket) {
  if (!bucket) return "";
  if ((bucket.trades || 0) < 50) {
    return `<span class="sample-badge ned">${bucket.trades || 0} / 50 trades — NOT ENOUGH DATA</span>`;
  }
  if (bucket.split_half_passed) {
    return `<span class="sample-badge ok">split-half ✓ ${bucket.trades} trades</span>`;
  }
  return `<span class="sample-badge warn">INCONSISTENT ACROSS HALVES</span>`;
}

function metricLine(bucket) {
  if (!bucket) return "";
  return `n=${bucket.trades} · win ${Number(bucket.win_rate || 0).toFixed(1)}% · avg R ${Number(bucket.avg_r || 0).toFixed(2)} · exp ${Number(bucket.expectancy || 0).toFixed(2)} · PF ${Number(bucket.profit_factor || 0).toFixed(2)} · DD ${Number((bucket.max_drawdown && bucket.max_drawdown.r) || bucket.max_drawdown_r || 0).toFixed(2)}R · streak ${bucket.longest_losing_streak || 0}`;
}

function renderBucketTable(title, buckets) {
  const rows = Object.values(buckets || {}).map((b) =>
    `<tr><td>${b.name}</td><td>${metricLine(b)}</td><td>${badgeFor(b)}</td></tr>`
  ).join("") || `<tr><td colspan="3">No buckets yet</td></tr>`;
  return `<h3>${title}</h3><table class="learn-table"><thead><tr><th>Bucket</th><th>Metrics</th><th>Sample</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function renderLearningTab() {
  const body = document.getElementById("learning-lab-body");
  const payload = learningLabState.payload || {};
  const stats = payload.stats || {};
  const tab = learningLabState.tab;
  if (tab === "stats") {
    const agents = stats.agents || {};
    const agentRows = Object.keys(agents).map((name) => {
      const a = agents[name];
      return `<tr><td>${name}</td><td>${a.label || a.sample_status}</td><td>delta ${a.value_add_delta == null ? "—" : a.value_add_delta}</td><td>${a.adds_value ? "adds value" : (a.sample_status || "")}</td></tr>`;
    }).join("");
    body.innerHTML = `
      <p class="learn-note">No conclusions below 50 trades. Split-half consistency is required even after 50.</p>
      ${renderBucketTable("Setups", stats.setups)}
      ${renderBucketTable("Markets", stats.markets)}
      ${renderBucketTable("Sessions", stats.sessions)}
      ${renderBucketTable("Market Conditions", stats.conditions)}
      <h3>Agents</h3>
      <table class="learn-table"><thead><tr><th>Agent</th><th>Sample</th><th>Value-add</th><th>Verdict</th></tr></thead><tbody>${agentRows || "<tr><td colspan='4'>No agent stats yet</td></tr>"}</tbody></table>
    `;
  } else if (tab === "journal") {
    const trades = payload.journal || [];
    const rows = trades.slice().reverse().slice(0, 200).map((t) =>
      `<tr><td>${t.trade_id}</td><td>${t.timestamp_utc || ""}</td><td>${t.mode}</td><td>${t.market}</td><td>${t.setup_name}</td><td>${t.side}</td><td>${t.strategy_version}</td><td>${t.prompt_versions || "—"}</td><td>${t.exit_reason || t.status}</td><td>${t.result_r == null ? "—" : t.result_r}</td><td>${t.result_dollars == null ? "—" : t.result_dollars}</td></tr>`
    ).join("") || `<tr><td colspan="11">Journal is empty</td></tr>`;
    body.innerHTML = `
      <div class="learning-actions">
        <a class="action-btn" href="/api/learning/journal.csv">Export CSV</a>
      </div>
      <table class="learn-table"><thead><tr><th>ID</th><th>UTC</th><th>Mode</th><th>Market</th><th>Setup</th><th>Side</th><th>Ver</th><th>Prompts</th><th>Exit</th><th>R</th><th>$</th></tr></thead><tbody>${rows}</tbody></table>
    `;
  } else if (tab === "weekly") {
    const report = payload.weekly_report || {};
    const proposals = (payload.proposals || []).filter((p) => p.status === "pending_approval");
    const best = (report.top_best || []).map((b) => `<li>${b.name}: exp ${b.expectancy} · ${badgeFor(b)}</li>`).join("") || "<li>NOT ENOUGH DATA (need 50+ trades)</li>";
    const worst = (report.top_worst || []).map((b) => `<li>${b.name}: exp ${b.expectancy} · ${badgeFor(b)}</li>`).join("") || "<li>NOT ENOUGH DATA (need 50+ trades)</li>";
    const agents = (report.agents_not_adding_value || []).map((a) => `<tr><td>${a.agent}</td><td>${a.status}</td><td>${a.value_add_delta == null ? "—" : a.value_add_delta}</td></tr>`).join("") || "<tr><td colspan='3'>NOT ENOUGH DATA</td></tr>";
    const propHtml = proposals.map((p) => `
      <article class="proposal-card">
        <strong>${p.title}</strong>
        <p>${p.exact_rule_change.key}: ${JSON.stringify(p.exact_rule_change.current_value)} → ${JSON.stringify(p.exact_rule_change.proposed_value)}</p>
        <p>Sample ${p.sample_size} · status ${p.status}</p>
        <button type="button" class="action-btn sim-btn" data-approve="${p.proposal_id}">Approve → Backtest &amp; Shadow Test</button>
        <button type="button" class="action-btn" data-reject="${p.proposal_id}">Reject</button>
      </article>
    `).join("") || "<p>No pending proposals. Bots never auto-apply rule changes.</p>";
    body.innerHTML = `
      <div class="lab-stack">
        <div class="lab-panel">
          <button type="button" id="generate-weekly" class="action-btn sim-btn">Generate Weekly Report</button>
          <p>Ranking: ${report.ranking_status || "NOT ENOUGH DATA (need 50+ trades)"}</p>
        </div>
        <div class="lab-panel"><h3>Top 3 Best</h3><ul>${best}</ul></div>
        <div class="lab-panel"><h3>Top 3 Worst</h3><ul>${worst}</ul></div>
        <div class="lab-panel">
          <h3>Agents Not Adding Value</h3>
          <table class="learn-table"><thead><tr><th>Agent</th><th>Status</th><th>Delta</th></tr></thead><tbody>${agents}</tbody></table>
        </div>
        <div class="lab-panel"><h3>Pending Proposals</h3>${propHtml}</div>
      </div>
    `;
    const gen = document.getElementById("generate-weekly");
    if (gen) gen.addEventListener("click", async () => {
      await fetch("/api/learning/weekly-report/generate", { method: "POST" });
      await loadLearningLab();
    });
    body.querySelectorAll("[data-approve]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await fetch("/api/learning/proposals/" + btn.getAttribute("data-approve") + "/approve", { method: "POST" });
        await loadLearningLab();
      });
    });
    body.querySelectorAll("[data-reject]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await fetch("/api/learning/proposals/" + btn.getAttribute("data-reject") + "/reject", { method: "POST" });
        await loadLearningLab();
      });
    });
  } else if (tab === "versions") {
    const versions = payload.versions || [];
    const shadow = payload.shadow || {};
    const changelog = payload.changelog || [];
    const canPromote = shadow.active && shadow.gate_sample_or_time && shadow.beats_expectancy && shadow.beats_drawdown && shadow.backtest && shadow.backtest.passed;
    const versionRows = versions.map((v) => `
      <tr>
        <td>${v.version}</td><td>${v.status}</td>
        <td>${v.status !== "active" && v.status !== "shadow_testing" ? `<button type="button" class="action-btn" data-rollback="${v.version}">One-Click Rollback</button>` : ""}</td>
      </tr>`).join("");
    const fmtDate = (value) => {
      if (!value) return "—";
      const dt = new Date(value);
      return Number.isNaN(dt.getTime()) ? String(value) : dt.toISOString().replace("T", " ").slice(0, 19) + " UTC";
    };
    const changeRows = changelog.map((c) => `<tr><td>${fmtDate(c.date)}</td><td>${c.version}</td><td>${c.status}</td><td>${c.what_changed}</td><td>${c.why}</td></tr>`).join("");
    const candExp = shadow.candidate_metrics ? shadow.candidate_metrics.expectancy : "n/a";
    const actExp = shadow.active_metrics ? shadow.active_metrics.expectancy : "n/a";
    const candDd = shadow.candidate_metrics ? shadow.candidate_metrics.max_drawdown_r : "n/a";
    const actDd = shadow.active_metrics ? shadow.active_metrics.max_drawdown_r : "n/a";
    body.innerHTML = `
      <div class="lab-stack">
        <div class="lab-panel"><p>Active version: <strong>${(payload.summary && payload.summary.active_strategy_version) || "v1.0"}</strong></p></div>
        <div class="lab-panel">
          <h3>Shadow / Side-by-Side Testing</h3>
          <p>${shadow.active ? shadow.candidate_version : "No candidate in shadow testing"} · ${shadow.days || 0}/14 days · ${shadow.trades || 0}/50 trades</p>
          ${shadow.active ? `<div class="shadow-bar"><div class="shadow-fill" style="width:${shadow.progress_pct || 0}%"></div></div>` : ""}
          <p>Candidate expectancy ${candExp} vs active ${actExp}</p>
          <p>Candidate drawdown ${candDd} vs active ${actDd}</p>
          <button type="button" id="promote-btn" class="action-btn sim-btn" ${canPromote ? "" : "disabled"}>Promote</button>
        </div>
        <div class="lab-panel">
          <h3>Versions</h3>
          <table class="learn-table"><thead><tr><th>Version</th><th>Status</th><th></th></tr></thead><tbody>${versionRows}</tbody></table>
        </div>
        <div class="lab-panel">
          <h3>Changelog</h3>
          <table class="learn-table"><thead><tr><th>Date</th><th>Version</th><th>Status</th><th>What changed</th><th>Why</th></tr></thead><tbody>${changeRows}</tbody></table>
        </div>
      </div>
    `;
    const promote = document.getElementById("promote-btn");
    if (promote) promote.addEventListener("click", async () => {
      if (!shadow.candidate_version) return;
      const resp = await fetch("/api/learning/versions/" + shadow.candidate_version + "/promote", { method: "POST" });
      if (!resp.ok) {
        const err = await resp.json();
        alert(err.detail || "Promotion blocked");
      }
      await loadLearningLab();
    });
    body.querySelectorAll("[data-rollback]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await fetch("/api/learning/versions/" + btn.getAttribute("data-rollback") + "/rollback", { method: "POST" });
        await loadLearningLab();
      });
    });
  } else if (tab === "prompts") {
    const models = payload.models || {};
    const seats = models.seats || [];
    const opt = payload.prompt_optimization || {};
    const acc = (opt.accuracy && opt.accuracy.agents) || {};
    const seatRows = seats.map((s) => {
      const live = s.live_stats || {};
      const shadow = s.shadow_stats || {};
      return `<tr>
        <td>${s.seat}</td>
        <td>${s.live_model || ""}</td>
        <td>${s.shadow_model || "—"}</td>
        <td>${live.accuracy_pct || 0}% / ${live.schema_pass_rate || 0}% / ${live.avg_latency_ms || 0}ms / ${live.calls || 0}</td>
        <td>${s.shadow_model ? `${shadow.accuracy_pct || 0}% / ${shadow.schema_pass_rate || 0}% / ${shadow.avg_latency_ms || 0}ms / ${shadow.calls || 0}` : "—"}</td>
        <td>
          <input data-live-seat="${s.seat}" value="${s.live_model || "gpt-4o-mini"}" />
          <input data-shadow-seat="${s.seat}" value="${s.shadow_model || ""}" placeholder="shadow model" />
          <button type="button" class="action-btn" data-save-seat="${s.seat}">Save</button>
          <button type="button" class="action-btn sim-btn" data-promote-shadow="${s.seat}" ${s.shadow_model ? "" : "disabled"}>Switch live to shadow</button>
        </td>
      </tr>`;
    }).join("") || `<tr><td colspan="6">No seat models yet</td></tr>`;
    const candRows = (opt.candidates || []).map((c) => `
      <tr>
        <td>${c.candidate_id}</td><td>${c.seat}</td><td>${c.version}</td><td>${c.status}</td>
        <td>${c.live_accuracy_pct || 0}%</td><td>${c.accuracy_pct || 0}%</td>
        <td>${c.schema_pass_rate || 0}%</td><td>${c.calls || 0}</td>
        <td>${c.status === "shadow" ? `<button type="button" class="action-btn sim-btn" data-promote-cand="${c.candidate_id}">Promote (Eli only)</button>` : ""}</td>
      </tr>`).join("") || `<tr><td colspan="9">No shadow prompt candidates yet. Run optimizer to generate 2–3 versions of the weakest agent.</td></tr>`;
    const accRows = Object.keys(acc).map((seat) => `<tr><td>${seat}</td><td>${acc[seat].accuracy_pct}%</td><td>${acc[seat].calls}</td></tr>`).join("");
    body.innerHTML = `
      <p class="learn-note">Shadow prompts and shadow models never place trades. Promotion happens only when Eli clicks.</p>
      <div class="lab-stack">
        <div class="lab-panel">
          <h3>Per-seat models</h3>
          <p>Default LLM_MODEL: ${models.default_model || "gpt-4o-mini"} · live vs shadow accuracy % / schema pass / latency / calls</p>
          <table class="learn-table"><thead><tr><th>Seat</th><th>Live</th><th>Shadow</th><th>Live stats</th><th>Shadow stats</th><th>Controls</th></tr></thead><tbody>${seatRows}</tbody></table>
        </div>
        <div class="lab-panel">
          <h3>Weekly rolling accuracy</h3>
          <p>Weakest agent: <strong>${(opt.accuracy && opt.accuracy.weakest_agent) || "—"}</strong></p>
          <table class="learn-table"><thead><tr><th>Agent</th><th>Accuracy</th><th>Calls</th></tr></thead><tbody>${accRows || "<tr><td colspan='3'>No closed-trade samples yet</td></tr>"}</tbody></table>
          <button type="button" id="run-prompt-opt" class="action-btn sim-btn">Generate 2–3 shadow prompt candidates</button>
        </div>
        <div class="lab-panel">
          <h3>Live vs candidate prompts</h3>
          <table class="learn-table"><thead><tr><th>ID</th><th>Seat</th><th>Version</th><th>Status</th><th>Live acc</th><th>Cand acc</th><th>Schema</th><th>Calls</th><th></th></tr></thead><tbody>${candRows}</tbody></table>
        </div>
      </div>
    `;
    const runBtn = document.getElementById("run-prompt-opt");
    if (runBtn) runBtn.addEventListener("click", async () => {
      await fetch("/api/learning/prompt-optimization/run", { method: "POST" });
      await loadLearningLab();
    });
    body.querySelectorAll("[data-save-seat]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const seat = btn.getAttribute("data-save-seat");
        const live = body.querySelector(`[data-live-seat="${seat}"]`);
        const shadow = body.querySelector(`[data-shadow-seat="${seat}"]`);
        await fetch("/api/learning/models/" + seat, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ live_model: live && live.value, shadow_model: shadow && shadow.value }),
        });
        await loadLearningLab();
      });
    });
    body.querySelectorAll("[data-promote-shadow]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await fetch("/api/learning/models/" + btn.getAttribute("data-promote-shadow") + "/promote-shadow", { method: "POST" });
        await loadLearningLab();
      });
    });
    body.querySelectorAll("[data-promote-cand]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await fetch("/api/learning/prompt-optimization/" + btn.getAttribute("data-promote-cand") + "/promote", { method: "POST" });
        await loadLearningLab();
      });
    });
  } else if (tab === "reflections") {
    const shortRows = (payload.reflections_short_term || []).map((r) =>
      `<tr><td>${r.timestamp || ""}</td><td>${r.agent}</td><td>${r.trade_id}</td><td>${r.was_correct ? "yes" : "no"}</td><td>${r.note || ""}</td></tr>`
    ).join("") || `<tr><td colspan="5">No quick reflections yet</td></tr>`;
    const deep = payload.latest_deep || {};
    const midRows = (payload.reflections_mid_term || []).map((r) =>
      `<tr><td>${r.as_of_date || ""}</td><td>${r.summary || ""}</td></tr>`
    ).join("") || `<tr><td colspan="2">No EOD deep reflections yet</td></tr>`;
    body.innerHTML = `
      <div class="lab-stack">
        <div class="lab-panel">
          <h3>Quick reflections · short-term memory</h3>
          <table class="learn-table"><thead><tr><th>When</th><th>Agent</th><th>Trade</th><th>Correct?</th><th>Note</th></tr></thead><tbody>${shortRows}</tbody></table>
        </div>
        <div class="lab-panel">
          <h3>Deep reflection · mid-term memory</h3>
          <p>${deep.summary || "Elijah has not run an end-of-day review yet."}</p>
          <button type="button" id="run-deep-reflection" class="action-btn sim-btn">Run EOD deep reflection</button>
          <table class="learn-table"><thead><tr><th>Date</th><th>Summary</th></tr></thead><tbody>${midRows}</tbody></table>
        </div>
      </div>
    `;
    const deepBtn = document.getElementById("run-deep-reflection");
    if (deepBtn) deepBtn.addEventListener("click", async () => {
      await fetch("/api/learning/reflections/deep", { method: "POST" });
      await loadLearningLab();
    });
  } else {
    const g = payload.guardrails || {};
    const limits = g.hard_limits || {};
    const drift = g.drift || {};
    body.innerHTML = `
      <div class="guardrail-grid">
        <div class="lab-panel">
          <p><span class="lock-badge">HARD-LOCKED</span></p>
          <p>Max risk/trade ${limits.max_risk_per_trade_pct || 1}%</p>
          <p>Max daily loss ${limits.max_daily_loss_pct || 3}%</p>
          <p>Kill switch owner-controlled</p>
        </div>
        <div class="lab-panel">
          <p>Minimum sample rule: ${g.min_sample_size || 50} trades</p>
          <p>Status: ${(payload.summary && payload.summary.journal_trade_count) || 0} / 50</p>
        </div>
        <div class="lab-panel">
          <p>Live-vs-Paper Drift Monitor: <strong>${drift.status || "OK"}</strong></p>
          <p>${drift.reason || "OK"}</p>
          ${drift.drift_paused ? `<button type="button" id="lab-resume" class="action-btn">Resume trading</button>` : ""}
        </div>
      </div>
    `;
    const resume = document.getElementById("lab-resume");
    if (resume) resume.addEventListener("click", async () => {
      await fetch("/api/learning/drift/resume", { method: "POST" });
      await loadLearningLab();
    });
  }
}

async function loadLearningLab() {
  const resp = await fetch("/api/learning/lab", { cache: "no-store" });
  learningLabState.payload = await resp.json();
  renderLearningTab();
}

function openLearningLab() {
  const lab = document.getElementById("learning-lab");
  if (!lab) return;
  lab.hidden = false;
  loadLearningLab().catch((e) => console.error(e));
}

function closeLearningLab() {
  const lab = document.getElementById("learning-lab");
  if (lab) lab.hidden = true;
}

document.querySelectorAll(".learning-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".learning-tab").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    learningLabState.tab = btn.getAttribute("data-tab");
    renderLearningTab();
  });
});

const openLabBtn = document.getElementById("open-learning-lab");
if (openLabBtn) openLabBtn.addEventListener("click", openLearningLab);
const closeLabBtn = document.getElementById("learning-lab-close");
if (closeLabBtn) closeLabBtn.addEventListener("click", closeLearningLab);
const resumeBtn = document.getElementById("drift-resume-btn");
if (resumeBtn) resumeBtn.addEventListener("click", async () => {
  await fetch("/api/learning/drift/resume", { method: "POST" });
  const banner = document.getElementById("drift-banner");
  if (banner) banner.hidden = true;
});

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
