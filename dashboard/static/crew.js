/* Crew layer: bot-to-bot comms feed, speech bubbles, relay packets, desk scoreboard.
 *
 * 100% cosmetic. Everything here only READS desk state (window.deskState, pipeline
 * events, /api/learning/stats). Nothing in this file gates, delays, or alters a scan,
 * decision, or order: the visual queue below only paces what is drawn on screen.
 */
(function () {
  const stage = document.getElementById("command-room-stage");
  if (!stage) return;

  const BOTS = {
    size: { name: "Aiden", role: "SCOUT", color: "#ffd43b" },
    news: { name: "Cray", role: "NEWS", color: "#ff4d5a" },
    social: { name: "Alex", role: "SENTIMENT", color: "#c04bff" },
    chart: { name: "AJ", role: "CHARTS", color: "#2b9cff" },
    vet: { name: "Tim", role: "RISK", color: "#22e57b" },
    chief: { name: "Elijah", role: "DECISION", color: "#ff8c24" },
  };
  // Head anchors in backdrop pixels (1280x720), matching ROOM_BLOBS in floor.js.
  // Bubbles sit to the RIGHT of each head (side = head's right edge %), over the desk
  // monitors, so they never cover a face, a painted nameplate, or the wall chart.
  const HEAD = {
    size: { x: 408, y: 356, top: 45.556, side: 34.61 },
    news: { x: 644, y: 354, top: 45.417, side: 52.66 },
    social: { x: 876, y: 351, top: 44.306, side: 71.72 },
    chart: { x: 388, y: 477, top: 62.222, side: 32.81 },
    vet: { x: 642, y: 479, top: 62.5, side: 52.73 },
    chief: { x: 891, y: 478, top: 62.361, side: 72.19 },
    wall: { x: 640, y: 250 },
  };
  const CHAIN = ["size", "news", "social", "chart", "vet", "chief"];
  const MAX_COMMS = 40;
  const HOP_MS = 520;

  let latest = window.deskState || {};
  let comms = [];
  let seenPipeline = new Set();
  let lastAmbient = {};
  let ambientIdx = 0;
  let lastEventAt = 0;
  let edgeStats = null;
  const queue = [];
  let queueBusy = false;
  const packets = [];
  const rings = [];

  // ---------------------------------------------------------------- helpers
  function reduced() { return Boolean(window.floorReducedMotion) || document.body.classList.contains("reduced-motion"); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function clip(s, n) { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; }
  function n(v, d) { const x = Number(v); return Number.isFinite(x) ? x : (d || 0); }
  function money(v, whole) {
    const x = n(v);
    const d = whole ? 0 : 2;
    return (x < 0 ? "-$" : "$") + Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function signed(v, digits) { const x = n(v); return (x >= 0 ? "+" : "") + x.toFixed(digits == null ? 2 : digits); }
  function hhmm(d) { return (d || new Date()).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }); }
  function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

  // ---------------------------------------------------------------- DOM
  const canvas = el("canvas", "crew-canvas");
  canvas.width = 1280; canvas.height = 720;
  canvas.setAttribute("aria-hidden", "true");
  const bubbleLayer = el("div", "crew-bubbles");
  bubbleLayer.setAttribute("aria-hidden", "true");
  const bubbles = {};
  CHAIN.forEach((id) => {
    const b = el("div", "crew-bubble");
    b.style.setProperty("--bot", BOTS[id].color);
    b.style.left = (HEAD[id].side + 0.5) + "%";
    b.style.top = (HEAD[id].top + 0.3) + "%";
    b.hidden = true;
    bubbleLayer.appendChild(b);
    bubbles[id] = { node: b, timer: 0 };
  });

  const commsPanel = el("aside", "holo-panel crew-comms", `
    <header class="holo-head"><span class="holo-dot"></span><strong>CREW COMMS</strong><em id="crew-comms-sub">bot → bot relay</em></header>
    <ol class="comms-list" id="crew-comms-list" aria-live="off"></ol>`);
  commsPanel.setAttribute("aria-label", "Crew comms: live bot-to-bot hand-offs");

  const scorePanel = el("aside", "holo-panel crew-score", `
    <header class="holo-head"><span class="holo-dot gold"></span><strong>DESK SCOREBOARD</strong><em id="score-mode">PAPER</em></header>
    <div class="score-body" id="crew-score-body"></div>`);
  scorePanel.setAttribute("aria-label", "Desk scoreboard");

  const stamp = el("div", "wall-stamp");
  stamp.hidden = true;
  const wall = document.getElementById("wall-monitor");

  const blobLayer = document.getElementById("room-blobs");
  stage.insertBefore(canvas, blobLayer || null);
  stage.appendChild(bubbleLayer);
  stage.appendChild(commsPanel);
  stage.appendChild(scorePanel);
  if (wall) wall.appendChild(stamp);
  const ctx = canvas.getContext("2d");

  // ---------------------------------------------------------------- comms + bubbles
  function pushComms(from, to, text, kind) {
    const entry = { from, to, text, kind: kind || "info", at: new Date() };
    comms.unshift(entry);
    if (comms.length > MAX_COMMS) comms.length = MAX_COMMS;
    const list = document.getElementById("crew-comms-list");
    if (!list) return;
    const bot = BOTS[from] || { name: "DESK", color: "#22d3ee" };
    const target = to === "wall" ? "BIG SCREEN" : to === "desk" ? "DESK" : to ? (BOTS[to] || {}).name || "" : "";
    const li = el("li", "comms-row kind-" + entry.kind + (reduced() ? "" : " enter"));
    li.style.setProperty("--bot", bot.color);
    li.innerHTML = `<span class="comms-who"><i class="comms-blob"></i><b>${esc(bot.name)}</b>${target ? `<span class="comms-arrow">›</span><span class="comms-to">${esc(target)}</span>` : ""}<time>${hhmm(entry.at)}</time></span><span class="comms-text">${esc(text)}</span>`;
    list.insertBefore(li, list.firstChild);
    while (list.childElementCount > MAX_COMMS) list.removeChild(list.lastChild);
  }

  function say(id, text, kind) {
    const b = bubbles[id];
    if (!b) return;
    b.node.className = "crew-bubble kind-" + (kind || "info") + (reduced() ? "" : " pop");
    b.node.innerHTML = `<b>${esc(BOTS[id].name)}</b> ${esc(clip(text, 70))}`;
    b.node.hidden = false;
    b.shownAt = performance.now();
    window.clearTimeout(b.timer);
    b.timer = window.setTimeout(() => { b.node.hidden = true; }, kind === "buy" || kind === "sell" ? 8000 : 4200);
    // Keep the room readable: at most 3 bubbles at once, oldest yields.
    const open = CHAIN.map((k) => bubbles[k]).filter((x) => !x.node.hidden).sort((a, c) => a.shownAt - c.shownAt);
    while (open.length > 3) { const old = open.shift(); old.node.hidden = true; window.clearTimeout(old.timer); }
    if (typeof window.floorExciteBlob === "function") window.floorExciteBlob(id);
  }

  function showStamp(kind, text) {
    if (!wall) return;
    stamp.className = "wall-stamp stamp-" + kind + (reduced() ? "" : " slam");
    stamp.textContent = text;
    stamp.hidden = false;
    window.clearTimeout(showStamp.t);
    showStamp.t = window.setTimeout(() => { stamp.hidden = true; }, kind === "skip" ? 2600 : 7000);
  }

  // Visual pacing queue: purely cosmetic sequencing of already-made decisions.
  function enqueue(step) {
    queue.push(step);
    if (queue.length > 24) queue.splice(0, queue.length - 24);
    if (!queueBusy) drain();
  }
  function drain() {
    const step = queue.shift();
    if (!step) { queueBusy = false; return; }
    queueBusy = true;
    try { step(); } catch (err) { console.warn("crew step failed", err); }
    window.setTimeout(drain, reduced() ? 60 : (queue.length > 6 ? 160 : HOP_MS));
  }
  function hop(from, to, text, kind) {
    enqueue(() => {
      if (text) { say(from, text, kind); pushComms(from, to, text, kind); }
      if (to && HEAD[to]) launchPacket(from, to, kind);
    });
  }

  // ---------------------------------------------------------------- packets (canvas)
  function launchPacket(from, to, kind) {
    if (reduced() || !HEAD[from] || !HEAD[to]) return;
    const color = kind === "fail" || kind === "sell" ? "#ff3b5c" : kind === "buy" || kind === "pass" ? "#18f27a" : (BOTS[from] || {}).color || "#22d3ee";
    packets.push({ from: HEAD[from], to: HEAD[to], color, t0: performance.now(), dur: to === "wall" ? 700 : 620 });
    if (packets.length > 12) packets.shift();
    ensureAnim();
  }
  function bez(a, b, t) {
    const cx = (a.x + b.x) / 2;
    const cy = Math.min(a.y, b.y) - 46 - Math.abs(a.x - b.x) * 0.05;
    const u = 1 - t;
    return { x: u * u * a.x + 2 * u * t * cx + t * t * b.x, y: u * u * a.y + 2 * u * t * cy + t * t * b.y };
  }
  function drawChain(alpha) {
    ctx.save();
    ctx.setLineDash([3, 6]);
    ctx.lineWidth = 2;
    for (let i = 0; i < CHAIN.length - 1; i += 1) {
      const a = HEAD[CHAIN[i]];
      const b = HEAD[CHAIN[i + 1]];
      ctx.strokeStyle = BOTS[CHAIN[i]].color;
      ctx.globalAlpha = alpha;
      ctx.beginPath();
      for (let t = 0; t <= 1.0001; t += 0.05) {
        const p = bez(a, b, t);
        if (t === 0) ctx.moveTo(p.x, p.y); else ctx.lineTo(p.x, p.y);
      }
      ctx.stroke();
    }
    ctx.restore();
  }
  let animating = false;
  function ensureAnim() {
    if (animating) return;
    animating = true;
    requestAnimationFrame(frame);
  }
  function frame(now) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const busy = packets.length || rings.length;
    drawChain(busy ? 0.32 : 0.12);
    for (let i = packets.length - 1; i >= 0; i -= 1) {
      const p = packets[i];
      const t = Math.min(1, (now - p.t0) / p.dur);
      const e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      ctx.save();
      ctx.fillStyle = p.color;
      ctx.shadowColor = p.color;
      ctx.shadowBlur = 14;
      for (let k = 6; k >= 0; k -= 1) {
        const tt = Math.max(0, e - k * 0.035);
        const q = bez(p.from, p.to, tt);
        const s = k === 0 ? 8 : Math.max(2, 6 - k);
        ctx.globalAlpha = k === 0 ? 1 : 0.5 - k * 0.06;
        ctx.fillRect(Math.round(q.x - s / 2), Math.round(q.y - s / 2), s, s);
      }
      ctx.restore();
      if (t >= 1) {
        rings.push({ x: p.to.x, y: p.to.y, color: p.color, t0: now });
        packets.splice(i, 1);
      }
    }
    for (let i = rings.length - 1; i >= 0; i -= 1) {
      const r = rings[i];
      const t = (now - r.t0) / 480;
      if (t >= 1) { rings.splice(i, 1); continue; }
      ctx.save();
      ctx.strokeStyle = r.color;
      ctx.globalAlpha = 1 - t;
      ctx.lineWidth = 3;
      const rad = 8 + t * 30;
      ctx.strokeRect(Math.round(r.x - rad), Math.round(r.y - rad * 0.6), Math.round(rad * 2), Math.round(rad * 1.2));
      ctx.restore();
    }
    if (packets.length || rings.length) {
      requestAnimationFrame(frame);
    } else {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      drawChain(0.12);
      animating = false;
    }
  }

  // ---------------------------------------------------------------- pipeline → conversation
  function sentimentFor(sym) {
    const metric = typeof window.floorDeskMetric === "function" ? window.floorDeskMetric("social") : null;
    const mood = metric ? n(String(metric.metric).replace(/[^\d.-]/g, ""), 50) : 50;
    const lean = mood >= 60 ? "crowd is leaning in" : mood <= 40 ? "crowd is fading it" : "crowd is undecided";
    return `${sym} mood ${Math.round(mood)}/100 — ${lean}`;
  }

  function onPipeline(p) {
    if (!p || !p.stage || !p.symbol) return;
    const stamp = (p.verdict && p.verdict.decided_at) || (p.plan && p.plan.created_at) || (p.catalyst && p.catalyst.analyzed_at) || (p.anomaly && p.anomaly.detected_at) || "";
    const key = p.stage + "|" + p.symbol + "|" + stamp;
    if (seenPipeline.has(key)) return;
    seenPipeline.add(key);
    if (seenPipeline.size > 200) seenPipeline = new Set(Array.from(seenPipeline).slice(-100));
    lastEventAt = Date.now();
    const sym = p.symbol;

    if (p.stage === "VOLUME_SCANNER" && p.anomaly) {
      const a = p.anomaly;
      hop("size", "news", `${sym} ${n(a.relative_volume).toFixed(1)}x RVOL · ${signed(a.change_pct)}% · ${String(a.order_flow_bias || "").toLowerCase()} flow — what's the story?`);
    } else if (p.stage === "NEWS_CATALYST" && p.catalyst) {
      const c = p.catalyst;
      const tag = c.dilution_or_offering_risk ? "⚠ dilution risk" : c.is_verified_catalyst ? "verified" : "unverified";
      const kind = c.dilution_or_offering_risk ? "fail" : "info";
      hop("news", "social", `${String(c.catalyst_category || "none").toUpperCase()} (${tag}, sent ${signed(c.sentiment_score)}): ${clip(c.catalyst_summary, 70)}`, kind);
      hop("social", "chart", sentimentFor(sym));
    } else if (p.stage === "TACTICIAN" && p.plan) {
      const pl = p.plan;
      hop("chart", "vet", `${pl.direction} ${pl.position_size}sh @ ${n(pl.entry_price).toFixed(2)} · stop ${n(pl.stop_loss).toFixed(2)} · tgt ${n(pl.take_profit).toFixed(2)} · ${n(pl.risk_reward_ratio).toFixed(1)}R`);
    } else if (p.stage === "SKEPTIC_VERDICT" && p.verdict) {
      const rc = p.risk_check || {};
      const v = p.verdict;
      const pl = p.plan || {};
      if (rc.approved) hop("vet", "chief", `✓ risk clear · ${n(pl.risk_pct_of_equity).toFixed(2)}% of equity at risk`, "pass");
      else hop("vet", "chief", "✗ " + clip((rc.reasons || [])[0] || "risk gate failed", 70), "fail");
      const banner = (((latest.live_desks || {}).cognition || latest.cognition || {}).similar_trades_banner) || "";
      if (banner) enqueue(() => pushComms("chief", null, "memory check: " + banner, "memory"));
      const cmd = String(v.command || "SKIP").toUpperCase();
      const kind = cmd === "BUY" ? "buy" : cmd === "SELL" ? "sell" : "skip";
      const why = cmd === "SKIP" ? " — " + clip((v.flaws_identified || [])[0] || v.reasoning || "", 60) : "";
      hop("chief", "wall", `${cmd} ${sym} · ${n(v.confidence)}% conf${why}`, kind);
      const ex = p.execution || {};
      enqueue(() => {
        if (ex.executed) showStamp(kind, `${cmd} ${sym} ×${ex.qty || pl.position_size || ""}`);
        else showStamp("skip", "SKIP " + sym);
      });
    }
  }

  // Ambient chatter: only when a live desk reports something NEW (no looping filler).
  function ambient() {
    if (Date.now() - lastEventAt < 15000) return;
    const live = latest.live_desks || {};
    const cog = live.cognition || latest.cognition || {};
    const metric = (id) => (typeof window.floorDeskMetric === "function" ? window.floorDeskMetric(id) : null);
    const candidates = [
      () => {
        const h = ((live.news || {}).headlines || [])[0];
        return h && h.title ? ["news", "Headline: " + clip(h.title, 90)] : null;
      },
      () => {
        const sym = String(cog.ticker || (latest.market_screen || {}).active_symbol || "");
        return sym ? ["social", sentimentFor(sym)] : null;
      },
      () => (cog.what_i_see ? ["chart", "I see: " + clip(cog.what_i_see, 90)] : null),
      () => {
        const row = ((latest.market_screen || {}).tickers || []).slice().sort((a, b) => Math.abs(n(b.change_pct)) - Math.abs(n(a.change_pct)))[0];
        return row ? ["size", `Biggest mover on the board: ${row.symbol} ${signed(row.change_pct)}%`] : null;
      },
      () => {
        const m = metric("vet");
        return m && m.metric ? ["vet", "Vet checklist: " + m.metric] : null;
      },
    ];
    for (let i = 0; i < candidates.length; i += 1) {
      ambientIdx = (ambientIdx + 1) % candidates.length;
      const got = candidates[ambientIdx]();
      if (!got) continue;
      const [id, text] = got;
      if (lastAmbient[id] === text) continue;
      lastAmbient[id] = text;
      say(id, text, "ambient");
      pushComms(id, null, text, "ambient");
      return;
    }
  }

  // ---------------------------------------------------------------- scoreboard
  const EDGE_ROWS = [
    { key: "NEWS", id: "news" },
    { key: "SOCIAL", id: "social" },
    { key: "VET", id: "vet" },
    { key: "CHIEF", id: "chief" },
  ];
  async function loadEdge() {
    try {
      const res = await fetch("/api/learning/stats", { cache: "no-store" });
      if (res.ok) edgeStats = await res.json();
    } catch (err) { /* offline: keep last */ }
    renderScore();
  }

  function renderScore() {
    const body = document.getElementById("crew-score-body");
    if (!body) return;
    const acct = latest.account || {};
    const earn = latest.earnings || {};
    const overall = (edgeStats && edgeStats.overall) || {};
    const minN = (edgeStats && edgeStats.min_sample_size) || 50;
    const closed = n(overall.trades);
    const dayPnl = n(acct.day_pnl != null ? acct.day_pnl : earn.day_pnl);
    const dayPct = n(acct.day_pnl_pct != null ? acct.day_pnl_pct : earn.day_pnl_pct);
    const wins = Math.round(closed * n(overall.win_rate) / 100);
    const losses = Math.max(0, closed - wins);
    const exp = overall.expectancy;
    const positions = acct.open_positions || [];
    const loss = Math.max(0, -dayPct);
    const breaker = 3;
    const modeEl = document.getElementById("score-mode");
    if (modeEl) {
      const mtc = acct.minutes_to_close;
      modeEl.textContent = (latest.mode === "LIVE" ? "LIVE" : "PAPER") + (acct.market_open ? (mtc != null && mtc <= 20 ? ` · BELL ${Math.max(0, Math.round(mtc))}m` : " · OPEN") : " · CLOSED");
    }

    const edgeHtml = EDGE_ROWS.map((row) => {
      const ag = ((edgeStats && edgeStats.agents) || {})[row.key] || {};
      const a = ag.agreed || {};
      const d = ag.disagreed || {};
      const sample = Math.min(n(a.trades), n(d.trades));
      let tag = `LEARNING ${sample}/${minN}`;
      let tagCls = "learning";
      if (ag.adds_value) { tag = "CARRYING"; tagCls = "carry"; }
      else if (ag.sample_status === "CONSISTENT" && n(ag.value_add_delta) < 0) { tag = "DRAGGING"; tagCls = "drag"; }
      else if (ag.sample_status && ag.sample_status !== "NOT ENOUGH DATA") { tag = "MIXED"; tagCls = "learning"; }
      const wrA = n(a.win_rate);
      const wrD = n(d.win_rate);
      const bot = BOTS[row.id];
      return `<li class="edge-row" style="--bot:${bot.color}">
        <span class="edge-name"><i class="comms-blob"></i>${esc(bot.name)}</span>
        <span class="edge-bar" title="Win rate when ${esc(bot.name)} agreed (${n(a.trades)} trades) vs disagreed (${n(d.trades)} trades)">
          <i class="agree" style="width:${Math.max(2, wrA)}%"></i><i class="disagree" style="width:${Math.max(2, wrD)}%"></i>
        </span>
        <span class="edge-num">${a.trades ? wrA.toFixed(0) + "%" : "—"}<small>/${d.trades ? wrD.toFixed(0) + "%" : "—"}</small></span>
        <span class="edge-tag ${tagCls}">${tag}</span>
      </li>`;
    }).join("");

    const posHtml = positions.length
      ? positions.slice(0, 3).map((p) => `<li><b>${esc(p.symbol)}</b><span>${p.side === "short" ? "S" : "L"} ${n(p.qty)}</span><span class="${n(p.unrealized_pl) >= 0 ? "pos" : "neg"}">${money(p.unrealized_pl)}</span></li>`).join("")
        + (positions.length > 3 ? `<li class="muted-row">+${positions.length - 3} more</li>` : "")
      : `<li class="muted-row">Flat — no open positions</li>`;

    body.innerHTML = `
      <div class="score-hero">
        <div><span class="lbl">DAY P&amp;L</span><strong class="${dayPnl >= 0 ? "pos" : "neg"}" title="${money(dayPnl)}">${dayPnl >= 0 ? "+" : ""}${money(dayPnl, Math.abs(dayPnl) >= 1000)}</strong><small class="${dayPct >= 0 ? "pos" : "neg"}">${signed(dayPct)}%</small></div>
        <div><span class="lbl">W · L</span><strong>${wins}<i>·</i>${losses}</strong><small>${closed ? n(overall.win_rate).toFixed(0) + "% win" : "no closes yet"}</small></div>
        <div><span class="lbl">EXPECTANCY</span><strong class="${n(exp) >= 0 ? "pos" : "neg"}">${exp == null || !closed ? "—" : signed(exp) + "R"}</strong><small>${overall.profit_factor ? "PF " + n(overall.profit_factor).toFixed(2) : "per trade"}</small></div>
      </div>
      <div class="score-meter" title="Daily loss vs ${breaker}% circuit breaker">
        <span class="lbl">BREAKER</span><span class="meter"><i style="width:${Math.min(100, loss / breaker * 100)}%" class="${loss >= breaker * 0.66 ? "hot" : ""}"></i></span><span class="mono">${loss.toFixed(2)}/${breaker}%</span>
      </div>
      <div class="score-meter" title="No statistical conclusions under ${minN} closed trades">
        <span class="lbl">SAMPLE</span><span class="meter sample"><i style="width:${Math.min(100, closed / minN * 100)}%"></i></span><span class="mono">${closed}/${minN}</span>
      </div>
      <div class="score-sub">WHO'S CARRYING <em>win% agreed / disagreed</em></div>
      <ol class="edge-list">${edgeHtml}</ol>
      <div class="score-sub">OPEN BOOK</div>
      <ol class="pos-list">${posHtml}</ol>`;
  }

  // ---------------------------------------------------------------- wiring
  function seed() {
    const decisions = (latest.decisions || []).slice(0, 4).reverse();
    pushComms("chief", null, "Desk online — crew comms linked. Rules locked; Eli approves all changes.", "memory");
    decisions.forEach((d) => {
      const v = d.verdict || {};
      if (!v.command) return;
      const cmd = String(v.command).toUpperCase();
      pushComms("chief", "wall", `${cmd} ${d.symbol || v.symbol || ""} · ${n(v.confidence)}% conf`, cmd === "BUY" ? "buy" : cmd === "SELL" ? "sell" : "skip");
    });
  }

  const prevPipeline = window.floorOnPipeline;
  window.floorOnPipeline = function (pipeline) {
    if (typeof prevPipeline === "function") prevPipeline(pipeline);
    onPipeline(pipeline);
  };
  const prevState = window.floorOnState;
  let scoreTick = 0;
  window.floorOnState = function (st) {
    if (typeof prevState === "function") prevState(st);
    latest = st || latest;
    const now = Date.now();
    if (now - scoreTick > 1000) { scoreTick = now; renderScore(); }
  };

  latest = window.deskState || latest;
  seed();
  if (latest.active_pipeline) onPipeline(latest.active_pipeline);
  renderScore();
  loadEdge();
  window.setInterval(loadEdge, 20000);
  window.setInterval(ambient, 9000);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  drawChain(0.12);

  window.crewCommsFor = function (id, limit) {
    return comms.filter((c) => c.from === id || c.to === id).slice(0, limit || 3);
  };
  window.crewCommsAll = function () { return comms; };
  window.crewSay = say;
  window.crewComms = pushComms;
})();
