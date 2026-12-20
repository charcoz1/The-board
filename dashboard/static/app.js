/* Autonomous 4-Agent Trading Desk — Real-Time Orbital UI */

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
};

window.deskState = state;
window.deskView = "city";

// Orbital animation state
const orbital = {
  t: 0,
  beams: [],
  nodes: [
    { id: "volume_scanner", label: "SCANNER", color: "#22d3ee", orbit: 0, phase: 0.2, speed: 0.55 },
    { id: "news_catalyst", label: "CATALYST", color: "#a855f7", orbit: 1, phase: 2.3, speed: 0.48 },
    { id: "tactician", label: "TACTICIAN", color: "#fbbf24", orbit: 2, phase: 4.1, speed: 0.52 },
    { id: "risk_guard", label: "RISK GUARD", color: "#00f59b", orbit: 0, phase: 3.35, speed: 0.55 },
    { id: "alpaca_exec", label: "ALPACA EXEC", color: "#3b82f6", orbit: 1, phase: 5.45, speed: 0.48 },
  ],
};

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

  document.getElementById("earn-winrate").textContent = winRate.toFixed(1) + "%";
  document.getElementById("earn-wl").textContent = (earn.wins || state.stats?.wins || 0) + "W / " + (earn.losses || state.stats?.losses || 0) + "L";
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
  document.getElementById("core-active-sym").textContent = p.symbol || "---";
  document.getElementById("core-stage").textContent = p.stage || "IDLE";
  const citySym = document.getElementById("city-active-sym");
  const cityStage = document.getElementById("city-stage");
  if (citySym) citySym.textContent = p.symbol || "---";
  if (cityStage) cityStage.textContent = p.stage || "IDLE";
  document.getElementById("core-counts").textContent =
    (state.stats?.buy_count || 0) + " / " + (state.stats?.sell_count || 0) + " / " + (state.stats?.skip_count || 0);

  // Highlight active stage card
  const stageMap = {
    VOLUME_SCANNER: "stage-scanner",
    NEWS_CATALYST: "stage-catalyst",
    TACTICIAN: "stage-tactician",
    SKEPTIC_VERDICT: "stage-risk",
  };
  for (const id of Object.values(stageMap)) {
    document.getElementById(id)?.classList.remove("active-glow");
  }
  if (stageMap[p.stage]) {
    document.getElementById(stageMap[p.stage])?.classList.add("active-glow");
  }

  if (p.anomaly) {
    const a = p.anomaly;
    document.getElementById("sc-score").textContent = a.anomaly_score + "/100";
    document.getElementById("sc-metrics").textContent =
      "RVOL " + Number(a.relative_volume).toFixed(1) + "x | VWAP " + fmtSigned(a.vwap_deviation_pct, "", "%") + " | Sprd " + Number(a.bid_ask_spread_pct).toFixed(2) + "%";
    document.getElementById("sc-summary").textContent = a.scanner_summary;
  }

  if (p.catalyst) {
    const c = p.catalyst;
    document.getElementById("cat-sent").textContent = "SENT " + fmtSigned(c.sentiment_score);
    document.getElementById("cat-metrics").textContent =
      "Cat: " + c.catalyst_category + " | Verified: " + (c.is_verified_catalyst ? "YES" : "NO") + (c.dilution_or_offering_risk ? " | DILUTION!" : "");
    document.getElementById("cat-summary").textContent = c.catalyst_summary;
  }

  if (p.plan) {
    const pl = p.plan;
    document.getElementById("tac-rr").textContent = "R:R " + Number(pl.risk_reward_ratio).toFixed(2);
    document.getElementById("tac-metrics").textContent =
      pl.direction + " " + pl.position_size + "sh @ $" + pl.entry_price + " | SL $" + pl.stop_loss + " | TP $" + pl.take_profit;
    document.getElementById("tac-summary").textContent =
      "Risk $" + Number(pl.dollar_risk).toFixed(2) + " (" + Number(pl.risk_pct_of_equity).toFixed(2) + "% eq) — " + pl.tactician_notes;
  }

  if (p.risk_check) {
    const rk = p.risk_check;
    const ex = p.execution;
    document.getElementById("rk-status").textContent = ex && ex.executed ? "EXECUTED" : rk.approved ? "GATE PASS" : "GATE BLOCK";
    document.getElementById("rk-metrics").textContent =
      "Open " + rk.open_positions_count + "/5 | Loss " + Number(rk.daily_loss_pct).toFixed(2) + "% | " + (ex ? ex.status : "waiting");
    document.getElementById("rk-summary").textContent =
      rk.reasons && rk.reasons.length ? rk.reasons.join("; ") : (ex && ex.order_id ? "Alpaca Bracket Order ID: " + ex.order_id : "All deterministic risk rules satisfied.");
  }

  // Update central Skeptic Nucleus overlay
  const nucSym = document.getElementById("nuc-symbol");
  const nucCmd = document.getElementById("nuc-cmd");
  const nucConf = document.getElementById("nuc-conf");
  nucSym.textContent = p.symbol || "---";
  if (p.verdict) {
    const cmd = p.verdict.command;
    nucCmd.textContent = cmd;
    nucCmd.className = "nuc-cmd " + (cmd === "BUY" ? "pill-buy" : cmd === "SELL" ? "pill-sell" : "pill-skip");
    nucConf.textContent = p.verdict.confidence + "% CONF";
  } else {
    nucCmd.textContent = p.stage === "IDLE" ? "IDLE" : "AUDIT";
    nucCmd.className = "nuc-cmd pill-skip";
    nucConf.textContent = "SKEPTIC";
  }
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

