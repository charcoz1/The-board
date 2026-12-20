/* Autonomous 4-Agent Trading Desk — Real-Time City HQ UI */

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
};

window.deskState = state;

function fmtMoney(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "$0.00";
  return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtSigned(v, prefix = "", suffix = "") {
  const n = Number(v || 0);
  const sign = n >= 0 ? "+" : "-";
  return sign + prefix + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + suffix;
}

function updateClock() {
  const now = new Date();
  const hh = String(now.getUTCHours()).padStart(2, "0");
  const mm = String(now.getUTCMinutes()).padStart(2, "0");
  const ss = String(now.getUTCSeconds()).padStart(2, "0");
  document.getElementById("hdr-clock").textContent = hh + ":" + mm + ":" + ss;
}
setInterval(updateClock, 1000);
updateClock();

/* === RENDERERS === */
function renderHeader() {
  const badge = document.getElementById("mode-badge");
  badge.textContent = state.mode || "DEMO";
  badge.className = "pill " + (state.mode === "PAPER" ? "pill-paper" : "pill-demo");

  const killBtn = document.getElementById("kill-switch-btn");
  killBtn.textContent = state.kill_switch ? "KILL SWITCH: ON" : "KILL SWITCH: OFF";
  killBtn.classList.toggle("active", Boolean(state.kill_switch));
  killBtn.setAttribute("aria-pressed", state.kill_switch ? "true" : "false");

  const acct = state.account;
  if (!acct) return;

  document.getElementById("hdr-equity").textContent = fmtMoney(acct.equity);
  const pnlEl = document.getElementById("hdr-pnl");
  pnlEl.textContent = fmtSigned(acct.day_pnl, "$") + " (" + fmtSigned(acct.day_pnl_pct, "", "%") + ")";
  pnlEl.className = "t-value mono " + (acct.day_pnl >= 0 ? "pos" : "neg");

  const winRate = Number(state.stats?.win_rate_pct || 0).toFixed(1) + "%";
  document.getElementById("hdr-winrate").textContent = winRate;
  document.getElementById("kpi-winrate").textContent = winRate;
  document.getElementById("kpi-rr").textContent = Number(state.stats?.avg_rr || 0).toFixed(2);
  document.getElementById("kpi-pnl").textContent = fmtSigned(acct.day_pnl, "$");
  document.getElementById("kpi-pnl").className = "mono " + (acct.day_pnl >= 0 ? "accent-emerald" : "accent-coral");
  document.getElementById("kpi-scanned").textContent = String(state.stats?.total_scanned || 0);
  document.getElementById("kpi-blocks").textContent = String(state.stats?.guardrail_blocks || 0);

  document.getElementById("hdr-risk").textContent = Number(acct.daily_risk_used_pct || 0).toFixed(2) + "% / 3.0%";
  document.getElementById("hdr-positions").textContent = (acct.open_positions?.length || 0) + " / 5";
  document.getElementById("hdr-market").textContent = acct.market_session || (acct.market_open ? "OPEN" : "CLOSED");
  renderEarnings();
  renderCalibration();
  renderLearning();
}

function announce(message) {
  const live = document.getElementById("city-live-status");
  if (live && message) live.textContent = message;
}

function renderLearning() {
  const learn = state.learning_summary || {};
  const regimeEl = document.getElementById("learn-regime");
  if (!regimeEl) return;
  const thresholds = learn.adaptive_thresholds || {};
  regimeEl.textContent = learn.market_regime || "QUIET";
  document.getElementById("learn-score").textContent = String(learn.adaptation_score || 0);
  document.getElementById("learn-count").textContent = String(learn.total_lessons || 0);
  document.getElementById("learn-thresholds").textContent =
    "Skeptic " + (thresholds.min_skeptic_confidence || 65) + "% · RVOL " +
    Number(thresholds.min_relative_volume || 2.5).toFixed(2) + "x · R:R " +
    Number(thresholds.min_risk_reward || 1.6).toFixed(2);
  document.getElementById("learn-edge").textContent =
    "Win " + Number(learn.rolling_win_rate_pct || 0).toFixed(1) + "% · PF " +
    Number(learn.profit_factor || 0).toFixed(2) + " · " + (learn.closed_trades || 0) + " closed";
  const tickers = learn.top_tickers || [];
  document.getElementById("learn-tickers").textContent = tickers.length
    ? tickers.map((t) => t.symbol + " " + t.wins + "W/" + t.losses + "L").join(" · ")
    : "No ticker track record yet";
  const list = document.getElementById("learn-lessons");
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
  if (typeof window.cityOnLearning === "function") window.cityOnLearning(learn);
}

function renderEarnings() {
  const earn = state.earnings || {};
  const acct = state.account || {};
  const total = Number(earn.total_pnl != null ? earn.total_pnl : (acct.equity || 100000) - 100000);
  const totalPct = Number(earn.total_pnl_pct != null ? earn.total_pnl_pct : 0);
  const day = Number(earn.day_pnl != null ? earn.day_pnl : acct.day_pnl || 0);
  const dayPct = Number(earn.day_pnl_pct != null ? earn.day_pnl_pct : acct.day_pnl_pct || 0);
  const winRate = Number(earn.win_rate_pct != null ? earn.win_rate_pct : state.stats?.win_rate_pct || 0);
  const executed = Number(earn.executed_trades != null ? earn.executed_trades : state.stats?.executed_count || 0);
  const equity = Number(earn.current_equity != null ? earn.current_equity : acct.equity || 0);

  const totalEl = document.getElementById("earn-total");
  if (!totalEl) return;
  totalEl.textContent = fmtSigned(total, "$");
  totalEl.className = "earn-value mono " + (total >= 0 ? "pos" : "neg");
  const totalPctEl = document.getElementById("earn-total-pct");
  totalPctEl.textContent = fmtSigned(totalPct, "", "%");
  totalPctEl.className = "earn-sub mono " + (totalPct >= 0 ? "pos" : "neg");

  const dayEl = document.getElementById("earn-day");
  dayEl.textContent = fmtSigned(day, "$");
  dayEl.className = "earn-value mono " + (day >= 0 ? "pos" : "neg");
  const dayPctEl = document.getElementById("earn-day-pct");
  dayPctEl.textContent = fmtSigned(dayPct, "", "%");
  dayPctEl.className = "earn-sub mono " + (dayPct >= 0 ? "pos" : "neg");

  const learn = state.learning_summary || {};
  const wins = Number(learn.closed_trades ? learn.wins : (earn.wins || state.stats?.wins || 0));
  const losses = Number(learn.closed_trades ? learn.losses : (earn.losses || state.stats?.losses || 0));
  document.getElementById("earn-winrate").textContent = winRate.toFixed(1) + "%";
  document.getElementById("earn-wl").textContent = wins + "W / " + losses + "L";
  document.getElementById("earn-executed").textContent = String(executed);
  document.getElementById("earn-equity").textContent = fmtMoney(equity);
  document.getElementById("earn-session").textContent = acct.market_session || (acct.market_open ? "OPEN" : "CLOSED");
}

function renderCalibration() {
  const health = state.department_health || {};
  const overall = health.overall_health_pct;
  const update = health.overall_update_needed_pct;
  const overallEl = document.getElementById("cal-overall");
  if (!overallEl) return;
  const overallPct = overall == null ? 100 : overall;
  const updatePct = update == null ? 0 : update;
  overallEl.textContent = overallPct + "%";
  document.getElementById("cal-update").textContent = updatePct + "%";
  const cityHealth = document.getElementById("city-health");
  if (cityHealth) cityHealth.textContent = overallPct + "%";

  const depts = health.departments || {};
  for (const [id, dept] of Object.entries(depts)) {
    const card = document.querySelector('.cal-card[data-dept="' + id + '"]');
    if (!card || !dept) continue;
    const healthPct = dept.health_pct == null ? 100 : dept.health_pct;
    const neededPct = dept.update_needed_pct == null ? 0 : dept.update_needed_pct;
    card.querySelector('[data-role="status"]').textContent = dept.status_label || "100% Optimal";
    card.querySelector('[data-role="health"]').textContent = healthPct + "%";
    card.querySelector('[data-role="update"]').textContent = neededPct + "%";
    card.querySelector('[data-role="health-bar"]').style.width = healthPct + "%";
    card.querySelector('[data-role="update-bar"]').style.width = neededPct + "%";
    card.querySelector('[data-role="note"]').textContent = dept.note || "";
  }
}

function renderAgents() {
  for (const [name, ag] of Object.entries(state.agents || {})) {
    const card = document.getElementById("card-" + name);
    if (!card) continue;
    card.querySelector('[data-role="state"]').textContent = ag.state;
    card.querySelector('[data-role="summary"]').textContent = ag.last_summary;
    card.querySelector('[data-role="sym"]').textContent = ag.active_symbol || "---";
    card.querySelector('[data-role="count"]').textContent = ag.processed_count + " runs";
  }
}

function renderVolumeFeed() {
  const wrap = document.getElementById("volume-feed");
  wrap.innerHTML = "";
  const items = (state.volume_feed || []).slice(0, 12);
  for (const item of items) {
    const row = document.createElement("div");
    row.className = "vol-row mono" + (item.relative_volume >= 3.0 ? " hot" : "");
    const chgCls = item.change_pct >= 0 ? "pos" : "neg";
    row.innerHTML =
      '<strong>' + item.symbol + '</strong>' +
      '<span class="accent-cyan">' + Number(item.relative_volume).toFixed(1) + 'x</span>' +
      '<span class="' + chgCls + '">' + fmtSigned(item.change_pct, "", "%") + '</span>' +
      '<span class="flow-pill flow-' + item.order_flow_bias + '">' + item.order_flow_bias + '</span>';
    wrap.appendChild(row);
  }
}

function renderPipeline() {
  const p = state.active_pipeline || {};
  const citySym = document.getElementById("city-active-sym");
  const cityStage = document.getElementById("city-stage");
  if (citySym) citySym.textContent = p.symbol || "---";
  if (cityStage) cityStage.textContent = p.stage || "IDLE";
}

function renderAuditLog() {
  const wrap = document.getElementById("audit-log");
  wrap.innerHTML = "";
  const items = (state.decisions || []).slice(0, 20);
  if (!items.length) {
    wrap.innerHTML = '<div style="color:#7f92b8;padding:12px;">Awaiting first Skeptic deliberation...</div>';
    return;
  }
  for (const d of items) {
    const v = d.verdict;
    const pl = d.plan;
    const a = d.anomaly;
    const row = document.createElement("div");
    row.className = "audit-row cmd-" + v.command;
    const ts = new Date(d.timestamp).toISOString().slice(11, 19) + " UTC";
    const guardHtml = v.guardrail_override ? '<span class="guard-badge">GUARDRAIL OVERRIDE</span>' : "";
    const execTag = d.execution && d.execution.executed
      ? '<span class="accent-emerald mono">FILLED ' + d.execution.order_id + '</span>'
      : '<span style="color:#7f92b8" class="mono">NO ORDER</span>';
    const flawsHtml = (v.flaws_identified && v.flaws_identified.length)
      ? '<div class="audit-flaws">Flaws: ' + v.flaws_identified.slice(0, 3).join(" • ") + '</div>'
      : "";

    row.innerHTML =
      '<div class="audit-top">' +
        '<div class="audit-left">' +
          '<span class="cmd-badge cmd-badge-' + v.command + '">' + v.command + '</span>' +
          '<span class="audit-sym mono">' + d.symbol + '</span>' +
          '<span class="audit-meta mono">' + v.confidence + '% conf | RVOL ' + Number(a.relative_volume).toFixed(1) + 'x | R:R ' + Number(pl.risk_reward_ratio).toFixed(2) + ' | ' + pl.position_size + ' sh (' + Number(pl.risk_pct_of_equity).toFixed(2) + '% risk)</span>' +
          guardHtml +
        '</div>' +
        '<div class="audit-left">' + execTag + '<span class="mono" style="color:#64748b;font-size:10px">' + ts + '</span></div>' +
      '</div>' +
      '<div class="audit-reason">' + v.reasoning + '</div>' +
      flawsHtml;
    wrap.appendChild(row);
  }
}

/* === CANVAS 1: BALANCE HISTORY === */
function drawEquityChart() {
  const canvas = document.getElementById("equity-canvas");
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 10 || rect.height < 10) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);

  const W = rect.width, H = rect.height;
  ctx.clearRect(0, 0, W, H);

  const pts = state.equity_history || [];
  if (pts.length < 2) return;

  const vals = pts.map((p) => Number(p.equity));
  let minV = Math.min(...vals), maxV = Math.max(...vals);
  if (maxV - minV < 50) { minV -= 50; maxV += 50; }
  const padL = 56, padR = 12, padT = 10, padB = 18;
  const cW = W - padL - padR, cH = H - padT - padB;

  // Gridlines
  ctx.strokeStyle = "rgba(110, 150, 255, 0.1)";
  ctx.lineWidth = 1;
  ctx.font = "10px JetBrains Mono, monospace";
  ctx.fillStyle = "#6e82ab";
  for (let i = 0; i <= 3; i++) {
    const y = padT + (cH * i) / 3;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();
    const labelVal = maxV - ((maxV - minV) * i) / 3;
    ctx.fillText("$" + Math.round(labelVal).toLocaleString(), 4, y + 3);
  }

  const coords = pts.map((p, idx) => ({
    x: padL + (idx / (pts.length - 1)) * cW,
    y: padT + (1 - (p.equity - minV) / (maxV - minV)) * cH,
  }));

  // Gradient area fill
  const grad = ctx.createLinearGradient(0, padT, 0, H - padB);
  grad.addColorStop(0, "rgba(0, 245, 155, 0.32)");
  grad.addColorStop(1, "rgba(0, 245, 155, 0.0)");

  ctx.beginPath();
  ctx.moveTo(coords[0].x, H - padB);
  for (const c of coords) ctx.lineTo(c.x, c.y);
  ctx.lineTo(coords[coords.length - 1].x, H - padB);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // Neon emerald line
  ctx.beginPath();
  coords.forEach((c, idx) => (idx === 0 ? ctx.moveTo(c.x, c.y) : ctx.lineTo(c.x, c.y)));
  ctx.strokeStyle = "#00f59b";
  ctx.lineWidth = 2;
  ctx.shadowColor = "rgba(0, 245, 155, 0.7)";
  ctx.shadowBlur = 8;
  ctx.stroke();
  ctx.shadowBlur = 0;

  // Live tip dot
  const last = coords[coords.length - 1];
  ctx.beginPath();
  ctx.arc(last.x, last.y, 4, 0, Math.PI * 2);
  ctx.fillStyle = "#ffffff";
  ctx.fill();
  ctx.strokeStyle = "#00f59b";
  ctx.lineWidth = 2;
  ctx.stroke();
}

