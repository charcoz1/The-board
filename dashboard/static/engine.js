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
      <section class="en-panel"><div class="en-head"><b id="en-lefttitle">Live tape &amp; positions</b><span id="en-acct"></span></div><div class="en-tabs en-lefttabs" id="en-left"><button type="button" data-l="tape" class="on">01 Tape</button><button type="button" data-l="matrix">02 Matrix</button><button type="button" data-l="heat">03 Heatmap</button><button type="button" data-l="equity">04 Equity</button></div><div class="en-body" id="en-tape"></div><div class="en-body en-lp" id="en-leftpane" hidden></div><div class="en-foot" id="en-tapefoot"></div></section>
      <section class="en-panel"><div class="en-head"><b>Bot &amp; strategy logs</b><div class="en-tabs" id="en-tabs"><button type="button" data-f="live" class="on">Live</button><button type="button" data-f="all">Rules</button><button type="button" data-f="kept">Kept</button><button type="button" data-f="killed">Killed</button></div></div><div class="en-body" id="en-log"></div><div class="en-foot" id="en-logfoot"></div><div class="en-dd" id="en-dd"></div></section>
    </div>
    <section class="en-panel en-net"><canvas id="en-canvas" aria-hidden="true"></canvas>
      <div class="en-head" style="position:relative;background:rgba(14,14,11,0.85)"><div class="en-tabs" id="en-views"><button type="button" data-v="feed">Live feed</button><button type="button" data-v="net" class="on">Mutation network</button><button type="button" data-v="research">Research desk</button><button type="button" data-v="charts">Night charts</button><button type="button" data-v="dip">Dip desk</button></div><span id="en-nethead"></span></div>
      <div class="en-feed" id="en-feed" hidden><div class="en-feedmain"><div class="en-feedhead"><div class="en-tabs" id="en-feedtabs"><button type="button" data-k="all" class="on">Everything</button><button type="button" data-k="bots">The six bots</button><button type="button" data-k="desks">Desks</button><button type="button" data-k="orders">Orders only</button></div><span id="en-feedcount"></span></div><div class="en-feedlist" id="en-feedlist" aria-live="polite"></div></div><div class="en-now" id="en-now"></div></div>
      <div class="en-research" id="en-research" hidden></div>
      <div class="en-charts" id="en-charts" hidden></div>
      <div class="en-research en-dip" id="en-dip" hidden></div>
      <div id="en-cards"></div>
      <div class="en-legend"><span><i style="background:#ffd60a"></i>locked</span><span><i style="background:#3ddc84"></i>kept</span><span><i style="background:#5a5636"></i>killed</span><span>each dot is one tested rule variation</span></div>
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
  try { view = ({ research: "research", net: "net", charts: "charts", dip: "dip" })[localStorage.getItem("deskEngineView")] || "feed"; } catch (e) { /* ignore */ }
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
  function spark(bars, up) {
    const v = (bars || []).map((b) => num(b.close)).filter((x) => x > 0).slice(-48);
    if (v.length < 3) return "";
    const lo = Math.min(...v), hi = Math.max(...v), span = (hi - lo) || 1;
    const pts = v.map((x, i) => `${(i / (v.length - 1) * 100).toFixed(1)},${(18 - (x - lo) / span * 16).toFixed(1)}`).join(" ");
    return `<svg viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${up ? "#3ddc84" : "#ff5468"}" stroke-width="1.4" vector-effect="non-scaling-stroke"/></svg>`;
  }
  let night = null;
  let nightBusy = false;
  async function loadNight() {
    if (nightBusy || document.hidden) return;          // never stack requests; rest while the tab is in the background
    nightBusy = true;
    try {
      const r = await fetch("/api/night", { cache: "no-store" });
      if (r.ok) { night = await r.json(); renderTape(); renderCharts(); renderDesks(); }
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
    const held = open.map((p) => { const now = num(closes[p.symbol]) || num(p.entry), pl = (now - num(p.entry)) * num(p.qty); return `<tr><td><b>${esc(p.symbol)}</b></td><td>${num(p.qty)}</td><td>$${num(p.entry).toFixed(2)}</td><td>$${num(p.stop).toFixed(2)}</td><td>${esc(p.opened)}</td><td class="${cls(pl)}">${sgn(pl, 0)}$</td></tr>`; }).join("");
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
    const heldLine = (p) => `${esc(String(p.side || "long")).toUpperCase()} ${num(p.qty)} @ $${px(p.avg_entry_price || p.entry_price)}`;
    const pnl = (p) => (p ? ` · <span class="${cls(p.unrealized_pl)}">${sgn(p.unrealized_pl, 0)}$</span>` : "");
    const cryptoRows = (n.prices || []).filter((c) => c.asset === "crypto").map((c) => {
      const p = held[c.symbol.replace("/", "")], up = num(c.change_pct) >= 0;
      return `<div class="en-tick${p ? " held" : ""}"><div><b>${esc(c.symbol.replace("/USD", ""))}</b><small>${p ? heldLine(p) : `crypto · live ${ago(c.ts)}`}</small></div>${spark((c.spark || []).map((v) => ({ close: v })), up) || "<span></span>"}<div class="px">$${px(c.price)}<small class="${cls(c.change_pct)}">${c.change_pct == null ? "" : sgn(c.change_pct) + "% 24h"}${pnl(p)}</small></div></div>`;
    }).join("");
    const ticks = (ms.tickers || []).slice();
    ticks.sort((a, b) => (held[b.symbol] ? 1 : 0) - (held[a.symbol] ? 1 : 0));
    for (const p of pos) if (!p.symbol.endsWith("USD") && !ticks.find((t) => t.symbol === p.symbol)) ticks.unshift({ symbol: p.symbol, price: p.current_price, change_pct: 0 });
    const stockRows = ticks.slice(0, 14).map((t) => {
      const p = held[t.symbol], up = num(t.change_pct) >= 0, np = open ? null : nightPx[t.symbol];
      const price = np ? np.price : t.price, base = num(t.prev_close) || 0;
      const chg = np && base ? (np.price / base - 1) * 100 : t.change_pct;
      const sub = p ? heldLine(p) : open ? `vol ${num(t.rvol).toFixed(1)}x normal` : np ? `${esc(np.session)} session · ${ago(np.ts)}` : "last close · not trading now";
      return `<div class="en-tick${p ? " held" : ""}${!open && !np ? " asleep" : ""}"><div><b>${esc(t.symbol)}</b><small>${sub}</small></div>${spark((ms.bars || {})[t.symbol], up) || "<span></span>"}<div class="px">$${num(price).toFixed(2)}<small class="${cls(chg)}">${sgn(chg)}%${pnl(p)}</small></div></div>`;
    }).join("");
    const rows = open ? stockRows + cryptoRows : cryptoRows + stockRows;
    html($("en-tape"), rows || `<p class="mut" style="padding:0.7em">Waiting for prices.</p>`);
    html($("en-acct"), `${st.mode === "DEMO" ? "demo data" : "paper account"} · ${open ? "stock market open" : `stock market closed${n.enabled ? " · night desk on" : ""}`}`);
    html($("en-tapefoot"), `<span>${pos.length} open · paper fills${n.enabled ? ` · night desk: crypto ${esc(n.crypto || "")} · stocks ${esc(n.stocks || "")}` : ""}</span><span>today <b class="${cls(acct.day_pnl)}">${num(acct.day_pnl) >= 0 ? "+" : ""}${usd(acct.day_pnl)}</b></span>`);
  }
  // ---- left panel tabs: tournament scatter, correlation heatmap, equity (all display only)
  function renderLeft() {
    const pane = $("en-leftpane"), st = S(), acct = st.account || {};
    $("en-tape").hidden = left !== "tape"; pane.hidden = left === "tape";
    html($("en-lefttitle"), { tape: "Live tape &amp; positions", matrix: "Strategy tournament · back-test", heat: "Correlation &amp; range · crypto", equity: "Paper equity &amp; allocation" }[left]);
    if (left === "matrix") {
      const cs = cands(), pass = cs.filter((c) => c.status !== "killed"), W = 400, H = 190, cl = (v) => Math.max(-0.5, Math.min(0.5, num(v)));
      const X = (v) => 30 + (cl(v) + 0.5) * (W - 40), Y = (v) => H - 18 - (cl(v) + 0.5) * (H - 28);
      const dots = cs.slice().sort((a, b) => (a.status === "killed" ? -1 : 1) - (b.status === "killed" ? -1 : 1)).map((c) => `<circle cx="${X(c.train.expectancy_r).toFixed(1)}" cy="${Y(c.check.expectancy_r).toFixed(1)}" r="${c.status === "locked" ? 4.5 : c.status === "kept" ? 3.2 : 1.7}" fill="${c.status === "killed" ? "#ff5468" : "#ffd60a"}" opacity="${c.status === "killed" ? 0.55 : 1}"><title>#${c.id} ${esc(c.name)}: train ${sgn(c.train.expectancy_r)}R, check ${sgn(c.check.expectancy_r)}R</title></circle>`).join("");
      const kills = Object.entries((data && data.kill_reasons) || {}).sort((a, b) => b[1] - a[1]).slice(0, 4);
      const kmax = Math.max(1, ...kills.map((k) => k[1]));
      html(pane, cs.length ? `<p class="en-lpnote">Each dot is one tested rule. Right = made money in training, up = made money again in the check period. Only the top-right corner survives.</p>
        <svg class="en-scatter" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Scatter of every tested rule: training result against check result"><rect x="${X(0)}" y="10" width="${W - 10 - X(0)}" height="${Y(0) - 10}" fill="rgba(255,214,10,0.07)"/><line x1="${X(0)}" y1="10" x2="${X(0)}" y2="${H - 18}" stroke="#ff5468" stroke-width="1"/><line x1="30" y1="${Y(0)}" x2="${W - 10}" y2="${Y(0)}" stroke="#ff5468" stroke-width="1"/>${dots}
</svg><div class="en-axis"><span class="dn">FAIL ${cs.length - pass.length}</span><span>training profit per trade → · check period ↑</span><span style="color:#ffd60a">PASS ${pass.length}</span></div>
        <div class="en-bars"><h4>WHY RULES GET KILLED</h4>${kills.map(([k, n]) => `<div><span>${esc(k.split(" (")[0])}</span><i><u style="width:${n / kmax * 100}%;background:#ff5468"></u></i><b>${n}</b></div>`).join("")}</div>`
        : `<p class="en-lpnote">The rule search has not finished yet. It re-runs after every deploy (about 5 minutes).</p>`);
    } else if (left === "heat") {
      const c = (night && night.corr) || {}, names = c.symbols || [], m = c.matrix || [], short = (s) => esc(String(s).replace("/USD", ""));
      const tone = (v) => v == null ? "#1a180b" : v >= 0.6 ? `rgba(255,214,10,${(0.25 + (v - 0.6) * 1.8).toFixed(2)})` : `rgba(255,84,104,${(0.25 + (0.6 - Math.max(v, -0.2)) * 0.9).toFixed(2)})`;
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
        ${hist.length > 1 ? `<svg class="en-eqsvg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Account value since the last restart"><line x1="0" y1="${Y(start)}" x2="${W}" y2="${Y(start)}" stroke="#8f8a68" stroke-dasharray="3 4"/><polygon points="0,${H} ${pts} ${W},${H}" fill="rgba(255,214,10,0.10)"/><polyline points="${pts}" fill="none" stroke="#ffd60a" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg><p class="en-lpnote">Account value since the last restart. Dashed line = the starting $${Math.round(start).toLocaleString("en-US")}.</p>` : `<p class="en-lpnote">The account-value line appears after a few minutes of readings.</p>`}
        <div class="en-bars"><h4>WHERE THE MONEY IS</h4>${parts.map((p) => `<div><span>${esc(p.k)}</span><i><u style="width:${eq > 0 ? Math.min(100, p.v / eq * 100) : 0}%"></u></i><b>${eq > 0 ? (p.v / eq * 100).toFixed(p.v / eq < 0.1 ? 1 : 0) : 0}%${p.pl == null ? "" : ` <span class="${cls(p.pl)}">${sgn(p.pl, 0)}$</span>`}</b></div>`).join("")}</div>`);
    }
  }
  function renderDD() {
    const acct = S().account || {}, gate = num((night && night.max_daily_loss_pct)) || 3, dd = Math.min(0, num(acct.day_pnl_pct)), used = Math.min(100, Math.abs(dd) / gate * 100);
    html($("en-dd"), `<div><span>TODAY'S LOSS: <b class="${dd < 0 ? "dn" : "up"}">${dd.toFixed(2)}%</b></span><span class="dn">MAX −${gate.toFixed(1)}% HARD STOP · ONLY YOU CAN CHANGE IT</span></div><i><u style="width:${used}%;background:${used > 66 ? "#ff5468" : "#ffd60a"}"></u><em style="left:50%"></em></i><div class="s"><span>0%</span><span>half way</span><span>all trading halts</span></div>`);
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
  function renderCards() {
    const L = locked(), st = S(), sel = cands().find((c) => c.id === selected);
    const show = [L[0], L[1], L[2]];
    if (sel && !show.includes(sel)) show[2] = sel;
    const gate = `<div class="en-card c4 gate"><h3><i>!</i><span>Hard-coded risk gate</span></h3><p>Max 1% of the account at risk per trade. Kill switch ${st.kill_switch ? "TRIPPED" : "armed"}. Paper money only. The engine cannot change any of this.</p><div class="verdict mut">${data && data.engine_trading ? "Survivors place paper orders only. Real money needs your say-so." : "Survivors are not placing orders here."}</div></div>`;
    html($("en-cards"), card(show[0], "c1", 1) + card(show[1], "c2", 2) + (sel && show[2] === sel && !L.includes(sel) ? card(sel, "c3", sel.id).replace("en-card c3", "en-card c3 inspect") : card(show[2], "c3", 3)) + gate);
  }
  // ---- live feed: every line the bots and desks write, newest first (display only)
  const WHO = { aiden: "#e8b923", cray: "#ff6b76", alex: "#b98cf0", aj: "#6aa8ff", tim: "#3ddc84", elijah: "#ff9d4d", momentum: "#ffd60a", dip: "#7fe3d0", night: "#9aa7ff", engine: "#ffd60a", research: "#b9b38a", system: "#8a8566" };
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
        else { feed = feed.concat(j.items || []).slice(-400); feedLast = num(j.last); feedLatest = j.latest || {}; feedActors = j.actors || {}; }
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
    html($("en-sub"), `<i>●</i> ${st.mode === "DEMO" ? "DEMO" : "PAPER"} · strategy mutator · ${data && data.engine_trading ? "survivors trading on paper" : "survivors not trading"} · ${(study.symbols || []).length || "–"} stocks · ${esc(study.from || "–")} → ${esc(study.to || "–")}`);
    html($("en-stats"), `
      <div class="en-stat"><small>TESTED</small><b>${num(d.tested)}</b></div>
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
    html($("en-nethead"), `${num(d.tested)} candidates · ${num(d.signals).toLocaleString("en-US")} replayed trades`);
    const t = Math.max(1, num(d.tested)), p = d.periods || {};
    html($("en-bar"), `<span>Locked <b>${L.length}/7</b></span><span>Kept <b>${num(d.kept)}</b></span><span>Killed <b>${num(d.killed)}</b></span>
      <span class="en-prog"><i style="width:${L.length / t * 100}%;background:#ffd60a"></i><i style="width:${(num(d.kept) - L.length) / t * 100}%;background:#3ddc84"></i><i style="width:${num(d.killed) / t * 100}%;background:#4a2228"></i></span>
      <span class="note">${p.train ? `Train ${esc(p.train[0])} → ${esc(p.train[1])} · check → ${esc(p.check[1])} · sealed → ${esc(p.sealed[1])}. ` : ""}Past results do not guarantee future ones.</span>`);
  }
  function render() {
    if (!document.body.classList.contains("engine-on")) return;
    renderTop(); renderTape(); renderLeft(); renderLog(); renderCards(); renderResearch();
  }

  root.addEventListener("click", (e) => {
    const fb = e.target.closest("#en-feedtabs button");
    if (fb) { feedKind = fb.dataset.k; root.querySelectorAll("#en-feedtabs button").forEach((b) => b.classList.toggle("on", b === fb)); renderFeed(true); return; }
    const lb = e.target.closest("#en-left button");
    if (lb) { left = lb.dataset.l; root.querySelectorAll("#en-left button").forEach((b) => b.classList.toggle("on", b === lb)); renderLeft(); return; }
    const vb = e.target.closest("#en-views button");
    if (vb) { view = vb.dataset.v; try { localStorage.setItem("deskEngineView", view); } catch (err) { /* ignore */ } renderResearch(); if (view === "net") size(); return; }
    const tab = e.target.closest("#en-tabs button");
    if (tab) { filter = tab.dataset.f; root.querySelectorAll("#en-tabs button").forEach((b) => b.classList.toggle("on", b === tab)); renderLog(); return; }
    const row = e.target.closest("[data-id]");
    if (row) { const id = Number(row.dataset.id); selected = selected === id ? null : id; renderLog(); renderCards(); }
  });

  // ---- network: one dot per candidate on a slowly turning sphere (cosmetic)
  const canvas = $("en-canvas"), ctx = canvas.getContext("2d");
  let W = 0, H = 0, nodes = [], edges = [], angle = 0.6;
  function size() {
    const r = canvas.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
    W = r.width; H = r.height;
    canvas.width = Math.max(1, Math.round(W * dpr)); canvas.height = Math.max(1, Math.round(H * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    draw();
  }
  function layoutNodes() {
    const list = cands().slice().sort((a, b) => (a.strategy_id < b.strategy_id ? -1 : a.strategy_id > b.strategy_id ? 1 : a.id - b.id));
    const n = list.length, golden = Math.PI * (3 - Math.sqrt(5));
    nodes = list.map((c, i) => {
      const y = 1 - (i + 0.5) / n * 2, r = Math.sqrt(1 - y * y), th = i * golden;
      return { c, x: Math.cos(th) * r, y, z: Math.sin(th) * r };
    });
    edges = [];
    for (let i = 0; i < n; i++) {
      let best = -1, bd = 9;
      for (let j = Math.max(0, i - 40); j < Math.min(n, i + 40); j++) {
        if (j === i) continue;
        const d = (nodes[i].x - nodes[j].x) ** 2 + (nodes[i].y - nodes[j].y) ** 2 + (nodes[i].z - nodes[j].z) ** 2;
        if (d < bd) { bd = d; best = j; }
      }
      if (best >= 0) edges.push([i, best]);
    }
    const hubs = nodes.map((nd, i) => (nd.c.status !== "killed" ? i : -1)).filter((i) => i >= 0);
    for (let a = 0; a < hubs.length; a++) for (let b = a + 1; b < hubs.length && b < a + 4; b++) edges.push([hubs[a], hubs[b], 1]);
  }
  function draw() {
    if (!W || !H) return;
    ctx.clearRect(0, 0, W, H);
    const cx = W / 2, cy = H * 0.53, R = Math.min(W * 0.27, H * 0.4), ca = Math.cos(angle), sa = Math.sin(angle), tilt = 0.32, ct = Math.cos(tilt), st = Math.sin(tilt);
    const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 1.25);
    glow.addColorStop(0, "rgba(255,214,10,0.16)"); glow.addColorStop(0.6, "rgba(255,214,10,0.04)"); glow.addColorStop(1, "rgba(255,214,10,0)");
    ctx.fillStyle = glow; ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = "rgba(255,214,10,0.16)"; ctx.lineWidth = 1;
    for (const k of [1, 1.13]) { ctx.beginPath(); ctx.ellipse(cx, cy, R * k, R * k, 0, 0, Math.PI * 2); ctx.stroke(); }
    ctx.beginPath(); ctx.ellipse(cx, cy, R * 1.13, R * 0.3, -0.2, 0, Math.PI * 2); ctx.stroke();
    const P = nodes.map((n) => {
      const x = n.x * ca + n.z * sa, z0 = -n.x * sa + n.z * ca, y = n.y * ct - z0 * st, z = n.y * st + z0 * ct;
      return { sx: cx + x * R, sy: cy - y * R, z, c: n.c };
    });
    for (const [a, b, hub] of edges) {
      const p = P[a], q = P[b], depth = (p.z + q.z + 2) / 4;
      ctx.strokeStyle = hub ? `rgba(255,214,10,${0.12 + depth * 0.4})` : `rgba(255,214,10,${0.03 + depth * 0.1})`;
      ctx.beginPath(); ctx.moveTo(p.sx, p.sy); ctx.lineTo(q.sx, q.sy); ctx.stroke();
    }
    const big = [];
    for (const p of P) {
      const depth = (p.z + 1) / 2, s = p.c.status;
      if (s === "locked" || p.c.id === selected) { big.push(p); continue; }
      ctx.fillStyle = s === "kept" ? `rgba(61,220,132,${0.35 + depth * 0.65})` : `rgba(120,114,70,${0.18 + depth * 0.42})`;
      const r = (s === "kept" ? 2.6 : 1.5) * (0.6 + depth * 0.6) * Math.max(1, W / 1300);
      ctx.beginPath(); ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2); ctx.fill();
    }
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (const p of big.sort((a, b) => a.z - b.z)) {
      const r = Math.max(11, W / 95) * (0.8 + (p.z + 1) * 0.15), isL = p.c.status === "locked";
      ctx.fillStyle = "#0a0a08"; ctx.strokeStyle = isL ? "#ffd60a" : "#ffffff"; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.fillStyle = isL ? "#ffd60a" : "#ffffff"; ctx.font = `900 ${Math.round(r * 0.85)}px ui-monospace, Menlo, monospace`;
      ctx.fillText(isL ? String(p.c.slot).padStart(2, "0") : "#", p.sx, p.sy + 1);
    }
    ctx.lineWidth = 1;
    if (!nodes.length) {
      ctx.fillStyle = "#8f8a68"; ctx.font = "500 14px ui-monospace, Menlo, monospace";
      ctx.fillText("No candidates yet", cx, cy);
    }
  }
  function frame() {
    if (!document.hidden && document.body.classList.contains("engine-on") && !document.body.classList.contains("reduced-motion")) { angle += 0.0018; draw(); }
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