/* === CANVAS 3: ORBITAL AGENT CORE (INSPIRED BY SCREENSHOT) === */
function triggerBeam(fromId) {
  const node = orbital.nodes.find((n) => n.id === fromId);
  if (!node) return;
  orbital.beams.push({ nodeId: fromId, color: node.color, progress: 0 });
}

function drawOrbitalCore() {
  const canvas = document.getElementById("orbital-canvas");
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  if (rect.width < 20 || rect.height < 20) return;
  const dpr = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(rect.width * dpr) || canvas.height !== Math.round(rect.height * dpr)) {
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.save();
  ctx.scale(dpr, dpr);

  const W = rect.width, H = rect.height;
  const cx = W / 2, cy = H / 2;
  ctx.clearRect(0, 0, W, H);

  orbital.t += 0.016;

  // Emerald (top) & Coral (bottom) plasma lobes like the reference screenshot
  const lobeDist = Math.min(W, H) * 0.21;
  const topGrad = ctx.createRadialGradient(cx, cy - lobeDist, 4, cx, cy - lobeDist, lobeDist * 1.15);
  topGrad.addColorStop(0, "rgba(0, 245, 155, 0.42)");
  topGrad.addColorStop(0.55, "rgba(0, 245, 155, 0.14)");
  topGrad.addColorStop(1, "rgba(0, 245, 155, 0)");
  ctx.fillStyle = topGrad;
  ctx.beginPath();
  ctx.arc(cx, cy - lobeDist, lobeDist * 1.15, 0, Math.PI * 2);
  ctx.fill();

  const botGrad = ctx.createRadialGradient(cx, cy + lobeDist, 4, cx, cy + lobeDist, lobeDist * 1.15);
  botGrad.addColorStop(0, "rgba(255, 77, 109, 0.40)");
  botGrad.addColorStop(0.55, "rgba(168, 85, 247, 0.14)");
  botGrad.addColorStop(1, "rgba(255, 77, 109, 0)");
  ctx.fillStyle = botGrad;
  ctx.beginPath();
  ctx.arc(cx, cy + lobeDist, lobeDist * 1.15, 0, Math.PI * 2);
  ctx.fill();

  // 3 Intersecting glowing elliptical orbital rings (bounded cleanly inside canvas)
  const rx = Math.min(W * 0.37, 200);
  const ry = Math.min(H * 0.24, 68);
  const rxVert = Math.min(H * 0.36, 96);
  const ryVert = Math.min(W * 0.14, 68);
  const orbits = [
    { rot: -0.42, rx, ry, color: "rgba(34, 211, 238, 0.44)" },
    { rot: 0.42, rx, ry, color: "rgba(168, 85, 247, 0.44)" },
    { rot: 1.50, rx: rxVert, ry: ryVert, color: "rgba(0, 245, 155, 0.36)" },
  ];

  orbits.forEach((o) => {
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(o.rot);
    ctx.beginPath();
    ctx.ellipse(0, 0, o.rx, o.ry, 0, 0, Math.PI * 2);
    ctx.strokeStyle = o.color;
    ctx.lineWidth = 1.6;
    ctx.shadowColor = o.color;
    ctx.shadowBlur = 10;
    ctx.stroke();
    ctx.restore();
  });

  // Compute orbiting node positions
  const nodePos = {};
  orbital.nodes.forEach((n) => {
    const o = orbits[n.orbit];
    const angle = n.phase + orbital.t * n.speed;
    const lx = Math.cos(angle) * o.rx;
    const ly = Math.sin(angle) * o.ry;
    const cosR = Math.cos(o.rot), sinR = Math.sin(o.rot);
    const x = cx + lx * cosR - ly * sinR;
    const y = cy + lx * sinR + ly * cosR;
    nodePos[n.id] = { x, y };

    // Faint tether to nucleus
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(cx, cy);
    ctx.strokeStyle = "rgba(180, 210, 255, 0.08)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // Glowing node orb
    ctx.beginPath();
    ctx.arc(x, y, 13, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(8, 14, 32, 0.92)";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = n.color;
    ctx.shadowColor = n.color;
    ctx.shadowBlur = 14;
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Inner bright core dot
    ctx.beginPath();
    ctx.arc(x, y, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = n.color;
    ctx.fill();

    // Label pill
    ctx.font = "700 9px JetBrains Mono, monospace";
    ctx.fillStyle = "#e6eefc";
    ctx.textAlign = "center";
    ctx.fillText(n.label, x, y + 24);
  });

  // Active energy beams firing into Skeptic nucleus
  for (let i = orbital.beams.length - 1; i >= 0; i--) {
    const b = orbital.beams[i];
    b.progress += 0.035;
    if (b.progress >= 1) {
      orbital.beams.splice(i, 1);
      continue;
    }
    const pos = nodePos[b.nodeId];
    if (!pos) continue;
    const px = pos.x + (cx - pos.x) * b.progress;
    const py = pos.y + (cy - pos.y) * b.progress;

    ctx.beginPath();
    ctx.moveTo(pos.x, pos.y);
    ctx.lineTo(px, py);
    ctx.strokeStyle = b.color;
    ctx.lineWidth = 2.6;
    ctx.shadowColor = b.color;
    ctx.shadowBlur = 14;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(px, py, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = "#ffffff";
    ctx.fill();
    ctx.shadowBlur = 0;
  }

  // Central Skeptic Nucleus
  const verdict = state.active_pipeline?.verdict?.command;
  const nucGlow =
    verdict === "BUY" ? "rgba(0, 245, 155, 0.85)"
    : verdict === "SELL" ? "rgba(255, 77, 109, 0.85)"
    : "rgba(34, 211, 238, 0.80)";

  const pulseR = 44 + Math.sin(orbital.t * 3.2) * 2.5;
  const halo = ctx.createRadialGradient(cx, cy, 24, cx, cy, pulseR + 28);
  halo.addColorStop(0, "rgba(255, 255, 255, 0.95)");
  halo.addColorStop(0.55, nucGlow);
  halo.addColorStop(1, "rgba(5, 8, 20, 0)");
  ctx.fillStyle = halo;
  ctx.beginPath();
  ctx.arc(cx, cy, pulseR + 28, 0, Math.PI * 2);
  ctx.fill();

  ctx.beginPath();
  ctx.arc(cx, cy, pulseR, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(240, 248, 255, 0.95)";
  ctx.shadowColor = nucGlow;
  ctx.shadowBlur = 24;
  ctx.fill();
  ctx.shadowBlur = 0;

  ctx.restore();
  requestAnimationFrame(drawOrbitalCore);
}

/* === DATA SYNC & WEBSOCKET === */
function applySnapshot(snap) {
  Object.assign(state, snap);
  renderHeader();
  renderAgents();
  renderVolumeFeed();
  renderPipeline();
  renderAuditLog();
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
    const pipeline = Object.assign({}, data);
    delete pipeline.department_health;
    delete pipeline.earnings;
    state.active_pipeline = pipeline;
    if (pipeline.beam_from) triggerBeam(pipeline.beam_from);
    if (pipeline.stage === "SKEPTIC_VERDICT") {
      triggerBeam("risk_guard");
      if (pipeline.execution && pipeline.execution.executed) triggerBeam("alpaca_exec");
    }
    if (typeof window.cityOnPipeline === "function") window.cityOnPipeline(pipeline);
    renderPipeline();
    renderCalibration();
  } else if (type === "decision") {
    state.decisions.unshift(data.record);
    if (state.decisions.length > 40) state.decisions.pop();
    if (data.stats) state.stats = data.stats;
    if (data.earnings) state.earnings = data.earnings;
    if (data.department_health) state.department_health = data.department_health;
    renderHeader();
    renderAuditLog();
  } else if (type === "kill_switch") {
    state.kill_switch = Boolean(data.active);
    renderHeader();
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

function setDeskView(view) {
  const next = view === "orbital" ? "orbital" : "city";
  window.deskView = next;
  document.body.classList.toggle("view-city", next === "city");
  document.body.classList.toggle("view-orbital", next === "orbital");
  const cityBtn = document.getElementById("view-city-btn");
  const orbitalBtn = document.getElementById("view-orbital-btn");
  cityBtn.classList.toggle("active", next === "city");
  orbitalBtn.classList.toggle("active", next === "orbital");
  cityBtn.setAttribute("aria-selected", next === "city" ? "true" : "false");
  orbitalBtn.setAttribute("aria-selected", next === "orbital" ? "true" : "false");
  const sub = document.getElementById("brand-sub");
  if (sub) sub.textContent = next === "city" ? "4-AGENT CITY HQ" : "4-AGENT ALPACA CORE";
  try { localStorage.setItem("desk-view", next); } catch (e) {}
  requestAnimationFrame(() => {
    drawEquityChart();
    drawTapeChart();
  });
}

document.getElementById("view-city-btn").addEventListener("click", () => setDeskView("city"));
document.getElementById("view-orbital-btn").addEventListener("click", () => setDeskView("orbital"));

try {
  const params = new URLSearchParams(location.search);
  const requested = params.get("view");
  const saved = localStorage.getItem("desk-view");
  if (requested === "orbital" || requested === "city") setDeskView(requested);
  else setDeskView(saved === "orbital" ? "orbital" : "city");
} catch (e) {
  setDeskView("city");
}

window.addEventListener("resize", () => {
  drawEquityChart();
  drawTapeChart();
});

// Boot: load REST state immediately, then connect WebSocket & start orbital animation
fetch("/api/state", { cache: "no-store" })
  .then((r) => r.json())
  .then((snap) => applySnapshot(snap))
  .catch(() => {});

connectWS();
requestAnimationFrame(drawOrbitalCore);