/* === CANVAS 2: CANDLESTICK & VOLUME TAPE === */
function drawTapeChart() {
  const canvas = document.getElementById("tape-canvas");
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 10 || rect.height < 10) return;
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);

  const W = rect.width, H = rect.height;
  ctx.clearRect(0, 0, W, H);

  const bars = state.candles || [];
  document.getElementById("tape-symbol").textContent = state.tape_symbol || "NVDA";
  if (!bars.length) return;

  const lastBar = bars[bars.length - 1];
  const firstBar = bars[0];
  const chg = firstBar.open ? ((lastBar.close - firstBar.open) / firstBar.open) * 100 : 0;
  document.getElementById("tape-price").textContent = "$" + Number(lastBar.close).toFixed(2);
  const chgEl = document.getElementById("tape-change");
  chgEl.textContent = fmtSigned(chg, "", "%");
  chgEl.className = "tape-change mono " + (chg >= 0 ? "pos" : "neg");

  const highs = bars.map((b) => b.high);
  const lows = bars.map((b) => b.low);
  const vols = bars.map((b) => b.volume);
  const minP = Math.min(...lows) * 0.998;
  const maxP = Math.max(...highs) * 1.002;
  const maxV = Math.max(...vols, 1);

  const padL = 8, padR = 46, padT = 8, padB = 10;
  const priceH = (H - padT - padB) * 0.74;
  const volTop = padT + priceH + 6;
  const volH = H - padB - volTop;
  const cW = W - padL - padR;
  const step = cW / bars.length;

  // Grid & price labels
  ctx.strokeStyle = "rgba(110, 150, 255, 0.09)";
  ctx.font = "9px JetBrains Mono, monospace";
  ctx.fillStyle = "#6e82ab";
  for (let i = 0; i <= 3; i++) {
    const y = padT + (priceH * i) / 3;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();
    const px = maxP - ((maxP - minP) * i) / 3;
    ctx.fillText(px.toFixed(2), W - padR + 4, y + 3);
  }

  // Draw candles + volume bars
  bars.forEach((b, i) => {
    const x = padL + i * step + step * 0.5;
    const isUp = b.close >= b.open;
    const color = isUp ? "#00f59b" : "#ff4d6d";
    const yH = padT + (1 - (b.high - minP) / (maxP - minP)) * priceH;
    const yL = padT + (1 - (b.low - minP) / (maxP - minP)) * priceH;
    const yO = padT + (1 - (b.open - minP) / (maxP - minP)) * priceH;
    const yC = padT + (1 - (b.close - minP) / (maxP - minP)) * priceH;

    // Wick
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, yH);
    ctx.lineTo(x, yL);
    ctx.stroke();

    // Body
    const bw = Math.max(2, step * 0.58);
    ctx.fillStyle = color;
    ctx.fillRect(x - bw / 2, Math.min(yO, yC), bw, Math.max(1.5, Math.abs(yC - yO)));

    // Volume bar
    const vh = (b.volume / maxV) * volH;
    ctx.fillStyle = isUp ? "rgba(0, 245, 155, 0.35)" : "rgba(255, 77, 109, 0.35)";
    ctx.fillRect(x - bw / 2, H - padB - vh, bw, vh);
  });
}

