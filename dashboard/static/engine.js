/* ALPHA ENGINE view: shows the strategy mutator's results. Read-only: it reads
   window.deskState and GETs /api/playbook/mutations. It sends nothing and decides nothing. */
(function () {
  "use strict";
  const anchor = document.getElementById("arena") || document.querySelector(".ticker-tape");
  if (!anchor) return;
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d) => { const n = Number(v); return Number.isFinite(n) ? n : (d || 0); };
  const sgn = (v, p) => `${num(v) >= 0 ? "+" : "−"}${Math.abs(num(v)).toFixed(p == null ? 2 : p)}`;
  const cls = (v) => (num(v) > 0 ? "up" : num(v) < 0 ? "dn" : "mut");
  const usd = (v) => `${num(v) < 0 ? "−" : ""}$${Math.abs(num(v)).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  const S = () => window.deskState || {};
  const html = (node, h) => { if (node && node.__h !== h) { node.__h = h; node.innerHTML = h; } };

  const root = document.createElement("main");
  root.id = "engine";
  root.setAttribute("aria-label", "Alpha engine: strategy mutator");
  root.innerHTML = `
    <header class="en-top">
      <div class="en-logo" aria-hidden="true">✳</div>
      <div class="en-title"><h1>THE BOARD // ALPHA ENGINE</h1><p id="en-sub"></p></div>
      <div class="en-stats" id="en-stats"></div>
    </header>
    <div class="en-desks" id="en-desks"></div>
    <div class="en-slots" id="en-slots"></div>
    <div class="en-col">
      <section class="en-panel"><div class="en-head"><b id="en-lefttitle">Live tape &amp; positions</b><span id="en-acct"></span></div><div class="en-tabs en-lefttabs" id="en-left"><button type="button" data-l="equity">01 Equity</button><button type="button" data-l="tape" class="on">02 Watch</button><button type="button" data-l="depth">03 Depth</button><button type="button" data-l="signal">04 Signal</button><button type="button" data-l="wire">05 Assets</button><button type="button" data-l="heat">06 Heat</button><button type="button" data-l="matrix">07 Matrix</button></div><div class="en-body" id="en-tape"></div><div class="en-body en-lp" id="en-leftpane" hidden></div><div class="en-foot" id="en-tapefoot"></div></section>
      <section class="en-panel"><div class="en-head"><b>Bot &amp; strategy logs</b><div class="en-tabs" id="en-tabs"><button type="button" data-f="live" class="on">Live</button><button type="button" data-f="all">Rules</button><button type="button" data-f="kept">Kept</button><button type="button" data-f="killed">Killed</button></div></div><div class="en-body" id="en-log"></div><div class="en-foot" id="en-logfoot"></div><div class="en-dd" id="en-dd"></div></section>
    </div>
    <section class="en-panel en-net"><canvas id="en-canvas" aria-hidden="true"></canvas>
      <div class="en-head" style="position:relative;background:rgba(14,14,11,0.85)"><div class="en-tabs" id="en-views"><button type="button" data-v="net" class="on">Bot network</button><button type="button" data-v="feed">Live feed</button><button type="button" data-v="research">Research desk</button><button type="button" data-v="charts">Night charts</button><button type="button" data-v="dip">Dip desk</button></div><span id="en-nethead"></span></div>
      <div class="en-feed" id="en-feed" hidden><div class="en-feedmain"><div class="en-feedhead"><div class="en-tabs" id="en-feedtabs"><button type="button" data-k="all" class="on">Everything</button><button type="button" data-k="bots">The six bots</button><button type="button" data-k="desks">Desks</button><button type="button" data-k="orders">Orders only</button></div><span id="en-feedcount"></span></div><div class="en-feedlist" id="en-feedlist" aria-live="polite"></div></div><div class="en-now" id="en-now"></div></div>
      <div class="en-research" id="en-research" hidden></div>
      <div class="en-charts" id="en-charts" hidden></div>
      <div class="en-research en-dip" id="en-dip" hidden></div>
      <div id="en-cards"></div>
      <div class="en-legend"><span><i style="background:#F5B83D"></i>locked</span><span><i style="background:#3ddc84"></i>kept</span><span><i style="background:#5a5636"></i>killed</span><span>each dot is one tested rule</span></div>
    </section>
    <footer class="en-bar" id="en-bar"></footer>`;
  anchor.insertAdjacentElement("afterend", root);
  const $ = (id) => document.getElementById(id);

  // ---- view switch
  const actions = document.querySelector(".header-actions");
  const btn = document.createElement("button");
  btn.type = "button"; btn.className = "action-btn"; btn.id = "engine-toggle";
  function setEngine(on) {
    document.body.classList.toggle("engine-on", on);
    if (on) document.body.classList.add("arena-on");
    btn.textContent = on ? "Guild" : "Engine";
    btn.title = on ? "Back to the guild hall" : "Open the alpha engine (strategy mutator)";
    try { localStorage.setItem("deskEngine", on ? "1" : "0"); } catch (e) { /* private mode */ }
    window.dispatchEvent(new Event("resize"));
    if (on) { size(); render(); }
  }
  btn.addEventListener("click", () => setEngine(!document.body.classList.contains("engine-on")));
  if (actions) actions.insertBefore(btn, actions.firstChild);

  // ---- data
  let data = null, left = "tape", filter = "live", selected = null, quant = null, view = "feed";
  try { view = ({ research: "research", feed: "feed", charts: "charts", dip: "dip" })[localStorage.getItem("deskEngineView")] || "net"; } catch (e) { /* ignore */ }
  async function loadQuant() {
    try {
      const r = await fetch("/api/quant", { cache: "no-store" });
      if (r.ok) { quant = await r.json(); renderResearch(); }
    } catch (e) { /* keep last good */ }
  }
  function renderResearch() {
    const node = $("en-research"), q = quant || {};
    root.querySelectorAll("#en-views button").forEach((b) => b.classList.toggle("on", b.dataset.v === view));
    node.hidden = view !== "research";
    root.querySelector(".en-net").classList.toggle("research", view !== "net");
    renderCharts(); renderDip(); renderFeed(true);
    if (view !== "research") return;
    if (!(q.symbols || []).length) { html(node, `<p class="mut" style="padding:1em">Research report is loading (daily prices, VIX and futures positioning). It refreshes every 30 minutes.</p>`); return; }
    const pctCell = (v) => (v == null ? `<td class="mut">–</td>` : `<td class="${cls(v)}">${sgn(v, 1)}%</td>`);
    const arrow = { up: "▲ UP", down: "▼ DOWN", mixed: "◆ MIXED" };
    const rows = q.symbols.map((s) => `<tr><th>${esc(s.symbol)}</th><td>$${num(s.price).toFixed(2)}</td>${pctCell(s.trend.returns["1m"])}${pctCell(s.trend.returns["3m"])}${pctCell(s.trend.returns["12m"])}
      <td class="${s.trend.label === "up" ? "up" : s.trend.label === "down" ? "dn" : "mut"}"><b>${arrow[s.trend.label]}</b></td><td>${num(s.vol_pct).toFixed(0)}%</td>
      <td><span class="en-w"><i style="width:${Math.min(100, num(s.weight_pct) * 5)}%"></i></span>${num(s.weight_pct).toFixed(1)}%</td>
      <td>${s.alpha ? `<span class="en-w a"><i style="width:${num(s.alpha.composite) * 100}%"></i></span>${num(s.alpha.composite).toFixed(2)}` : "–"}</td></tr>`).join("");
    const v = q.volatility || {}, b = q.breadth || {};
    const pos = Object.entries(q.positioning || {}).filter((e) => e[1]).map(([name, p]) => `<div class="en-kv"><dt>${esc(name)} · week of ${esc(p.date)}</dt>
      <dd>Asset managers <b class="${cls(p.asset_managers_net_pct)}">${sgn(p.asset_managers_net_pct, 1)}%</b> of open interest <small>higher than ${p.asset_managers_percentile}% of the last ${p.weeks} weeks</small></dd>
      <dd>Hedge funds <b class="${cls(p.leveraged_funds_net_pct)}">${sgn(p.leveraged_funds_net_pct, 1)}%</b> <small>higher than ${p.leveraged_funds_percentile}% of the last ${p.weeks} weeks</small></dd></div>`).join("");
    const sizing = (q.sizing || []).map((s) => `<tr><th>#${s.id} ${esc(s.name)}</th><td>${num(s.win_rate).toFixed(0)}%</td><td>${num(s.payoff).toFixed(2)}</td><td>${num(s.full_pct).toFixed(1)}%</td><td class="${s.probe ? "dn" : "up"}"><b>${num(s.engine_risk_pct).toFixed(2)}%</b>${s.probe ? " probe" : ""}</td></tr>`).join("");
    html(node, `
      <div class="en-rs-main"><h3>TREND, RISK AND SIGNALS · LOOKBACKS = 1, 3, 12 MONTHS</h3>
        <table class="en-table"><thead><tr><th>Stock</th><th>Price</th><th>1 mo</th><th>3 mo</th><th>12 mo</th><th>Trend</th><th>Volatility</th><th>Risk-parity weight</th><th>Formula score</th></tr></thead><tbody>${rows}</tbody></table>
        <p class="en-rs-note">Trend is the direction of the 1, 3 and 12 month returns together (time-series momentum). Risk-parity weight gives each stock equal risk: calmer stocks get more. Formula score ranks four published WorldQuant formulas across these stocks (1 is highest). These are measurements, not predictions.</p></div>
      <div class="en-rs-side">
        <div class="en-kv"><dt>Market trend breadth</dt><dd><b class="up">${num(b.up)}</b> up · <b class="dn">${num(b.down)}</b> down · ${num(b.total) - num(b.up) - num(b.down)} mixed, of ${num(b.total)}</dd></div>
        ${v.available ? `<div class="en-kv"><dt>Volatility</dt><dd>VIX <b>${num(v.vix).toFixed(1)}</b> (${esc(v.level)})${v.vix3m ? ` · 3-month ${num(v.vix3m).toFixed(1)}` : ""}</dd>${v.term ? `<dd><small>Ratio ${num(v.ratio).toFixed(2)}: ${esc(v.term)}</small></dd>` : ""}</div>` : ""}
        ${pos ? `<h3>FUTURES POSITIONING (CFTC, WEEKLY)</h3>${pos}` : ""}
        <h3>POSITION SIZING (KELLY, QUARTER SIZE, MAX 1%)</h3>
        ${sizing ? `<table class="en-table sm"><thead><tr><th>Survivor</th><th>Won</th><th>Win/loss</th><th>Full Kelly</th><th>Engine risks</th></tr></thead><tbody>${sizing}</tbody></table><p class="en-rs-note">Based on each survivor's sealed months only. No proven edge means Kelly says risk nothing, so the engine uses a 0.10% probe size just to keep collecting evidence.</p>` : `<p class="en-rs-note">No survivors to size yet.</p>`}
        ${(q.not_covered || []).map((t) => `<p class="en-rs-note">Not covered: ${esc(t)}</p>`).join("")}
      </div>`);
  }
  const cands = () => (data && data.candidates) || [];
  const locked = () => cands().filter((c) => c.status === "locked").sort((a, b) => a.slot - b.slot);
  const sealedOk = (c) => c.sealed.trades >= 20 && c.sealed.expectancy_r > 0;
  async function load() {
    try {
      const r = await fetch("/api/playbook/mutations", { cache: "no-store" });
      if (r.ok) { data = await r.json(); layoutNodes(); render(); }
    } catch (e) { /* keep last good */ }
  }

  // ---- panels
  function candles(rows) {                                   // rows: {o,h,l,c,v}. Yellow = up, pink = down, squares = volume
    const r = (rows || []).filter((b) => b.h > 0 && b.l > 0).slice(-36);
    if (r.length < 4) return "<span></span>";
    const lo = Math.min(...r.map((b) => b.l)), hi = Math.max(...r.map((b) => b.h)), span = (hi - lo) || 1, vmax = Math.max(1e-9, ...r.map((b) => b.v || 0));
    const Y = (v) => 2 + (hi - v) / span * 25, w = 144 / 36, x0 = (36 - r.length) * w;
    let out = `<line x1="0" y1="${Y(r[0].o).toFixed(1)}" x2="144" y2="${Y(r[0].o).toFixed(1)}" stroke="#6f6a4c" stroke-width="0.5" stroke-dasharray="1 2" vector-effect="non-scaling-stroke"/>`;
    r.forEach((b, i) => {
      const up = b.c >= b.o, col = up ? "#F5B83D" : "#E5383B", x = x0 + i * w, top = Y(Math.max(b.o, b.c)), ht = Math.max(0.9, Math.abs(Y(b.o) - Y(b.c)));
      out += `<line x1="${(x + w / 2).toFixed(1)}" y1="${Y(b.h).toFixed(1)}" x2="${(x + w / 2).toFixed(1)}" y2="${Y(b.l).toFixed(1)}" stroke="${col}" stroke-width="1" vector-effect="non-scaling-stroke"/><rect x="${(x + w * 0.2).toFixed(1)}" y="${top.toFixed(1)}" width="${(w * 0.6).toFixed(1)}" height="${ht.toFixed(1)}" fill="${col}"/>`;
      const vh = b.v ? 1 + (b.v / vmax) * 4 : 0.8;
      out += `<rect x="${(x + w * 0.2).toFixed(1)}" y="${(38 - vh).toFixed(1)}" width="${(w * 0.6).toFixed(1)}" height="${vh.toFixed(1)}" fill="${col}" opacity="${i === r.length - 1 ? 1 : 0.75}"/>`;
    });
    const last = r[r.length - 1];
    out += `<circle cx="${(x0 + (r.length - 0.5) * w).toFixed(1)}" cy="${Y(last.c).toFixed(1)}" r="1.6" fill="#fff" class="en-livedot"/>`;
    return `<svg class="cdl" viewBox="0 0 144 40" preserveAspectRatio="none" aria-hidden="true">${out}</svg>`;
  }
  function spark(bars, up) {
    const v = (bars || []).map((b) => num(b.close)).filter((x) => x > 0).slice(-48);
    if (v.length < 3) return "";
    const lo = Math.min(...v), hi = Math.max(...v), span = (hi - lo) || 1;
    const pts = v.map((x, i) => `${(i / (v.length - 1) * 100).toFixed(1)},${(18 - (x - lo) / span * 16).toFixed(1)}`).join(" ");
    return `<svg viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${up ? "#3ddc84" : "#E5383B"}" stroke-width="1.4" vector-effect="non-scaling-stroke"/></svg>`;
  }
  let night = null, nightAt = 0;
  let nightBusy = false;
  async function loadNight() {
    if (nightBusy || document.hidden) return;          // never stack requests; rest while the tab is in the background
    nightBusy = true;
    try {
      const r = await fetch("/api/night", { cache: "no-store" });
      if (r.ok) { const was = night; night = await r.json(); nightAt = Date.now(); pulsePrices(was, night); renderTape(); renderLeft(); renderCharts(); renderDesks(); }
    } catch (e) { /* keep last good */ }
    nightBusy = false;
  }
  const ago = (ts) => { const s = Math.max(0, Date.now() / 1000 - num(ts)); return s < 90 ? `${Math.round(s)}s ago` : `${Math.round(s / 60)} min ago`; };
  const px = (v) => (num(v) >= 100 ? num(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : num(v) >= 1 ? num(v).toFixed(3) : num(v).toFixed(5));
  let dip = null;
  async function loadDip() {
    try {
      const r = await fetch("/api/dip", { cache: "no-store" });
      if (r.ok) { dip = await r.json(); renderDip(); renderDesks(); }
    } catch (e) { /* keep last good */ }
  }
  function momentumDeskLine(k) {
    k = k || {};
    if (!k.enabled) return "";
    const band = k.upper ? ` At ${esc(k.last_check)}: QQQ $${num(k.price).toFixed(2)}, noise area $${num(k.lower).toFixed(2)} to $${num(k.upper).toFixed(2)}.` : "";
    return `<b class="${k.side ? "hot" : ""}">${num(k.side) > 0 ? "LONG" : num(k.side) < 0 ? "SHORT" : "FLAT"}</b> · ${esc(k.note || "")}.${band} Checks every 30 minutes from 10:00 to 15:30 New York time, always flat by 15:45, 30% of the account with a stop 1.5% away.`;
  }
  function momentumLine(m) {
    m = m || {};
    if (m.status !== "done") return m.status && /failed/.test(m.status) ? "The test could not run: " + esc(m.status) + "." : "The popular \"noise area\" momentum method is being replayed on 3 years of 5-minute prices for QQQ, SPY, IWM and DIA. It only trades if it passes. Result appears here about 15 minutes after a deploy.";
    const best = (m.symbols || []).filter((s) => (s.variations || []).length).map((s) => { const v = s.variations[0]; return `${esc(s.symbol)} train ${sgn(v.train.pct_per_day, 3)}%/day, check ${sgn(v.check.pct_per_day, 3)}%, sealed ${sgn(v.sealed.pct_per_day, 3)}%${v.kept ? " (passed)" : ""}`; }).join(" · ");
    return `The popular "noise area" momentum method on 3 years of 5-minute prices: ${num(m.kept)} of ${num(m.tested)} variations made money in both training and check. Best per fund: ${best || "no data"}. ${num(m.kept) ? "A thin edge on one fund out of four: a candidate, traded small." : "It is not traded."}`;
  }
  function renderDip() {
    const node = $("en-dip");
    node.hidden = view !== "dip";
    if (view !== "dip") return;
    const d = dip || {}, bt = d.backtest || {}, rule = d.rule || {}, open = d.open || [], closes = Object.fromEntries((d.table || []).map((r) => [r.symbol, r.close]));
    if (!d.enabled) { html(node, `<p class="mut" style="padding:1em">${dip ? "The dip desk is off here (it only runs on the paper account)." : "Loading the dip desk."}</p>`); return; }
    const rows = (d.table || []).map((r) => `<tr class="${/buy|holding/.test(r.state) ? "hot" : ""}"><td><b>${esc(r.symbol)}</b></td><td>${r.close == null ? "" : "$" + num(r.close).toFixed(2)}</td><td class="${num(r.rsi) < num(rule.rsi_buy) ? "up" : ""}">${r.rsi == null ? "" : num(r.rsi).toFixed(0)}</td><td class="${num(r.range_pos) < num(rule.range_buy) ? "up" : ""}">${r.range_pos == null ? "" : Math.round(num(r.range_pos) * 100) + "%"}</td><td>${r.above_trend == null ? "" : r.above_trend ? "above" : "below"}</td><td>${esc(r.state)}</td></tr>`).join("");
    const held = open.map((p) => { const now = num(closes[p.symbol]) || num(p.entry), pl = (now - num(p.entry)) * num(p.qty); return `<tr><td><b>${esc(p.symbol)}</b></td><td>${num(p.qty)}</td><td>$${num(p.entry).toFixed(2)}</td><td>$${num(p.stop).toFixed(2)} ${p.stop_at_broker === true ? `<span class="up" title="A stop order is resting at the broker">✓ at broker</span>` : p.stop_at_broker === false ? `<b class="down" title="No stop order was found at the broker">NOT at broker</b>` : `<span class="mut" title="Not checked yet">unchecked</span>`}</td><td>${esc(p.opened)}</td><td class="${cls(pl)}">${sgn(pl, 0)}$</td></tr>`; }).join("");
    html(node, `<div><h3>TODAY'S READINGS · ${(d.table || []).length} FUNDS</h3>
      <table class="en-table"><thead><tr><th>Fund</th><th>Price</th><th>RSI(3)</th><th>In day's range</th><th>200-day avg</th><th>Status</th></tr></thead><tbody>${rows || `<tr><td colspan="6">Loading prices.</td></tr>`}</tbody></table>
      <p class="mut">${esc(d.note || "")}${d.last_action ? " · last: " + esc(d.last_action) : ""}</p></div>
      <div><h3>THE RULE</h3><p>Buy at the close when a fund's RSI(${num(rule.rsi_n)}) is under ${num(rule.rsi_buy)}, it closes in the bottom ${Math.round(num(rule.range_buy) * 100)}% of the day's range, and it is above its 200-day average. Sell at the close once it is back above its 5-day average, or after ${num(rule.max_hold_days)} trading days. Stop ${num(rule.stop_atr)} x ATR below the entry, resting at the broker. ${num(rule.risk_pct)}% of the account at risk per trade, at most ${num(rule.cap_pct)}% of the account in one fund, at most ${num(rule.max_positions)} funds.</p>
      <h3>WHY THIS ONE</h3><p>Replayed on ${num(bt.years)} years of daily prices for ${num(bt.funds)} funds: ${num(bt.trades).toLocaleString("en-US")} trades (about ${num(bt.trades_per_year)} a year), ${num(bt.win_pct)}% winners, about ${num(bt.per_year_pct)}% a year, worst drop ${num(bt.worst_drop_pct)}%, losing years ${esc(bt.losing_years)}. Per year in training ${sgn(bt.train_pct, 1)}%, check ${sgn(bt.check_pct, 1)}%, sealed ${sgn(bt.sealed_pct, 1)}%. Small and steady, not fast. Past results do not guarantee future ones.</p>
      <h3>MOMENTUM DESK · QQQ INTRADAY, LONG AND SHORT</h3><p>${momentumDeskLine(d.momentum_desk)} ${momentumLine(d.momentum)}</p>
      <h3>HOLDING · ${open.length}</h3>${held ? `<table class="en-table"><thead><tr><th>Fund</th><th>Shares</th><th>Entry</th><th>Stop</th><th>Since</th><th>P&L</th></tr></thead><tbody>${held}</tbody></table>` : `<p class="mut">Nothing held. It trades once a day at 3:51 PM New York time.</p>`}</div>`);
  }
  function studyLine(st) {
    st = st || {};
    if (st.status === "running" || st.status === "not_run") return "Rule search: replaying 180 days of crypto prices (about 2 minutes).";
    if (st.status !== "done") return "Rule search: no result yet.";
    const lock = st.locked || [], best = (st.best || [])[0];
    if (lock.length) return `Rule search: ${num(st.tested)} variations on ${num(st.days)} days, ${lock.length} in use: ` + lock.map((r) => `${r.frame}-min ${esc(r.kind)} (check ${sgn(r.check.mean_r, 2)}R, sealed ${sgn(r.sealed.mean_r, 2)}R over ${num(r.sealed.n)})`).join("; ") + ".";
    return `Rule search: ${num(st.tested)} variations on ${num(st.days)} days of prices, none made money after fees in both training and check` + (best ? ` (closest: ${sgn(Math.min(best.train.mean_r, best.check.mean_r), 2)}R per trade)` : "") + `. So trades here are unproven and risk about $25 each.`;
  }
  function renderCharts() {
    const node = $("en-charts");
    node.hidden = view !== "charts";
    if (view !== "charts") return;
    const n = night || {}, charts = n.charts || [], live = Object.fromEntries((n.prices || []).map((p) => [p.symbol, p.price]));
    if (!n.enabled) { html(node, `<p class="mut" style="padding:1em">${night ? "The night desk is off here (it only runs on the paper account)." : "Loading the night desk."}</p>`); return; }
    html(node, charts.map((c) => {
      const cs = c.candles || [], t = c.trade, W = 300, H = 120, last = live[c.symbol] || (cs.length ? cs[cs.length - 1][4] : 0);
      if (!cs.length) return `<div class="en-chart"><h4>${esc(c.symbol.replace("/USD", ""))}</h4><p class="mut">Waiting for prices.</p></div>`;
      let lo = Math.min(...cs.map((k) => k[3]), last), hi = Math.max(...cs.map((k) => k[2]), last);
      const span = (hi - lo) || last * 0.002 || 1;
      if (t) for (const v of [t.entry, t.stop, t.target]) if (v > lo - span && v < hi + span) { lo = Math.min(lo, v); hi = Math.max(hi, v); }   // a far-away line is pinned to the edge instead of squashing the candles
      const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
      const y = (v) => ((hi - v) / (hi - lo) * H).toFixed(1), bw = (W - 44) / cs.length;
      const line = (v, k, label) => (v > lo && v < hi ? `<line class="${k}" x1="0" x2="${W - 44}" y1="${y(v)}" y2="${y(v)}"/><text class="${k}" x="${W - 42}" y="${(+y(v) + 3).toFixed(1)}">${label}</text>` : "");
      const pinned = (v, k, label) => (v >= hi ? `<text class="${k}" x="2" y="6">${label} \u25B2</text>` : v <= lo ? `<text class="${k}" x="2" y="${H - 2}">${label} \u25BC</text>` : line(v, k, label));
      const candles = cs.map((k, i) => { const x = (i * bw + bw / 2).toFixed(1), up = k[4] >= k[1]; return `<line class="${up ? "u" : "d"}" x1="${x}" x2="${x}" y1="${y(k[2])}" y2="${y(k[3])}"/><rect class="${up ? "u" : "d"}" x="${(i * bw + bw * 0.18).toFixed(1)}" width="${(bw * 0.64).toFixed(1)}" y="${y(Math.max(k[1], k[4]))}" height="${Math.max(0.6, Math.abs(y(k[1]) - y(k[4]))).toFixed(1)}"/>`; }).join("");
      const levels = (c.levels || []).map((l) => line(l.price, l.price < last ? "sup" : "res", (l.price < last ? "S " : "R ") + px(l.price))).join("");
      const trade = t ? pinned(t.entry, "ent", "IN " + px(t.entry)) + pinned(t.stop, "sl", "SL " + px(t.stop)) + pinned(t.target, "tp", "TP " + px(t.target)) : "";
      return `<div class="en-chart${t ? " live" : ""}"><h4>${esc(c.symbol.replace("/USD", ""))} <span>$${px(last)}</span><em>${t ? `${esc(t.direction)} · ${esc(t.kind || "trade")} · ${esc(t.state)} · ` : ""}${num(c.frame) === 1 ? `<i class="en-livedot"></i>live · 1-min candles` : "15-min candles"}</em></h4><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${levels}${candles}${trade}${line(last, "now", px(last))}</svg><p>${esc(c.see || "")}</p></div>`;
    }).join("") + `<p class="en-chartnote">Green dashes: support. Red dashes: resistance (from 1-hour swing highs and lows). IN entry, SL stop, TP target; stops are watched by the desk once a minute. ${studyLine(n.study)}</p>`);
  }
  function renderTape() {
    const st = S(), ms = st.market_screen || {}, acct = st.account || {}, pos = acct.open_positions || [];
    const session = String(ms.market_session || acct.market_session || "").toUpperCase();
    const open = session === "REGULAR" || st.mode === "DEMO";
    const held = Object.fromEntries(pos.map((p) => [String(p.symbol).toUpperCase(), p]));
    const n = night || {}, nightPx = Object.fromEntries((n.prices || []).map((p) => [p.symbol, p]));
    const plans = Object.fromEntries((n.open || []).map((t) => [t.symbol, t])), chartOf = Object.fromEntries((n.charts || []).map((c) => [c.symbol, c]));
    const pill = (p, plan) => `<small><em class="pill ${String(p.side || "long").toLowerCase() === "short" ? "sh" : "lg"}">${esc(String(p.side || "long")).toUpperCase()}</em> @ $${px(p.avg_entry_price || p.entry_price)}</small>${plan ? `<small><span class="dn">SL</span> $${px(plan.stop)} · <span class="up">TP</span> $${px(plan.target)}</small>` : ""}`;
    const right = (price, chg, p) => `<div class="px">$${price}<small class="${cls(chg)}">${num(chg) >= 0 ? "▲" : "▼"} ${sgn(chg)}%</small>${p ? `<b class="${cls(p.unrealized_pl)}">${num(p.unrealized_pl) >= 0 ? "+" : "−"}$${Math.abs(num(p.unrealized_pl)).toFixed(0)}</b>` : ""}</div>`;
    const cryptoRows = (n.prices || []).filter((c) => c.asset === "crypto").map((c) => {
      const p = held[c.symbol.replace("/", "")], ch = chartOf[c.symbol];
      const rows = ch ? (ch.candles || []).map((k) => ({ o: k[1], h: k[2], l: k[3], c: k[4] })) : [];
      return `<div class="en-tick${p ? " held" : ""}"><div><b>${esc(c.symbol.replace("/USD", ""))}</b>${p ? pill(p, plans[c.symbol]) : `<small>watching · live ${ago(c.ts)}</small>`}</div>${candles(rows)}${right(px(c.price), c.change_pct, p)}</div>`;
    }).join("");
    const ticks = (ms.tickers || []).slice();
    ticks.sort((a, b) => (held[b.symbol] ? 1 : 0) - (held[a.symbol] ? 1 : 0));
    for (const p of pos) if (!p.symbol.endsWith("USD") && !ticks.find((t) => t.symbol === p.symbol)) ticks.unshift({ symbol: p.symbol, price: p.current_price, change_pct: 0 });
    const stockRows = ticks.slice(0, 14).map((t) => {
      const p = held[t.symbol], np = open ? null : nightPx[t.symbol];
      const price = np ? np.price : t.price, base = num(t.prev_close) || 0;
      const chg = np && base ? (np.price / base - 1) * 100 : t.change_pct;
      const sub = open ? `vol ${num(t.rvol).toFixed(1)}x normal` : np ? `${esc(np.session)} session · ${ago(np.ts)}` : "last close · not trading now";
      const rows = ((ms.bars || {})[t.symbol] || []).map((b) => ({ o: num(b.open), h: num(b.high), l: num(b.low), c: num(b.close), v: num(b.volume) }));
      return `<div class="en-tick${p ? " held" : ""}${!open && !np ? " asleep" : ""}"><div><b>${esc(t.symbol)}</b>${p ? pill(p, null) : `<small>${sub}</small>`}</div>${candles(rows)}${right(num(price).toFixed(2), chg, p)}</div>`;
    }).join("");
    const rows = open ? stockRows + cryptoRows : cryptoRows + stockRows;
    html($("en-tape"), rows ? `<div class="en-tickhead"><span>ASSET · POSITION</span><span>CANDLES · VOLUME</span><span>LAST · P&amp;L</span></div>` + rows : `<p class="mut" style="padding:0.7em">Waiting for prices.</p>`);
    html($("en-acct"), `${st.mode === "DEMO" ? "demo data" : "paper account"} · ${open ? "stock market open" : `stock market closed${n.enabled ? " · night desk on" : ""}`}`);
    html($("en-tapefoot"), `<span>${pos.length} open · paper fills${n.enabled ? ` · night desk: crypto ${esc(n.crypto || "")} · stocks ${esc(n.stocks || "")}` : ""}</span><span>today <b class="${cls(acct.day_pnl)}">${num(acct.day_pnl) >= 0 ? "+" : ""}${usd(acct.day_pnl)}</b></span>`);
  }
  // ---- left panel tabs: tournament scatter, correlation heatmap, equity (all display only)
  function renderLeft() {
    const pane = $("en-leftpane"), st = S(), acct = st.account || {};
    $("en-tape").hidden = left !== "tape"; pane.hidden = left === "tape";
    html($("en-lefttitle"), { tape: "Watchlist &amp; positions", depth: "Order book depth · BTC", signal: "Signal view · fast and slow trend", wire: "Assets · sized by 24-hour range", matrix: "Strategy tournament · back-test", heat: "Correlation &amp; range · crypto", equity: "Paper equity &amp; allocation" }[left]);
    if (left !== "wire") wireOn = false;
    if (left === "depth") {
      const b = (night && night.book) || {}, bids = b.bids || [], asks = b.asks || [];
      if (!bids.length || !asks.length) { html(pane, `<p class="en-lpnote">No order book right now. Nothing is shown until the real feed answers.</p>`); return; }
      const cum = (rows) => { let t = 0; return rows.map(([p, q]) => { t += q; return [p, q, t]; }); }, B = cum(bids), A = cum(asks), top = Math.max(B[B.length - 1][2], A[A.length - 1][2]) || 1;
      const mid = (bids[0][0] + asks[0][0]) / 2, spread = asks[0][0] - bids[0][0], n = Math.min(11, B.length, A.length), old = Date.now() / 1000 - num(b.ts) > 60;
      const row = (r, side) => `<div class="${side}"><span>${r[1].toFixed(4)}</span><i><u style="width:${(r[2] / top * 100).toFixed(1)}%"></u></i><b>${px(r[0])}</b></div>`;
      html(pane, `<div class="en-mxhead"><span>${esc(b.symbol)} · REAL RESTING ORDERS · ${old ? "STALE" : "LIVE " + ago(b.ts)}</span><b>MID $${px(mid)}</b></div>
        <div class="en-book"><div><h4>BIDS (BUYERS) · SIZE · TOTAL</h4>${B.slice(0, n).map((r) => row(r, "bid")).join("")}</div><div><h4>ASKS (SELLERS)</h4>${A.slice(0, n).map((r) => row(r, "ask")).join("")}</div></div>
        <p class="en-lpnote">Gap between best buyer and best seller: $${px(spread)} (${(spread / mid * 100).toFixed(3)}%). Bars show the running total of size at each price.</p>`);
    } else if (left === "signal") {
      const ch = ((night && night.charts) || []).find((c) => c.trade) || ((night && night.charts) || [])[0];
      const cl = ch ? (ch.candles || []).map((k) => k[4]) : [];
      if (cl.length < 30) { html(pane, `<p class="en-lpnote">Waiting for enough live 1-minute prices.</p>`); return; }
      const ma = (n) => cl.map((_, i) => (i < n - 1 ? null : cl.slice(i - n + 1, i + 1).reduce((a, v) => a + v, 0) / n)), F = ma(9), Sl = ma(21);
      const from = 21, v = cl.slice(from), lo = Math.min(...v), hi = Math.max(...v), W = 400, H = 120, X = (i) => (i - from) / (cl.length - 1 - from) * (W - 8) + 4, Y = (p) => H - 6 - (p - lo) / ((hi - lo) || 1) * (H - 12);
      const line = (arr) => arr.map((p, i) => (i < from || p == null ? "" : `${X(i).toFixed(1)},${Y(p).toFixed(1)}`)).filter(Boolean).join(" ");
      let marks = "", ups = 0, downs = 0;
      for (let i = from + 1; i < cl.length; i++) { const a = F[i - 1] - Sl[i - 1], b2 = F[i] - Sl[i]; if (a <= 0 && b2 > 0) { ups++; marks += `<path d="M${X(i)} ${Y(F[i]) + 9}l-4 7h8z" fill="#3ddc84"/>`; } else if (a >= 0 && b2 < 0) { downs++; marks += `<path d="M${X(i)} ${Y(F[i]) - 9}l-4 -7h8z" fill="#E5383B"/>`; } }
      const above = F[cl.length - 1] > Sl[cl.length - 1];
      html(pane, `<div class="en-mxhead"><span>${esc(ch.symbol)} · LAST ${cl.length - from} MINUTES · LIVE</span><b>${above ? "FAST ABOVE SLOW" : "FAST BELOW SLOW"}</b></div>
        <svg class="en-fit en-fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="Price with fast and slow averages and their crossovers"><polyline points="${line(cl)}" fill="none" stroke="#6f6a4c" stroke-width="1"/><polyline points="${line(Sl)}" fill="none" stroke="#C9A24B" stroke-width="1.4" stroke-dasharray="4 3"/><polyline points="${line(F)}" fill="none" stroke="#F5B83D" stroke-width="1.8"/>${marks}</svg>
        <p class="en-lpnote"><b style="color:#F5B83D">━ fast (9 min)</b> · <b style="color:#C9A24B">┅ slow (21 min)</b> · grey = price · ▲ ${ups} crossed up · ▼ ${downs} crossed down. For watching only: no desk trades on these crossovers.</p>`);
    } else if (left === "wire") {
      if (!pane.querySelector("canvas")) html(pane, `<canvas class="en-wire" id="en-wire" aria-label="Rotating shape: one corner per coin, bigger means it moved more in 24 hours" role="img"></canvas><p class="en-lpnote">One corner per coin. Bigger dot = bigger move over the last 24 hours. Lines join coins that move together (0.85 or more).</p>`);
      wireOn = true;
    } else if (left === "matrix") {
      const cs = cands(), real = cs.filter((c) => c.train.trades >= 20), pass = cs.filter((c) => c.status !== "killed");
      const tot = (b) => num(b.expectancy_r) * num(b.trades), W = 400, H = 66, xs = [6, 6 + (W - 40) * 0.6, 6 + (W - 40) * 0.85, W - 34];
      const path = (c) => { const a = tot(c.train), b = a + tot(c.check); return [0, a, b, b + tot(c.sealed)]; };
      const ends = real.map((c) => Math.abs(path(c)[1])).sort((a, b) => a - b), P = Math.max(1, ends[Math.floor(ends.length * 0.92)] || 1);
      const Y = (v) => H / 2 - Math.max(-1, Math.min(1, v / (P * 1.6))) * (H / 2 - 6);
      const dead = real.filter((c) => c.status === "killed").slice(0, 140).map((c) => {
        const pt = path(c), stop = /check/.test(c.reason) ? 2 : 1, d = pt.slice(0, stop + 1).map((v, i) => `${xs[i].toFixed(1)},${Y(v).toFixed(1)}`).join(" "), ex = xs[stop], ey = Y(pt[stop]);
        return `<polyline points="${d}" fill="none" stroke="#E5383B" stroke-width="0.7" opacity="0.5"/><path d="M${ex - 2.2} ${ey - 2.2}l4.4 4.4m0 -4.4l-4.4 4.4" stroke="#E5383B" stroke-width="0.9"/>`;
      }).join("");
      const alive = pass.map((c, i) => { const pt = path(c), d = pt.map((v, k) => `${xs[k].toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
        return `<polyline points="${d}" fill="none" stroke="#F5B83D" stroke-width="${c.status === "locked" ? 1.8 : 1.1}"/><circle cx="${xs[3]}" cy="${Y(pt[3]).toFixed(1)}" r="2.4" fill="#fff"/>${c.status === "locked" ? `<rect x="${xs[3] + 5}" y="${(Y(pt[3]) - 5).toFixed(1)}" width="17" height="10" rx="1.5" fill="#F5B83D"/><text x="${xs[3] + 13.5}" y="${(Y(pt[3]) + 3).toFixed(1)}" text-anchor="middle" fill="#111">${String(c.slot || i + 1).padStart(2, "0")}</text>` : ""}`; }).join("");
      const mean = (list, f) => (list.length ? list.reduce((a, c) => a + f(c), 0) / list.length : 0), cl01 = (v) => Math.max(0.06, Math.min(1, v));
      const AX = [["TRAIN", (c) => (c.train.expectancy_r + 0.2) / 0.4], ["WIN %", (c) => c.check.win_rate / 70], ["FEES OK", (c) => num(c.check.profit_factor) / 2], ["SEALED", (c) => (c.sealed.expectancy_r + 0.2) / 0.4], ["CHECK", (c) => (c.check.expectancy_r + 0.2) / 0.4], ["TRADES", (c) => Math.log10(Math.max(1, c.check.trades)) / 3.5]];
      const RC = [78, 35], RR = 25, ang = (i) => -Math.PI / 2 + i * Math.PI / 3, poly = (list, k) => AX.map(([, f], i) => { const v = (k == null ? 1 : k) * (list ? cl01(mean(list, f)) : 1); return `${(RC[0] + Math.cos(ang(i)) * RR * v).toFixed(1)},${(RC[1] + Math.sin(ang(i)) * RR * v).toFixed(1)}`; }).join(" ");
      const killed = real.filter((c) => c.status === "killed");
      const radar = `<svg class="en-fit" viewBox="0 0 156 70" role="img" aria-label="Average scores of kept rules against killed rules"><polygon points="${poly(null)}" fill="none" stroke="#3a3410"/><polygon points="${poly(null, 0.5)}" fill="none" stroke="#2a2610"/>${killed.length ? `<polygon points="${poly(killed)}" fill="rgba(229,56,59,0.16)" stroke="#E5383B" stroke-width="1"/>` : ""}${pass.length ? `<polygon points="${poly(pass)}" fill="rgba(245,184,61,0.2)" stroke="#F5B83D" stroke-width="1.3"/>` : ""}${AX.map(([k], i) => `<text x="${(RC[0] + Math.cos(ang(i)) * (RR + 5)).toFixed(1)}" y="${(RC[1] + Math.sin(ang(i)) * (RR + 6) + 2).toFixed(1)}" text-anchor="${Math.abs(Math.cos(ang(i))) < 0.2 ? "middle" : Math.cos(ang(i)) > 0 ? "start" : "end"}" fill="#8f8a68">${k}</text>`).join("")}</svg>`;
      const SW = 156, SH = 70, cl = (v) => Math.max(-0.4, Math.min(0.4, num(v))), SX = (v) => 6 + (cl(v) + 0.4) / 0.8 * (SW - 12), SY = (v) => SH - 6 - (cl(v) + 0.4) / 0.8 * (SH - 12);
      const dots = real.slice().sort((a, b) => (a.status === "killed" ? -1 : 1) - (b.status === "killed" ? -1 : 1)).map((c) => `<circle cx="${SX(c.train.expectancy_r).toFixed(1)}" cy="${SY(c.check.expectancy_r).toFixed(1)}" r="${c.status === "killed" ? 1.5 : 2.6}" fill="${c.status === "killed" ? "#E5383B" : "#F5B83D"}" opacity="${c.status === "killed" ? 0.7 : 1}"><title>#${c.id} ${esc(c.name)}: train ${sgn(c.train.expectancy_r)}R, check ${sgn(c.check.expectancy_r)}R</title></circle>`).join("");
      const scatter = `<svg class="en-fit" viewBox="0 0 ${SW} ${SH}" role="img" aria-label="Every rule: training result against check result"><rect x="${SX(0)}" y="6" width="${SW - 6 - SX(0)}" height="${SY(0) - 6}" fill="rgba(245,184,61,0.08)"/><line x1="${SX(0)}" y1="4" x2="${SX(0)}" y2="${SH - 4}" stroke="#E5383B" stroke-width="0.8"/><line x1="4" y1="${SY(0)}" x2="${SW - 4}" y2="${SY(0)}" stroke="#3a3410"/>${dots}<text x="${SW - 6}" y="13" text-anchor="end" fill="#F5B83D">PASS ${pass.length}</text><text x="7" y="${SH - 7}" fill="#E5383B">FAIL ${cs.length - pass.length}</text></svg>`;
      const kills = Object.entries((data && data.kill_reasons) || {}).sort((a, b) => b[1] - a[1]).slice(0, 3);
      html(pane, cs.length ? `<div class="en-mxhead"><span>${cs.length} RULES · ${real.length} WITH ENOUGH TRADES · FEES ON</span><b>${pass.length} CONFIRMED</b></div>
        <svg class="en-fit en-fan" viewBox="0 0 ${W} ${H}" role="img" aria-label="Running profit of every tested rule through the training, check and sealed periods"><line x1="6" y1="${H / 2}" x2="${W - 34}" y2="${H / 2}" stroke="#3a3410" stroke-dasharray="2 3"/>${dead}<line x1="${xs[1]}" y1="3" x2="${xs[1]}" y2="${H - 3}" stroke="#E5383B" stroke-width="1"/><rect x="${xs[1] + 2}" y="${H - 13}" width="40" height="10" fill="#E5383B"/><text x="${xs[1] + 22}" y="${H - 5}" text-anchor="middle" fill="#fff">GATE CUT</text><line x1="${xs[2]}" y1="3" x2="${xs[2]}" y2="${H - 3}" stroke="#6f6a4c" stroke-dasharray="2 2"/><text x="8" y="10" fill="#8f8a68">TRAINING</text><text x="${xs[1] + 4}" y="10" fill="#8f8a68">CHECK</text><text x="${xs[2] + 4}" y="10" fill="#8f8a68">SEALED</text>${alive}</svg>
        <div class="en-mxrow"><div><h4>KEPT (YELLOW) VS KILLED (PINK)</h4>${radar}</div><div><h4>PASS / FAIL · TRAIN → vs CHECK ↑</h4>${scatter}</div></div>
        <p class="en-lpnote"><b class="dn">KILLS:</b> ${kills.map(([k, n]) => `${esc(k.split(" (")[0])} <b>×${n}</b>`).join(" · ")}</p>`
        : `<p class="en-lpnote">The rule search has not finished yet. It re-runs after every deploy (about 5 minutes).</p>`);
    } else if (left === "heat") {
      const c = (night && night.corr) || {}, names = c.symbols || [], m = c.matrix || [], short = (s) => esc(String(s).replace("/USD", ""));
      const tone = (v) => v == null ? "#1a180b" : v >= 0.6 ? `rgba(245,184,61,${(0.25 + (v - 0.6) * 1.8).toFixed(2)})` : `rgba(229,56,59,${(0.25 + (0.6 - Math.max(v, -0.2)) * 0.9).toFixed(2)})`;
      let best = null;
      m.forEach((row, i) => row.forEach((v, j) => { if (j > i && v != null && (!best || v > best.v)) best = { v, a: names[i], b: names[j] }; }));
      html(pane, names.length ? `<p class="en-lpnote">How closely the coins moved together over the last ${num(c.hours)} hours (1.00 = identical). Coins that move together are one bet, not several.</p>
        <div class="en-heat" style="grid-template-columns:3em repeat(${names.length},minmax(0,1fr))"><span></span>${names.map((s) => `<b>${short(s)}</b>`).join("")}${m.map((row, i) => `<b>${short(names[i])}</b>` + row.map((v) => `<i style="background:${tone(v)}">${v == null ? "–" : v.toFixed(2)}</i>`).join("")).join("")}</div>
        <div class="en-bars"><h4>LAST 24 HOURS: LOW → HIGH, MARK = NOW</h4>${(c.ranges || []).map((r) => { const span = Math.max(1e-9, r.high - r.low), at = Math.max(0, Math.min(100, (r.last - r.low) / span * 100)); return `<div><span>${short(r.symbol)}</span><i class="rng"><u style="width:100%"></u><em style="left:${at}%"></em></i><b class="${cls(r.change_pct)}">${sgn(r.change_pct)}%</b></div>`; }).join("")}</div>
        ${best ? `<p class="en-lpnote y">${short(best.a)} + ${short(best.b)} move together (${best.v.toFixed(2)}): holding both is close to one position, twice the size.</p>` : ""}`
        : `<p class="en-lpnote">Waiting for the night desk's hourly crypto prices.</p>`);
    } else if (left === "equity") {
      const hist = (st.equity_history || []).map((p) => num(p.equity)).filter((v) => v > 0), eq = num(acct.equity), start = num(st.starting_equity) || eq;
      const lo = Math.min(...hist, start), hi = Math.max(...hist, start), W = 400, H = 120, Y = (v) => H - 6 - (v - lo) / Math.max(1e-9, hi - lo) * (H - 14);
      const pts = hist.map((v, i) => `${(i / Math.max(1, hist.length - 1) * W).toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
      const pos = acct.open_positions || [], val = (p) => Math.abs(num(p.qty) * num(p.current_price)), cash = Math.max(0, eq - pos.reduce((a, p) => a + val(p), 0));
      const parts = pos.map((p) => ({ k: `${String(p.side || "long").toUpperCase()} ${p.symbol}`, v: val(p), pl: num(p.unrealized_pl) })).sort((a, b) => b.v - a.v).concat([{ k: "CASH (not in a trade)", v: cash, pl: null }]);
      html(pane, `<div class="en-eq"><b class="${cls(eq - start)}">${eq - start >= 0 ? "+" : "−"}${usd(Math.abs(eq - start))}</b><small>since the $${Math.round(start).toLocaleString("en-US")} start · today <span class="${cls(acct.day_pnl)}">${num(acct.day_pnl) >= 0 ? "+" : ""}${usd(acct.day_pnl)}</span> · account $${eq.toLocaleString("en-US", { maximumFractionDigits: 0 })}</small></div>
        ${hist.length > 1 ? `<svg class="en-eqsvg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Account value since the last restart"><line x1="0" y1="${Y(start)}" x2="${W}" y2="${Y(start)}" stroke="#8f8a68" stroke-dasharray="3 4"/><polygon points="0,${H} ${pts} ${W},${H}" fill="rgba(245,184,61,0.10)"/><polyline points="${pts}" fill="none" stroke="#F5B83D" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg><p class="en-lpnote">Account value since the last restart. Dashed line = the starting $${Math.round(start).toLocaleString("en-US")}.</p>` : `<p class="en-lpnote">The account-value line appears after a few minutes of readings.</p>`}
        <div class="en-bars"><h4>WHERE THE MONEY IS</h4>${parts.map((p) => `<div><span>${esc(p.k)}</span><i><u style="width:${eq > 0 ? Math.min(100, p.v / eq * 100) : 0}%"></u></i><b>${eq > 0 ? (p.v / eq * 100).toFixed(p.v / eq < 0.1 ? 1 : 0) : 0}%${p.pl == null ? "" : ` <span class="${cls(p.pl)}">${sgn(p.pl, 0)}$</span>`}</b></div>`).join("")}</div>`);
    }
  }
  // rotate the left views every 4 seconds; pause while the mouse is over the panel
  const LEFT = ["equity", "tape", "depth", "signal", "wire", "heat", "matrix"];
  let hoverLeft = false, wireOn = false, pulses = {}, coreFlash = 0;
  function setLeft(k) { left = k; root.querySelectorAll("#en-left button").forEach((b) => b.classList.toggle("on", b.dataset.l === k)); renderLeft(); }
  setInterval(() => { if (hoverLeft || document.hidden || !document.body.classList.contains("engine-on") || document.body.classList.contains("reduced-motion")) return; setLeft(LEFT[(LEFT.indexOf(left) + 1) % LEFT.length]); }, 4000);
  function pulsePrices(was, now) {                            // a coin's node pulses when its real price changes
    const old = Object.fromEntries(((was && was.prices) || []).map((p) => [p.symbol, p.price]));
    for (const p of (now && now.prices) || []) if (p.asset === "crypto" && old[p.symbol] != null && old[p.symbol] !== p.price) pulses[p.symbol] = performance.now();
  }
  const volNow = () => { const r = ((night && night.corr) || {}).ranges || []; return r.length ? r.reduce((a, x) => a + (x.high - x.low) / (x.last || 1), 0) / r.length : 0; };
  function drawWire(now) {
    const cv = $("en-wire"); if (!cv) return;
    const box = cv.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1), w = box.width, h = box.height;
    if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    const c = (night && night.corr) || {}, rs = c.ranges || [], names = c.symbols || [], m = c.matrix || [];
    if (!rs.length) { g.fillStyle = "#8f8a68"; g.font = "12px ui-monospace, Menlo, monospace"; g.fillText("Waiting for hourly crypto prices.", 10, 20); return; }
    const V = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], a = now / 2600, b = 0.45, R = Math.min(w * 0.3, h * 0.38);
    const P = rs.map((r, i) => { const [x, y, z] = V[i % 6], x1 = x * Math.cos(a) + z * Math.sin(a), z1 = -x * Math.sin(a) + z * Math.cos(a), y1 = y * Math.cos(b) - z1 * Math.sin(b), z2 = y * Math.sin(b) + z1 * Math.cos(b); return { x: w / 2 + x1 * R, y: h / 2 - y1 * R, z: z2, r }; });
    for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) { const ia = names.indexOf(P[i].r.symbol), ib = names.indexOf(P[j].r.symbol), v = ia >= 0 && ib >= 0 ? (m[ia] || [])[ib] : null, tight = v != null && v >= 0.85;
      g.strokeStyle = tight ? "rgba(245,184,61,0.85)" : "rgba(201,162,75,0.22)"; g.lineWidth = tight ? 1.4 : 1; g.beginPath(); g.moveTo(P[i].x, P[i].y); g.lineTo(P[j].x, P[j].y); g.stroke(); }
    const maxV = Math.max(...rs.map((r) => (r.high - r.low) / (r.last || 1))) || 1;
    P.slice().sort((p, q) => p.z - q.z).forEach((p) => { const vol = (p.r.high - p.r.low) / (p.r.last || 1), rad = 4 + vol / maxV * 11 * (0.8 + (p.z + 1) * 0.15);
      g.fillStyle = "#0A0A0A"; g.strokeStyle = "#F5B83D"; g.lineWidth = 2; g.beginPath(); g.arc(p.x, p.y, rad, 0, Math.PI * 2); g.fill(); g.stroke(); g.fillStyle = "rgba(245,184,61,0.35)"; g.fill();
      g.fillStyle = "#F3EBDD"; g.font = "700 11px ui-monospace, Menlo, monospace"; g.fillText(`${p.r.symbol.replace("/USD", "")} ${(vol * 100).toFixed(1)}%`, p.x + rad + 5, p.y + 4); });
  }
  function renderDD() {
    const acct = S().account || {}, gate = num((night && night.max_daily_loss_pct)) || 3, dd = Math.min(0, num(acct.day_pnl_pct)), used = Math.min(100, Math.abs(dd) / gate * 100);
    html($("en-dd"), `<div><span>TODAY'S LOSS: <b class="${dd < 0 ? "dn" : "up"}">${dd.toFixed(2)}%</b></span><span class="dn">MAX −${gate.toFixed(1)}% HARD STOP · ONLY YOU CAN CHANGE IT</span></div><i><u style="width:${used}%;background:${used > 66 ? "#E5383B" : "#F5B83D"}"></u><em style="left:50%"></em></i><div class="s"><span>0%</span><span>half way</span><span>all trading halts</span></div>`);
  }
  const TAG = { order: "TX", decision: "CALL", error: "ERR", research: "TEST", think: "" };
  function renderLiveLog() {
    const items = feed.slice(-90).reverse();
    html($("en-log"), items.map((i) => `<div class="en-row lv ${esc(i.kind)}" style="--c:${WHO[i.actor] || "#aaa"}"><span class="id">${clock(i.ts)}</span><span class="nm"><b>${esc(TAG[i.kind] || "")}</b> ${esc(i.name)}</span><span class="tag"></span><span class="why">${esc(i.text)}</span></div>`).join("")
      || `<p class="mut" style="padding:0.7em">Waiting for the first line. Every scan, plan, risk check, decision and order shows up here.</p>`);
    html($("en-logfoot"), `<span>${items.length} newest lines · New York time</span><span>full reasoning: Live feed tab →</span>`);
  }
  function renderLog() {
    renderDD();
    if (filter === "live") return renderLiveLog();
    const order = { locked: 0, kept: 1, killed: 2 };
    let list = cands().slice().sort((a, b) => (order[a.status] - order[b.status]) || (a.id - b.id));
    if (filter === "kept") list = list.filter((c) => c.status !== "killed");
    if (filter === "killed") list = list.filter((c) => c.status === "killed");
    const rows = list.map((c) => `<button type="button" class="en-row ${c.status}${selected === c.id ? " sel" : ""}" data-id="${c.id}">
      <span class="id">#${String(c.id).padStart(3, "0")}</span><span class="nm">${esc(c.name)} · ${esc(c.label)}</span><span class="tag">${c.status.toUpperCase()}</span>
      <span class="why">${esc(c.reason)} · train ${sgn(c.train.expectancy_r)}R (${c.train.trades}) · check ${sgn(c.check.expectancy_r)}R (${c.check.trades})</span></button>`).join("");
    let empty = "The mutator has not run yet. It starts by itself on the paper desk after the history study.";
    if (data && data.study && data.study.status === "running") empty = `History study running: ${(data.study.symbols || []).length} of ${num(data.study.symbols_total)} stocks replayed. The mutator runs right after.`;
    const orders = filter === "killed" ? [] : ((data && data.orders) || []).slice(0, 12).map((o) => `<div class="en-row tx ${esc(o.status)}">
      <span class="id">${esc(String(o.ts).slice(11, 16))}</span><span class="nm">TX · ${esc(o.side.toUpperCase())} ${esc(o.symbol)} ×${num(o.qty)} @ $${num(o.entry).toFixed(2)}</span><span class="tag">${esc(o.status.toUpperCase())}</span>
      <span class="why">${num(o.candidate_id) ? `survivor #${num(o.candidate_id)} ` : ""}${esc(o.name)} · stop $${num(o.stop).toFixed(2)} · target $${num(o.target).toFixed(2)}${o.note && (o.status !== "placed" || !num(o.candidate_id)) ? ` · ${esc(o.note)}` : ""}</span></div>`).join("");
    html($("en-log"), (orders + rows) || `<p class="mut" style="padding:0.7em">${empty}</p>`);
    const top = Object.entries((data && data.kill_reasons) || {}).sort((a, b) => b[1] - a[1])[0];
    html($("en-logfoot"), `<span>${list.length} shown · paper orders <b class="${data && data.engine_trading ? "up" : "mut"}">${data && data.engine_trading ? "ON" : "OFF"}</b></span><span>${top ? `top kill reason: <b>${esc(top[0].split(" (")[0])}</b> ×${top[1]}` : ""}</span>`);
  }
  function card(c, pos, i) {
    if (!c) return `<div class="en-card ${pos} empty"><h3><i>${String(i).padStart(2, "0")}</i><span>Slot open</span></h3><p>Nothing has earned this slot. A variation must make money in training and again in the check period.</p></div>`;
    const cell = (k, b) => `<div><dt>${k}</dt><dd class="${cls(b.expectancy_r)}">${sgn(b.expectancy_r)}R<small>${b.trades.toLocaleString("en-US")} trades</small><small>${Math.round(b.win_rate)}% won</small></dd></div>`;
    const ok = sealedOk(c), few = c.sealed.trades < 20, isL = c.status === "locked";
    const verdict = !isL
      ? `<div class="verdict ${c.status === "killed" ? "dn" : "up"}">${c.status.toUpperCase()}: ${esc(c.reason)}</div>`
      : `<div class="verdict ${ok ? "up" : few ? "warn" : "dn"}">${ok ? "✓ Held up on the sealed months" : few ? "? Too few sealed trades to judge" : "✗ Lost on the sealed months: likely luck"}</div>`;
    return `<div class="en-card ${pos}"><h3><i>${isL ? String(i).padStart(2, "0") : "#"}</i><span>${esc(c.name)} #${String(c.id).padStart(3, "0")}</span></h3><p>${esc(c.label)}</p>
      <dl>${cell("TRAIN", c.train)}${cell("CHECK", c.check)}${cell("SEALED", c.sealed)}</dl>
      ${verdict}</div>`;
  }
  const HUBS = ["aiden", "cray", "alex", "aj", "tim", "elijah", "momentum", "dip", "night"];
  let anchors = [];
  function renderCards() {
    const st = S(), sel = cands().find((c) => c.id === selected);
    const recent = HUBS.filter((k) => feedLatest[k]).sort((a, b) => (feedLatest[b].ts < feedLatest[a].ts ? -1 : 1));
    const order = (focus && recent.includes(focus.k) ? [focus.k] : []).concat(recent.filter((k) => !focus || k !== focus.k)).concat(HUBS.filter((k) => !recent.includes(k)));
    const who = (k, pos) => { const a = feedActors[k] || {}, last = feedLatest[k], on = focus && focus.k === k;
      return `<div class="en-card ${pos} who${on ? " live" : ""}" data-hub="${k}"><h3><i>${String(HUBS.indexOf(k) + 1).padStart(2, "0")}</i><span>${esc(a.name || k)}</span><em>${on ? "WORKING" : last ? since(last.ts) : "quiet"}</em></h3><p>${last ? esc(last.text) : "Nothing yet since the last restart."}</p></div>`; };
    const gate = `<div class="en-card c4 gate"><h3><i>!</i><span>Hard-code risk gate</span><em class="dn">−${num((night && night.max_daily_loss_pct) || 3).toFixed(0)}% CUT</em></h3><p>Kill switch ${st.kill_switch ? "TRIPPED" : "armed"} · max 1% at risk per trade · paper money. No bot can change this.</p></div>`;
    html($("en-cards"), who(order[0], "c1") + who(order[1], "c2") + (sel ? card(sel, "c3", sel.id).replace("en-card c3", "en-card c3 inspect") : who(order[2], "c3")) + gate);
    const base = canvas.getBoundingClientRect();
    anchors = [...root.querySelectorAll("#en-cards .en-card")].map((n) => { const r = n.getBoundingClientRect(), top = r.top - base.top < base.height / 2;
      return { k: n.dataset.hub || (n.classList.contains("gate") ? "gate" : ""), x: r.left - base.left + r.width * (n.classList.contains("c1") || n.classList.contains("c3") ? 0.78 : 0.22), y: top ? r.bottom - base.top : r.top - base.top }; });
  }
  // ---- live feed: every line the bots and desks write, newest first (display only)
  const WHO = { aiden: "#e8b923", cray: "#ff6b76", alex: "#b98cf0", aj: "#6aa8ff", tim: "#3ddc84", elijah: "#ff9d4d", momentum: "#F5B83D", dip: "#7fe3d0", night: "#9aa7ff", engine: "#F5B83D", research: "#b9b38a", system: "#8a8566" };
  const BOTS = ["aiden", "cray", "alex", "aj", "tim", "elijah"], DESKS = ["momentum", "dip", "night", "engine", "research"];
  let feed = [], feedLast = 0, feedLatest = {}, feedActors = {}, feedKind = "all", feedBusy = false, feedDrawn = -1;
  async function loadFeed() {
    if (feedBusy || document.hidden) return;
    feedBusy = true;
    try {
      const r = await fetch("/api/activity?after=" + feedLast, { cache: "no-store" });
      if (r.ok) {
        const j = await r.json();
        if (num(j.last) < feedLast) { feed = []; feedLast = 0; }           // the desk restarted: start the feed again
        else { const fresh = (j.items || []).filter((i) => HUBS.includes(i.actor)); (feedLast ? fresh : fresh.slice(-1)).forEach((i) => { if (!queue.length || queue[queue.length - 1].k !== i.actor) queue.push({ k: i.actor, text: i.text }); }); queue = queue.slice(-5);
          if (feedLast && (j.items || []).some((i) => i.kind === "order" || i.kind === "error" || /BLOCKED|REJECTED|kill switch/i.test(i.text))) coreFlash = performance.now() + 2200;
          feed = feed.concat(j.items || []).slice(-400); feedLast = num(j.last); feedLatest = j.latest || {}; feedActors = j.actors || {}; }
        renderFeed(false); if (filter === "live") renderLog();
      }
    } catch (e) { /* keep last good */ }
    feedBusy = false;
  }
  const clock = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleTimeString("en-US", { hour12: false, timeZone: "America/New_York" }); };
  const since = (iso) => { const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000); return s < 90 ? `${Math.round(s)}s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)}h ago`; };
  function renderFeed(force) {
    const node = $("en-feed");
    node.hidden = view !== "feed";
    if (view !== "feed") return;
    const st = S(), agents = st.agents || {}, busyState = { aiden: agents.volume_scanner, cray: agents.news_catalyst, aj: agents.tactician, elijah: agents.skeptic };
    html($("en-now"), `<h3>RIGHT NOW</h3>` + BOTS.concat(["momentum", "dip", "night"]).map((k) => {
      const a = feedActors[k] || {}, last = feedLatest[k], stt = String((busyState[k] || {}).state || "").toUpperCase();
      const fresh = last && Date.now() - new Date(last.ts).getTime() < 120000, on = (stt && stt !== "IDLE") || fresh;
      return `<div class="en-who${on ? " on" : ""}" style="--c:${WHO[k]}"><div><b>${esc(a.name || k)}</b><small>${esc(a.role || "")}</small><i>${stt && stt !== "IDLE" ? esc(stt) : fresh ? "ACTIVE" : "QUIET"}</i></div><p>${last ? esc(last.text) : "Nothing yet since the last restart."}</p><time>${last ? since(last.ts) : ""}</time></div>`;
    }).join(""));
    if (!force && feedDrawn === feedLast + ":" + feedKind) return;         // nothing new: leave the list (and your scroll) alone
    feedDrawn = feedLast + ":" + feedKind;
    const want = (i) => feedKind === "all" || (feedKind === "bots" && BOTS.includes(i.actor)) || (feedKind === "desks" && DESKS.includes(i.actor)) || (feedKind === "orders" && i.kind === "order");
    const list = feed.filter(want).slice(-160).reverse();
    const box = $("en-feedlist"), keep = box.scrollTop;
    html(box, list.map((i) => `<div class="en-fi ${esc(i.kind)}" style="--c:${WHO[i.actor] || "#aaa"}"><time>${clock(i.ts)}</time><b>${esc(i.name)}<small>${esc(i.role)}</small></b><p>${esc(i.text)}</p></div>`).join("")
      || `<p class="mut" style="padding:1em">${feed.length ? "Nothing of this kind yet." : "Waiting for the first line. Bots write here every time they scan, read, plan, check risk, decide or place an order."}</p>`);
    box.scrollTop = keep;
    html($("en-feedcount"), `${list.length} line${list.length === 1 ? "" : "s"} · newest first · New York time`);
  }
  // ---- desk status strip: what each desk is doing and when it can next trade (display only)
  function nyNow() { return new Date(new Date().toLocaleString("en-US", { timeZone: "America/New_York" })); }
  function nextAt(times) {
    // times: minutes of the New York day; returns [label, minutes until] for the next weekday slot
    const now = nyNow(), cur = now.getHours() * 60 + now.getMinutes();
    for (let add = 0; add < 8; add++) {
      const day = new Date(now.getTime() + add * 86400000), dow = day.getDay();
      if (dow === 0 || dow === 6) continue;
      const t = times.find((m) => add > 0 || m > cur);
      if (t == null) continue;
      const mins = add * 1440 + t - cur, h = Math.floor(t / 60), label = `${((h + 11) % 12) + 1}:${String(t % 60).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
      return [add === 0 ? label : add === 1 ? "tomorrow " + label : day.toLocaleDateString("en-US", { weekday: "short" }) + " " + label, mins];
    }
    return ["", 0];
  }
  const inMins = (m) => (m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${Math.floor(m / 1440)}d ${Math.floor((m % 1440) / 60)}h`);
  function renderDesks() {
    const st = S(), d = dip || {}, k = d.momentum_desk || {}, n = night || {}, now = nyNow(), cur = now.getHours() * 60 + now.getMinutes();
    const weekday = now.getDay() > 0 && now.getDay() < 6, open = weekday && cur >= 570 && cur < 960;
    const demo = st.mode === "DEMO";
    const chip = (name, state, cls2, line) => `<div class="en-desk ${cls2}"><small>${name}<i>${state}</i></small><b>${line}</b></div>`;
    const halfHours = []; for (let m = 600; m <= 930; m += 30) halfHours.push(m);
    const [mAt, mIn] = nextAt(halfHours), [dAt, dIn] = nextAt([951]), [oAt, oIn] = nextAt([570]);
    const signals = (d.table || []).filter((r) => r.state === "buy signal").length;
    const mom = !k.enabled ? chip("MOMENTUM · QQQ", "OFF", "off", demo ? "paper account only" : "loading")
      : num(k.side) ? chip("MOMENTUM · QQQ", num(k.side) > 0 ? "LONG" : "SHORT", "live", `in a trade from $${num(k.entry).toFixed(2)} · next check ${mAt}`)
      : chip("MOMENTUM · QQQ", k.allowed ? "READY" : "WAITING", k.allowed ? "ready" : "off", k.allowed ? `flat · next check ${mAt} (in ${inMins(mIn)})` : "3-year test still running");
    const dp = !d.enabled ? chip("DIP DESK · 45 FUNDS", "OFF", "off", demo ? "paper account only" : "loading")
      : chip("DIP DESK · 45 FUNDS", (d.open || []).length ? `HOLDING ${(d.open || []).length}` : "READY", (d.open || []).length ? "live" : "ready", `${signals} buy signal${signals === 1 ? "" : "s"} now · trades ${dAt} (in ${inMins(dIn)})`);
    const nopen = (n.open || []).length;
    const nt = !n.enabled ? chip("NIGHT DESK · CRYPTO", "OFF", "off", demo ? "paper account only" : "loading")
      : chip("NIGHT DESK · CRYPTO", nopen ? `HOLDING ${nopen}` : "PAUSED", nopen ? "live" : "off", n.entries_enabled ? "trading 24/7" : `no new trades: no rule passed its test${nopen ? " · stops watched" : ""}`);
    const bots = chip("DAY BOTS + ENGINE", open ? "OPEN" : "CLOSED", open ? "live" : "off", open ? "stock market open: scanning" : `stock market opens ${oAt} (in ${inMins(oIn)})`);
    html($("en-desks"), mom + dp + nt + bots);
  }
  function renderTop() {
    renderDesks();
    const d = data || {}, st = S(), acct = st.account || {}, L = locked(), study = d.study || {};
    const pass = L.filter(sealedOk).length;
    const stale = st.mode !== "DEMO" && (!nightAt || Date.now() - nightAt > 20000), gate = num((night && night.max_daily_loss_pct)) || 3, used = Math.abs(Math.min(0, num(acct.day_pnl_pct))) / gate;
    const lastCall = feed.slice().reverse().find((i) => i.kind === "order" || i.kind === "decision"), sigOn = lastCall && Date.now() - new Date(lastCall.ts).getTime() < 600000;
    html($("en-sub"), `<em class="pl">MODE <b>${st.mode === "DEMO" ? "DEMO" : "PAPER"}</b></em><em class="pl ${stale ? "bad" : "ok"}">FEED <b>${st.mode === "DEMO" ? "DEMO" : stale ? "STALE" : "LIVE"}</b></em><em class="pl${sigOn ? " hot" : ""}">SIGNAL <b>${sigOn ? esc(lastCall.name).toUpperCase() : "NONE"}</b></em><em class="pl ${st.kill_switch || used >= 1 ? "bad" : used > 0.5 ? "hot" : "ok"}">RISK <b>${st.kill_switch ? "HALTED" : used >= 1 ? "LIMIT HIT" : used > 0.5 ? "HALF USED" : "OK"}</b></em>`);
    html($("en-stats"), `
      <div class="en-stat"><small>OPEN POSITIONS</small><b>${(acct.open_positions || []).length}</b></div>
      <div class="en-stat"><small>DRAWDOWN TODAY</small><b class="${num(acct.day_pnl_pct) < 0 ? "dn" : ""}">${Math.min(0, num(acct.day_pnl_pct)).toFixed(2)}%</b></div>
      <div class="en-stat"><small>RULES TESTED</small><b>${num(d.tested)}</b></div>
      <div class="en-stat"><small>SURVIVORS</small><b>${L.length}<span> / 7</span></b></div>
      <div class="en-stat"><small>HELD UP ON SEALED DATA</small><b class="${L.length ? (pass ? "up" : "dn") : ""}">${pass}<span> / ${L.length}</span></b></div>
      <div class="en-stat"><small>PAPER P&amp;L TODAY</small><b class="${cls(acct.day_pnl)}">${num(acct.day_pnl) >= 0 ? "+" : ""}${usd(acct.day_pnl)}</b></div>`);
    const slots = [];
    for (let i = 0; i < 7; i++) {
      const c = L[i];
      slots.push(c
        ? `<button type="button" class="en-slot locked${sealedOk(c) ? "" : " fail"}" data-id="${c.id}" title="${esc(c.label)}"><small><span>${String(i + 1).padStart(2, "0")}</span><span>${sealedOk(c) ? "LOCKED ✓" : c.sealed.trades < 20 ? "LOCKED · SEALED ?" : "LOCKED · SEALED ✗"}</span></small><b>${esc(c.name)} #${c.id}</b></button>`
        : `<div class="en-slot open"><small><span>${String(i + 1).padStart(2, "0")}</span><span>OPEN</span></small><b>no survivor</b></div>`);
    }
    html($("en-slots"), slots.join(""));
    html($("en-nethead"), `numbers = your bots and desks · the ball turns to whoever is working · ${num(d.tested)} rules tested`);
    const t = Math.max(1, num(d.tested)), p = d.periods || {};
    html($("en-bar"), `<span>Locked <b>${L.length}/7</b></span><span>Kept <b>${num(d.kept)}</b></span><span>Killed <b>${num(d.killed)}</b></span>
      <span class="en-prog"><i style="width:${L.length / t * 100}%;background:#F5B83D"></i><i style="width:${(num(d.kept) - L.length) / t * 100}%;background:#3ddc84"></i><i style="width:${num(d.killed) / t * 100}%;background:#4a2228"></i></span>
      <span class="note">${p.train ? `Train ${esc(p.train[0])} → ${esc(p.train[1])} · check → ${esc(p.check[1])} · sealed → ${esc(p.sealed[1])}. ` : ""}Past results do not guarantee future ones.</span>`);
  }
  function render() {
    if (!document.body.classList.contains("engine-on")) return;
    renderTop(); renderTape(); renderLeft(); renderLog(); renderCards(); renderResearch();
  }

  { const lp = $("en-left").closest(".en-panel"); lp.addEventListener("mouseenter", () => { hoverLeft = true; }); lp.addEventListener("mouseleave", () => { hoverLeft = false; }); lp.addEventListener("focusin", () => { hoverLeft = true; }); lp.addEventListener("focusout", () => { hoverLeft = false; }); }
  root.addEventListener("click", (e) => {
    const fb = e.target.closest("#en-feedtabs button");
    if (fb) { feedKind = fb.dataset.k; root.querySelectorAll("#en-feedtabs button").forEach((b) => b.classList.toggle("on", b === fb)); renderFeed(true); return; }
    const lb = e.target.closest("#en-left button");
    if (lb) { setLeft(lb.dataset.l); return; }
    const vb = e.target.closest("#en-views button");
    if (vb) { view = vb.dataset.v; try { localStorage.setItem("deskEngineView", view); } catch (err) { /* ignore */ } renderResearch(); if (view === "net") size(); return; }
    const tab = e.target.closest("#en-tabs button");
    if (tab) { filter = tab.dataset.f; root.querySelectorAll("#en-tabs button").forEach((b) => b.classList.toggle("on", b === tab)); renderLog(); return; }
    const row = e.target.closest("[data-id]");
    if (row) { const id = Number(row.dataset.id); selected = selected === id ? null : id; renderLog(); renderCards(); }
  });

  // ---- the globe: lattice shell, gimbal rings, faceted core, numbered bots. It turns to whoever is working. Cosmetic only.
  const canvas = $("en-canvas"), ctx = canvas.getContext("2d");
  let W = 0, H = 0, yaw = 0.6, pitch = 0.3, focus = null, queue = [], flare = null, nextFlare = 0, flareN = 0, statusKey = "";
  let seed = 7; const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const GOLD = Math.PI * (3 - Math.sqrt(5));
  const shell = (n, rad, jit) => Array.from({ length: n }, (_, i) => { const y = 1 - (i + 0.5) / n * 2, r = Math.sqrt(1 - y * y), th = i * GOLD, k = rad * (1 - rnd() * jit); return { x: Math.cos(th) * r * k, y: y * k, z: Math.sin(th) * r * k, s: 0.6 + rnd() * rnd() * 2.6, st: "" }; });
  const near = (pts, i, k) => pts.map((p, j) => [j, (p.x - pts[i].x) ** 2 + (p.y - pts[i].y) ** 2 + (p.z - pts[i].z) ** 2]).filter((d) => d[0] !== i).sort((a, b) => a[1] - b[1]).slice(0, k).map((d) => d[0]);
  const lat = shell(360, 1, 0.07).concat(shell(150, 0.72, 0.14)), latE = [];
  lat.forEach((_, i) => { const a = i < 360 ? 0 : 360, grp = i < 360 ? lat.slice(0, 360) : lat.slice(360); near(grp, i - a, 5).forEach((j) => { if (j + a > i || rnd() < 0.7) latE.push([i, j + a]); }); });
  for (let i = 0; i < 90; i++) latE.push([Math.floor(rnd() * 360), 360 + Math.floor(rnd() * 150)]);       // struts between the two shells
  const tris = []; { const adj = lat.map(() => new Set()); latE.forEach(([a, b]) => { adj[a].add(b); adj[b].add(a); }); latE.forEach(([a, b]) => { if (a < 360 && b < 360) for (const c of adj[a]) if (c > b && c < 360 && adj[b].has(c) && tris.length < 260 && rnd() < 0.45) tris.push([a, b, c]); }); }
  const hubs = HUBS.map((k, i) => { const y = 0.62 - (i + 0.5) / HUBS.length * 1.24, r = Math.sqrt(1 - y * y), th = i * GOLD * 1.7; return { k, x: Math.cos(th) * r, y, z: Math.sin(th) * r }; });
  const hubLink = hubs.map((h) => lat.slice(0, 360).map((p, j) => [j, (p.x - h.x) ** 2 + (p.y - h.y) ** 2 + (p.z - h.z) ** 2]).sort((a, b) => a[1] - b[1]).slice(0, 5).map((d) => d[0]));
  const PHI = (1 + Math.sqrt(5)) / 2, ico = [[-1, PHI, 0], [1, PHI, 0], [-1, -PHI, 0], [1, -PHI, 0], [0, -1, PHI], [0, 1, PHI], [0, -1, -PHI], [0, 1, -PHI], [PHI, 0, -1], [PHI, 0, 1], [-PHI, 0, -1], [-PHI, 0, 1]].map((v) => v.map((c) => c / Math.hypot(1, PHI)));
  const icoF = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]];
  const dot = document.createElement("canvas"); dot.width = dot.height = 48;
  const dotRed = document.createElement("canvas"); dotRed.width = dotRed.height = 48;
  [[dot, "245,196,90"], [dotRed, "229,56,59"]].forEach(([cv, rgb]) => { const g = cv.getContext("2d"), gr = g.createRadialGradient(24, 24, 0, 24, 24, 24); gr.addColorStop(0, "rgba(255,255,235,1)"); gr.addColorStop(0.22, `rgba(${rgb},0.95)`); gr.addColorStop(0.5, `rgba(${rgb},0.25)`); gr.addColorStop(1, `rgba(${rgb},0)`); g.fillStyle = gr; g.fillRect(0, 0, 48, 48); });
  function size() {
    const r = canvas.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
    W = r.width; H = r.height;
    canvas.width = Math.max(1, Math.round(W * dpr)); canvas.height = Math.max(1, Math.round(H * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    renderCards(); draw(performance.now());
  }
  function layoutNodes() {                                    // real data: each lattice dot takes the verdict of one tested rule
    const list = cands(), key = list.length + ":" + list.filter((c) => c.status !== "killed").length;
    if (key === statusKey) return;
    statusKey = key;
    lat.forEach((p, i) => { const c = list.length ? list[Math.floor(i / lat.length * list.length)] : null; p.st = c ? c.status : ""; });
  }
  const turn = (a, b) => { let d = (b - a) % (Math.PI * 2); if (d > Math.PI) d -= Math.PI * 2; if (d < -Math.PI) d += Math.PI * 2; return d; };
  function draw(now) {
    if (!W || !H) return;
    ctx.clearRect(0, 0, W, H);
    const t = now / 1000, cx = W / 2, cy = H * 0.52, R = Math.min(W * 0.33, H * 0.41), roll = Math.sin(t * 0.21) * 0.08;
    const ca = Math.cos(yaw), sa = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch), cr = Math.cos(roll), sr = Math.sin(roll);
    const proj = (p, k) => { const x1 = p.x * ca + p.z * sa, z1 = -p.x * sa + p.z * ca, y1 = p.y * cp - z1 * sp, z2 = p.y * sp + z1 * cp, x2 = x1 * cr - y1 * sr, y2 = x1 * sr + y1 * cr, f = 1 + z2 * 0.16; return { sx: cx + x2 * R * (k || 1) * f, sy: cy - y2 * R * (k || 1) * f, z: z2 }; };
    // glow + orbit rings + axis
    const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 1.3);
    glow.addColorStop(0, "rgba(245,184,61,0.42)"); glow.addColorStop(0.45, "rgba(255,190,10,0.16)"); glow.addColorStop(1, "rgba(245,184,61,0)");
    ctx.fillStyle = glow; ctx.fillRect(0, 0, W, H);
    ctx.lineWidth = 1; ctx.strokeStyle = "rgba(245,184,61,0.14)";
    for (const k of [1.1, 1.24]) { ctx.beginPath(); ctx.arc(cx, cy, R * k, 0, Math.PI * 2); ctx.stroke(); }
    ctx.setLineDash([2, 7]); ctx.beginPath(); ctx.arc(cx, cy, R * 1.17, t * 0.05, t * 0.05 + Math.PI * 2); ctx.stroke(); ctx.setLineDash([]);
    ctx.strokeStyle = "rgba(245,184,61,0.38)"; ctx.beginPath(); ctx.moveTo(cx, H * 0.085); ctx.lineTo(cx, H * 0.965); ctx.stroke();
    for (const y of [H * 0.105, cy - R * 1.24, cy + R * 1.24, H * 0.945]) { ctx.strokeRect(cx - 9, y - 2.5, 18, 5); }
    const P = lat.map((p) => proj(p)), HP = hubs.map((h) => proj(h, 1.02));
    const red = flare && now < flare.until ? flare.set : null;
    const lines = (front) => {
      ctx.lineWidth = Math.max(1, R / 380);
      for (const [a, b] of latE) {
        const p = P[a], q = P[b], z = (p.z + q.z) / 2;
        if ((z >= 0) !== front) continue;
        const isRed = red && red.has(a) && red.has(b), al = front ? 0.34 + z * 0.55 : 0.08 + (z + 1) * 0.12;
        ctx.strokeStyle = isRed ? `rgba(229,56,59,${Math.min(1, al * 2.4)})` : `rgba(245,184,61,${al})`;
        ctx.beginPath(); ctx.moveTo(p.sx, p.sy); ctx.lineTo(q.sx, q.sy); ctx.stroke();
      }
      HP.forEach((h, i) => { if ((h.z >= 0) !== front) return; ctx.strokeStyle = `rgba(245,200,100,${front ? 0.55 : 0.15})`; ctx.lineWidth = 1.1;
        for (const j of hubLink[i]) { ctx.beginPath(); ctx.moveTo(h.sx, h.sy); ctx.lineTo(P[j].sx, P[j].sy); ctx.stroke(); } });
    };
    const dots = (front) => {
      ctx.globalCompositeOperation = "lighter";
      lat.forEach((p, i) => {
        const q = P[i]; if ((q.z >= 0) !== front) return;
        const isRed = red && red.has(i), big = p.st === "locked" ? 2.3 : p.st === "kept" ? 1.8 : p.st === "killed" ? 0.95 : 1;
        const r = p.s * big * (isRed ? 1.7 : 1) * (front ? 3.6 + q.z * 4.4 : 2.1) * Math.max(1, R / 300);
        ctx.globalAlpha = front ? 0.78 + q.z * 0.22 : 0.34;
        ctx.drawImage(isRed ? dotRed : dot, q.sx - r, q.sy - r, r * 2, r * 2);
        if (isRed && front) { ctx.globalAlpha = 0.9; ctx.strokeStyle = "#E5383B"; ctx.lineWidth = 1; ctx.strokeRect(q.sx - r * 0.7, q.sy - r * 0.7, r * 1.4, r * 1.4); }
      });
      ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
    };
    const ring = (rad, ax, spin, front) => {                   // one gimbal ring: a tilted 3-D circle with tick marks
      const c1 = Math.cos(ax), s1 = Math.sin(ax), pts = [];
      for (let i = 0; i <= 72; i++) { const a = i / 72 * Math.PI * 2 + spin, x = Math.cos(a) * rad, z = Math.sin(a) * rad; pts.push(proj({ x, y: z * s1, z: z * c1 })); }
      for (let i = 0; i < 72; i++) { const p = pts[i], q = pts[i + 1]; if (((p.z + q.z) / 2 >= 0) !== front) continue;
        ctx.strokeStyle = `rgba(245,184,61,${front ? 0.2 : 0.08})`; ctx.lineWidth = Math.max(3, R * 0.022); ctx.beginPath(); ctx.moveTo(p.sx, p.sy); ctx.lineTo(q.sx, q.sy); ctx.stroke();
        ctx.strokeStyle = `rgba(255,236,150,${front ? 0.85 : 0.25})`; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(p.sx, p.sy); ctx.lineTo(q.sx, q.sy); ctx.stroke();
        if (i % 9 === 0 && front) { ctx.fillStyle = "#0a0a08"; ctx.strokeStyle = "#F5C96A"; ctx.beginPath(); ctx.arc(p.sx, p.sy, 3, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); } }
    };
    const rings = (front) => { ring(0.5, 0.5, t * 0.22, front); ring(0.58, -0.9, -t * 0.16, front); ring(0.44, 1.4, t * 0.3, front); };
    lines(false); dots(false); rings(false);
    // faceted core
    const a1 = t * 0.35, a2 = t * 0.23, k1 = Math.cos(a1), s1 = Math.sin(a1), k2 = Math.cos(a2), s2 = Math.sin(a2);
    const IV = ico.map(([x, y, z]) => { const x1 = x * k1 + z * s1, z1 = -x * s1 + z * k1, y1 = y * k2 - z1 * s2, z2 = y * s2 + z1 * k2; return { x: x1 * 0.3, y: y1 * 0.3, z: z2 * 0.3, v: proj({ x: x1 * 0.3, y: y1 * 0.3, z: z2 * 0.3 }) }; });
    const core = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 0.5);
    core.addColorStop(0, "rgba(255,246,190,0.75)"); core.addColorStop(0.45, "rgba(245,184,61,0.28)"); core.addColorStop(1, "rgba(245,184,61,0)");
    ctx.fillStyle = core; ctx.beginPath(); ctx.arc(cx, cy, R * 0.5, 0, Math.PI * 2); ctx.fill();
    icoF.map((f) => ({ f, z: (IV[f[0]].v.z + IV[f[1]].v.z + IV[f[2]].v.z) / 3 })).sort((a, b) => a.z - b.z).forEach(({ f, z }, n) => {
      const [A, B, C] = f.map((i) => IV[i]), ux = B.x - A.x, uy = B.y - A.y, uz = B.z - A.z, vx = C.x - A.x, vy = C.y - A.y, vz = C.z - A.z;
      const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, len = Math.hypot(nx, ny, nz) || 1, lit = Math.abs((nx * 0.35 + ny * 0.75 + nz * 0.55) / len);
      ctx.fillStyle = `rgba(${Math.round(150 + lit * 105)},${Math.round(110 + lit * 135)},${Math.round(lit * lit * 190)},${n < 10 ? 0.35 : 0.78})`;
      ctx.strokeStyle = `rgba(255,244,180,${n < 10 ? 0.35 : 0.95})`; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(A.v.sx, A.v.sy); ctx.lineTo(B.v.sx, B.v.sy); ctx.lineTo(C.v.sx, C.v.sy); ctx.closePath(); ctx.fill(); ctx.stroke();
    });
    if (now < coreFlash) { const k = (coreFlash - now) / 2200, g2 = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 0.62); g2.addColorStop(0, `rgba(229,56,59,${0.85 * k})`); g2.addColorStop(1, "rgba(229,56,59,0)"); ctx.fillStyle = g2; ctx.beginPath(); ctx.arc(cx, cy, R * 0.62, 0, Math.PI * 2); ctx.fill(); }
    rings(true); lines(true);
    ctx.fillStyle = "rgba(245,184,61,0.05)";
    for (let n = 0; n < tris.length; n++) { const [a, b, c] = tris[n], p = P[a], q = P[b], r = P[c]; if (p.z + q.z + r.z < 0.9) continue; ctx.beginPath(); ctx.moveTo(p.sx, p.sy); ctx.lineTo(q.sx, q.sy); ctx.lineTo(r.sx, r.sy); ctx.closePath(); ctx.fill(); }
    dots(true);
    // coins ride the outer orbit: arcs join pairs that move together, a coin pulses when its real price changes
    const cc = (night && night.corr) || {}, coins = cc.symbols || [];
    if (coins.length) {
      const CP = coins.map((sym, i) => { const a = i / coins.length * Math.PI * 2 + t * 0.07, x = Math.cos(a) * 1.19, z = Math.sin(a) * 1.19; return { sym, ...proj({ x, y: z * 0.42, z: z * 0.9 }) }; });
      ctx.lineWidth = 1;
      for (let i = 0; i < CP.length; i++) for (let j = i + 1; j < CP.length; j++) { const v = (cc.matrix[i] || [])[j]; if (v == null || v < 0.85) continue;
        ctx.strokeStyle = `rgba(245,184,61,${0.18 + (v - 0.85) * 3})`; ctx.beginPath(); ctx.moveTo(CP[i].sx, CP[i].sy); ctx.quadraticCurveTo(cx, cy - R * 0.25, CP[j].sx, CP[j].sy); ctx.stroke(); }
      ctx.font = `700 ${Math.max(9, Math.round(R * 0.03))}px ui-monospace, Menlo, monospace`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      for (const p of CP) { const age = now - (pulses[p.sym] || -1e9), hot = age < 1400, r = Math.max(4, R * 0.02);
        ctx.globalAlpha = p.z > 0 ? 1 : 0.45;
        if (hot) { ctx.strokeStyle = `rgba(245,184,61,${1 - age / 1400})`; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(p.sx, p.sy, r + age / 1400 * r * 3, 0, Math.PI * 2); ctx.stroke(); }
        ctx.fillStyle = hot ? "#fff" : "#F5B83D"; ctx.beginPath(); ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "#C9A24B"; ctx.fillText(p.sym.replace("/USD", ""), p.sx, p.sy - r * 2.6); ctx.globalAlpha = 1; }
    }
    // leader lines from the corner cards to their bot
    ctx.lineWidth = 1;
    for (const a of anchors) {
      const i = HUBS.indexOf(a.k); let tx, ty;
      if (i >= 0) { tx = HP[i].sx; ty = HP[i].sy; ctx.strokeStyle = "rgba(245,184,61,0.75)"; } else if (a.k === "gate") { tx = cx + R * 0.55; ty = cy + R * 0.86; ctx.strokeStyle = "rgba(229,56,59,0.8)"; } else continue;
      const my = a.y + (ty - a.y) * 0.35;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(a.x, my); ctx.lineTo(tx, ty); ctx.stroke();
      ctx.fillStyle = ctx.strokeStyle; ctx.fillRect(a.x - 2, a.y - 2, 4, 4);
    }
    // numbered bots
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    const fs = Math.max(10, Math.round(R * 0.034));
    HP.map((h, i) => ({ h, i })).sort((a, b) => a.h.z - b.h.z).forEach(({ h, i }) => {
      const k = HUBS[i], on = focus && focus.k === k, front = h.z > 0, r = Math.max(11, R * 0.062) * (0.72 + (h.z + 1) * 0.2) * (on ? 1.25 : 1);
      ctx.globalAlpha = front ? 1 : 0.38;
      if (on) { const pulse = (t * 1.4) % 1; ctx.strokeStyle = `rgba(245,200,100,${1 - pulse})`; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(h.sx, h.sy, r * (1.3 + pulse * 1.3), 0, Math.PI * 2); ctx.stroke(); }
      ctx.fillStyle = "#0a0a08"; ctx.beginPath(); ctx.arc(h.sx, h.sy, r * 1.22, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = "#F5B83D"; ctx.lineWidth = on ? 3 : 1.5; ctx.beginPath(); ctx.arc(h.sx, h.sy, r * 1.22, 0, Math.PI * 2); ctx.stroke();
      ctx.fillStyle = on ? "#0a0a08" : "#F5B83D"; ctx.beginPath(); ctx.arc(h.sx, h.sy, r * 0.95, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = on ? "#F5B83D" : "#141200"; ctx.font = `900 ${Math.round(r * 0.95)}px ui-monospace, Menlo, monospace`;
      ctx.fillText(String(i + 1).padStart(2, "0"), h.sx, h.sy + 1);
      const name = String((feedActors[k] || {}).name || k).toUpperCase();
      if (front || on) {
        ctx.font = `700 ${fs}px ui-monospace, Menlo, monospace`;
        const label = on ? `${name} · WORKING` : name, tw = ctx.measureText(label).width + 12, lx = h.sx + r * 1.5, ly = h.sy + r * 0.9;
        ctx.fillStyle = "rgba(10,10,8,0.88)"; ctx.fillRect(lx, ly - fs * 0.8, tw, fs * 1.6); ctx.strokeStyle = on ? "#F5B83D" : "rgba(245,184,61,0.4)"; ctx.lineWidth = 1; ctx.strokeRect(lx, ly - fs * 0.8, tw, fs * 1.6);
        ctx.fillStyle = on ? "#F5B83D" : "#e9e4c8"; ctx.textAlign = "left"; ctx.fillText(label, lx + 6, ly + 1); ctx.textAlign = "center";
      }
      ctx.globalAlpha = 1;
    });
    // kill flare tag (real counts from the rule search)
    if (red && flare.at != null && P[flare.at].z > -0.2) {
      const p = P[flare.at]; ctx.font = `900 ${fs}px ui-monospace, Menlo, monospace`; const tw = ctx.measureText(flare.label).width + 14;
      ctx.fillStyle = "#E5383B"; ctx.fillRect(p.sx - tw / 2, p.sy + 10, tw, fs * 1.8); ctx.fillStyle = "#fff"; ctx.fillText(flare.label, p.sx, p.sy + 10 + fs * 0.95);
    }
    // readouts
    const deg = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(v * 180 / Math.PI % 360).toFixed(1).padStart(5, "0")}°`;
    const box = (x, y, title, rows, alignRight) => { ctx.font = `700 ${Math.max(8, fs - 1)}px ui-monospace, Menlo, monospace`; ctx.textAlign = alignRight ? "right" : "left"; ctx.fillStyle = "#b8ad6a"; ctx.fillText(title, x, y);
      rows.forEach(([k, v], i) => { const yy = y + (i + 1) * fs * 1.75; ctx.fillStyle = "#6f6a4c"; ctx.textAlign = "left"; ctx.fillText(k, alignRight ? x - fs * 11 : x, yy); ctx.fillStyle = "#F5C96A"; ctx.textAlign = "right"; ctx.fillText(v, alignRight ? x : x + fs * 11, yy); }); ctx.textAlign = "center"; };
    box(W * 0.035, cy - R * 0.62, "ATTITUDE", [["PITCH", deg(pitch)], ["YAW", deg(yaw)], ["ROLL", deg(roll)]]);
    const cs = cands(), mins = feed.filter((i) => Date.now() - new Date(i.ts).getTime() < 300000).length;
    box(W * 0.965, cy - R * 0.62, "ACTIVITY", [["LINES 5 MIN", String(mins)], ["ORDERS", String(feed.filter((i) => i.kind === "order").length)], ["TURNED TO", focus ? String(HUBS.indexOf(focus.k) + 1).padStart(2, "0") : "—"]], true);
    box(W * 0.035, cy + R * 0.42, "LATTICE", [["RULES TESTED", String(cs.length)], ["KEPT", String(cs.filter((c) => c.status !== "killed").length)], ["KILLED", String(cs.filter((c) => c.status === "killed").length)]]);
  }
  function step(now) {                                        // pick who to turn to, then ease the ball round to them
    if (focus && now > focus.until) { focus = null; renderCards(); }
    if (!focus && queue.length) { const q = queue.shift(); focus = { k: q.k, text: q.text, until: now + 3200 }; renderCards(); }
    if (focus) { const h = hubs[HUBS.indexOf(focus.k)], ty = Math.atan2(-h.x, h.z), tz = Math.hypot(h.x, h.z), tp = Math.atan2(h.y, tz) * 0.85;
      yaw += turn(yaw, ty + 0.18) * 0.07; pitch += (tp - pitch) * 0.07; }
    else { yaw += Math.max(0.0012, Math.min(0.006, 0.001 + volNow() * 0.06)); pitch += (0.3 + Math.sin(now / 9000) * 0.12 - pitch) * 0.02; }
    const kr = Object.entries((data && data.kill_reasons) || {});
    if (kr.length && now > nextFlare) { const at = Math.floor(rnd() * 360), [why, n] = kr[flareN++ % kr.length];
      flare = { at, set: new Set([at].concat(near(lat.slice(0, 360), at, 16))), until: now + 3600, label: `KILLED ×${n} · ${why.split(" (")[0].toUpperCase()}` }; nextFlare = now + 9000 + rnd() * 5000; }
  }
  function frame(now) {
    if (!document.hidden && document.body.classList.contains("engine-on") && view === "net") {
      if (document.body.classList.contains("reduced-motion")) { if (queue.length) { focus = { k: queue.pop().k, until: now + 1e9 }; queue = []; const h = hubs[HUBS.indexOf(focus.k)]; yaw = Math.atan2(-h.x, h.z) + 0.18; pitch = Math.atan2(h.y, Math.hypot(h.x, h.z)) * 0.85; renderCards(); draw(now); } }
      else { step(now); draw(now); }
    }
    if (wireOn && !document.hidden && document.body.classList.contains("engine-on")) drawWire(document.body.classList.contains("reduced-motion") ? 0 : now);
    requestAnimationFrame(frame);
  }
  window.addEventListener("resize", () => { if (document.body.classList.contains("engine-on")) size(); });

  let stored = null;
  try { stored = localStorage.getItem("deskEngine"); } catch (e) { /* ignore */ }
  setEngine(stored !== "0");
  load(); loadQuant(); loadNight(); loadDip(); loadFeed(); setInterval(loadDip, 60000); setInterval(loadFeed, 3000);
  setInterval(load, 30000); setInterval(loadQuant, 120000); setInterval(loadNight, 3000);
  setInterval(render, 2000);
  requestAnimationFrame(frame);
})();