/* === DATA SYNC & WEBSOCKET === */
function applySnapshot(snap) {
  Object.assign(state, snap);
  renderHeader();
  renderAgents();
  renderVolumeFeed();
  renderPipeline();
  renderAuditLog();
  renderLearning();
  drawEquityChart();
  drawTapeChart();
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
    renderHeader();
    drawEquityChart();
  } else if (type === "agent_status") {
    state.agents[data.name] = data;
    renderAgents();
  } else if (type === "volume_anomaly") {
    state.volume_feed.unshift(data);
    if (state.volume_feed.length > 25) state.volume_feed.pop();
    renderVolumeFeed();
  } else if (type === "tape_candles") {
    state.tape_symbol = data.symbol;
    state.candles = data.candles || [];
    drawTapeChart();
  } else if (type === "pipeline_stage") {
    if (data.department_health) state.department_health = data.department_health;
    if (data.earnings) state.earnings = data.earnings;
    if (data.learning_summary) state.learning_summary = data.learning_summary;
    const pipeline = Object.assign({}, data);
    delete pipeline.department_health;
    delete pipeline.earnings;
    delete pipeline.learning_summary;
    state.active_pipeline = pipeline;
    if (typeof window.cityOnPipeline === "function") window.cityOnPipeline(pipeline);
    renderPipeline();
    renderCalibration();
    renderLearning();
    announce("Pipeline " + (pipeline.stage || "IDLE") + (pipeline.symbol ? " on " + pipeline.symbol : ""));
  } else if (type === "decision") {
    state.decisions.unshift(data.record);
    if (state.decisions.length > 40) state.decisions.pop();
    if (data.stats) state.stats = data.stats;
    if (data.earnings) state.earnings = data.earnings;
    if (data.department_health) state.department_health = data.department_health;
    if (data.learning_summary) state.learning_summary = data.learning_summary;
    renderHeader();
    renderAuditLog();
    const verdict = data.record && data.record.verdict;
    if (verdict) {
      announce(
        "Skeptic " + verdict.command + " " + data.record.symbol + " at " + verdict.confidence + "% confidence"
      );
    }
  } else if (type === "kill_switch") {
    state.kill_switch = Boolean(data.active);
    renderHeader();
    announce(state.kill_switch ? "Kill switch activated" : "Kill switch cleared");
  } else if (type === "learning_update") {
    state.learning_summary = data || {};
    renderLearning();
    announce("Market memory updated: " + ((data && data.market_regime) || "QUIET") + " regime");
  }
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(proto + "//" + location.host + "/ws");
  const dot = document.getElementById("ws-status");

  ws.onopen = () => dot.classList.remove("offline");
  ws.onmessage = (ev) => {
    try {
      handleEvent(JSON.parse(ev.data));
    } catch (e) {
      console.error("WS parse error", e);
    }
  };
  ws.onclose = () => {
    dot.classList.add("offline");
    setTimeout(connectWS, 2000);
  };
}

document.getElementById("kill-switch-btn").addEventListener("click", async () => {
  const resp = await fetch("/api/kill-switch", { method: "POST" });
  const data = await resp.json();
  state.kill_switch = Boolean(data.kill_switch);
  renderHeader();
});

window.addEventListener("resize", () => {
  drawEquityChart();
  drawTapeChart();
});

// Boot: load REST state immediately, then connect WebSocket
fetch("/api/state", { cache: "no-store" })
  .then((r) => r.json())
  .then((snap) => applySnapshot(snap))
  .catch(() => {});

connectWS();
