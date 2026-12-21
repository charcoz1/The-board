/* Arena: the "Dusk Circuit" workspace — relay feed, big screen, six-pod relay track,
 * scoreboard, and the Strategy Lab (social-strategy playbook with the desk's shadow record).
 *
 * 100% presentation. It only READS window.deskState, the crew comms list and
 * GET /api/playbook. Nothing here gates, delays, or alters a scan, decision, or order.
 */
(function () {
  const shell = document.querySelector(".desk-shell");
  const tape = document.querySelector(".ticker-tape");
  if (!shell || !tape) return;

  const BOTS = [
    { id: "size", name: "Aiden", role: "SCOUT", color: "#ffd43b", sprite: "room-scout.png", job: "Scans the market for stocks moving on unusual volume and hands the best ones to the desk." },
    { id: "news", name: "Cray", role: "NEWS", color: "#ff4d5a", sprite: "room-news.png", job: "Reads headlines and filings to check whether a real, fresh catalyst is behind the move." },
    { id: "social", name: "Alex", role: "SENTIMENT", color: "#c77dff", sprite: "room-sentiment.png", job: "Measures what the crowd is saying and how one-sided the mood is." },
    { id: "chart", name: "AJ", role: "CHARTS", color: "#4dabff", sprite: "room-charts.png", job: "Reads trend, VWAP and levels, then builds the entry, stop and target." },
    { id: "vet", name: "Tim", role: "RISK", color: "#3dffa2", sprite: "room-risk.png", job: "Checks every plan against the hard risk rules. He can block a trade; he cannot change a limit." },
    { id: "chief", name: "Elijah", role: "DECISION", color: "#ff9f43", sprite: "room-decision.png", job: "Makes the final BUY / SELL / SKIP call and has to state the flaws he sees." },
  ];
  const BY_ID = Object.fromEntries(BOTS.map((b) => [b.id, b]));
  const STAGE_BOT = { VOLUME_SCANNER: 0, NEWS_CATALYST: 2, TACTICIAN: 4, RISK_GATE: 4, SKEPTIC_VERDICT: 5 };
  const ART = "/static/art/blobs/";

  // ---------------------------------------------------------------- helpers
  const S = () => window.deskState || {};
  const num = (v, d) => { const x = Number(v); return Number.isFinite(x) ? x : (d || 0); };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const clip = (s, n) => { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
  const signed = (v, d) => (num(v) >= 0 ? "+" : "−") + Math.abs(num(v)).toFixed(d == null ? 2 : d);
  const money = (v, whole) => (num(v) < 0 ? "−$" : "$") + Math.abs(num(v)).toLocaleString("en-US", { minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: whole ? 0 : 2 });
  const cls = (v) => (num(v) >= 0 ? "ar-pos" : "ar-neg");
  const hhmm = (d) => new Date(d).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  const reduced = () => Boolean(window.floorReducedMotion) || document.body.classList.contains("reduced-motion");
  function setHtml(node, html) { if (node && node._h !== html) { node._h = html; node.innerHTML = html; return true; } return false; }

  // ---------------------------------------------------------------- DOM
  const arena = document.createElement("main");
  arena.id = "arena";
  arena.setAttribute("aria-label", "Dusk Circuit trading arena");
  arena.innerHTML = `
    <canvas class="ar-sky" aria-hidden="true"></canvas>
    <section class="ar-panel ar-left" aria-label="Bot to bot relay feed">
      <div class="ar-head"><h2>RELAY FEED</h2><small>what the bots tell each other</small></div>
      <ol class="ar-feed" id="ar-feed"></ol>
    </section>
    <section class="ar-center">
      <div class="ar-panel ar-screen">
        <div class="ar-screen-head">
          <span class="ar-sym" id="ar-sym">—</span>
          <span class="ar-px" id="ar-px"></span>
          <span class="ar-chg" id="ar-chg"></span>
          <span class="ar-stage" id="ar-stage"></span>
          <span class="ar-chips" id="ar-chips"></span>
        </div>
        <div class="ar-chart-wrap">
          <canvas class="ar-chart" id="ar-chart" aria-label="Candlestick chart of the stock on the big screen"></canvas>
          <div class="ar-stamp" id="ar-stamp" hidden></div>
        </div>
      </div>
      <div class="ar-track" id="ar-track">
        <div class="ar-rail" aria-hidden="true"></div>
        <div class="ar-packet" id="ar-packet" aria-hidden="true"></div>
        ${BOTS.map((b, i) => `
          <button type="button" class="ar-pod idle" data-bot="${b.id}" style="--bot:${b.color};--d:${(-i * 0.43).toFixed(2)}s" aria-label="Open ${b.name}, ${b.role.toLowerCase()} bot">
            <span class="ar-say"><span class="off"><q></q></span></span>
            <span class="ar-body"><img class="ar-sprite" src="${ART}${b.sprite}?v=24" alt="" /></span>
            <span class="ar-plate"><strong>${b.name.toUpperCase()}</strong><em>${b.role}</em><i><span class="ar-led"></span><span data-r="status">—</span></i></span>
          </button>`).join("")}
      </div>
    </section>
    <section class="ar-right">
      <div class="ar-panel ar-score">
        <div class="ar-head"><h2>SCOREBOARD</h2><small id="ar-mode"></small></div>
        <div class="ar-tiles" id="ar-tiles"></div>
        <div class="ar-meters" id="ar-meters"></div>
      </div>
      <div class="ar-panel ar-lab">
        <div class="ar-head"><h2>STRATEGY LAB</h2><small>practice record · no real orders</small></div>
        <div class="ar-lab-body" id="ar-lab"><p class="ar-empty">Loading the playbook…</p></div>
        <p class="ar-note" id="ar-note"></p>
      </div>
    </section>
    <footer class="ar-panel ar-tape" aria-label="Recent decisions">
      <h2>LAST CALLS</h2>
      <div class="ar-tape-list" id="ar-tape"></div>
    </footer>
    <aside class="ar-panel ar-dossier" id="ar-dossier" hidden role="dialog" aria-modal="false" aria-labelledby="ar-dos-name"></aside>`;
  tape.insertAdjacentElement("afterend", arena);

  const $ = (id) => document.getElementById(id);
  const pods = Object.fromEntries(Array.from(arena.querySelectorAll(".ar-pod")).map((p) => [p.dataset.bot, p]));

  // view toggle (new arena is the default; the pixel room stays one click away)
  const actions = document.querySelector(".header-actions");
  const toggle = document.createElement("button");
  toggle.type = "button"; toggle.className = "action-btn"; toggle.id = "arena-toggle";
  function setView(on) {
    document.body.classList.toggle("arena-on", on);
    toggle.textContent = on ? "Classic" : "Arena";
    toggle.title = on ? "Switch to the classic pixel room" : "Switch to the Dusk Circuit arena";
    try { localStorage.setItem("deskView", on ? "arena" : "classic"); } catch (e) { /* private mode */ }
    window.dispatchEvent(new Event("resize"));
  }
  toggle.addEventListener("click", () => setView(!document.body.classList.contains("arena-on")));
  if (actions) actions.insertBefore(toggle, actions.firstChild);
  let stored = null;
  try { stored = localStorage.getItem("deskView"); } catch (e) { /* ignore */ }
  setView(stored !== "classic");

  // ---------------------------------------------------------------- sky
  const sky = arena.querySelector(".ar-sky");
  const sctx = sky.getContext("2d");
  let skyW = 0, skyH = 0;
  const stars = Array.from({ length: 150 }, (_, i) => ({ x: (i * 0.6180339) % 1, y: ((i * 0.3819) % 1) * 0.58, p: i * 1.7, s: 0.6 + ((i * 7) % 10) / 10 }));
  function ridge(seed, amp, base) {
    const pts = [];
    for (let i = 0; i <= 48; i++) {
      const x = i / 48;
      const yv = Math.sin(x * 9 + seed) * 0.5 + Math.sin(x * 23 + seed * 2.1) * 0.3 + Math.sin(x * 51 + seed * 0.7) * 0.2;
      const valley = 0.35 + 0.65 * Math.min(1, Math.abs(x - 0.5) * 2.6); // lower in the middle so the sun shows
      pts.push([x, base - Math.max(0, yv + 0.55) * amp * valley]);
    }
    return pts;
  }
  const RIDGE_FAR = ridge(1.3, 0.11, 0.6), RIDGE_NEAR = ridge(4.1, 0.065, 0.6);
  function sizeSky() {
    const r = arena.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    skyW = Math.max(1, Math.round(r.width * dpr)); skyH = Math.max(1, Math.round(r.height * dpr));
    if (sky.width !== skyW || sky.height !== skyH) { sky.width = skyW; sky.height = skyH; }
  }
  function drawSky(t) {
    const w = skyW, h = skyH, c = sctx, hz = h * 0.6;
    let g = c.createLinearGradient(0, 0, 0, hz);
    g.addColorStop(0, "#0a0220"); g.addColorStop(0.45, "#2a0a52"); g.addColorStop(0.82, "#8a1f78"); g.addColorStop(1, "#ff5d8f");
    c.fillStyle = g; c.fillRect(0, 0, w, hz);
    // stars
    for (const s of stars) {
      const a = 0.35 + 0.65 * Math.abs(Math.sin(t * 0.0009 * s.s + s.p));
      c.fillStyle = `rgba(255,240,255,${(a * (1 - s.y / 0.62)).toFixed(3)})`;
      const px = Math.max(1, Math.round(w / 1100 * s.s));
      c.fillRect(Math.round(s.x * w), Math.round(s.y * h), px, px);
    }
    // sun
    const cx = w * 0.5, cy = hz - h * 0.035, R = Math.min(h * 0.33, w * 0.2);
    const halo = c.createRadialGradient(cx, cy, R * 0.6, cx, cy, R * 2.3);
    halo.addColorStop(0, "rgba(255,120,150,0.42)"); halo.addColorStop(1, "rgba(255,120,150,0)");
    c.fillStyle = halo; c.fillRect(0, 0, w, hz);
    c.save();
    c.beginPath();
    const bands = 8, drift = reduced() ? 0 : (t * 0.00005) % 1;
    let top = cy - R;
    for (let i = 0; i < bands; i++) {                // horizontal cuts, thicker toward the horizon
      const f = (i + drift) / bands;
      const y0 = cy - R * 0.2 + Math.pow(f, 1.25) * R * 1.2;
      c.rect(cx - R, top, 2 * R, Math.max(0, y0 - top));
      top = y0 + R * (0.008 + f * 0.085);
    }
    c.rect(cx - R, top, 2 * R, Math.max(0, hz - top));
    c.clip();
    g = c.createLinearGradient(0, cy - R, 0, cy + R * 0.3);
    g.addColorStop(0, "#fff27a"); g.addColorStop(0.5, "#ff9a3d"); g.addColorStop(1, "#ff2e88");
    c.fillStyle = g; c.beginPath(); c.arc(cx, cy, R, 0, Math.PI * 2); c.fill();
    c.restore();
    // ridges
    [[RIDGE_FAR, "#2b0b55", "rgba(255,93,143,0.55)"], [RIDGE_NEAR, "#140430", "rgba(45,226,230,0.7)"]].forEach(([pts, fill, line]) => {
      c.beginPath(); c.moveTo(0, hz);
      pts.forEach(([x, y]) => c.lineTo(x * w, y * h));
      c.lineTo(w, hz); c.closePath(); c.fillStyle = fill; c.fill();
      c.beginPath(); pts.forEach(([x, y], i) => (i ? c.lineTo(x * w, y * h) : c.moveTo(x * w, y * h)));
      c.strokeStyle = line; c.lineWidth = Math.max(1, w / 1400); c.stroke();
    });
    // floor
    g = c.createLinearGradient(0, hz, 0, h);
    g.addColorStop(0, "#2a0750"); g.addColorStop(0.35, "#12032c"); g.addColorStop(1, "#070118");
    c.fillStyle = g; c.fillRect(0, hz, w, h - hz);
    const fh = h - hz, lw = Math.max(1, w / 1300);
    c.lineWidth = lw;
    for (let i = -26; i <= 26; i++) {               // lines converging on the horizon
      const xb = cx + i * (w / 14);
      c.strokeStyle = `rgba(45,226,230,${(0.5 - Math.abs(i) * 0.012).toFixed(3)})`;
      c.beginPath(); c.moveTo(cx + i * (w / 150), hz); c.lineTo(xb, h); c.stroke();
    }
    const scroll = reduced() ? 0 : (t * 0.00028) % 1;
    for (let i = 0; i < 15; i++) {                  // lines sliding toward the viewer
      const f = (i + scroll) / 15, y = hz + Math.pow(f, 2.4) * fh;
      c.strokeStyle = `rgba(255,61,154,${(0.18 + f * 0.6).toFixed(3)})`;
      c.lineWidth = lw * (0.6 + f * 1.6);
      c.beginPath(); c.moveTo(0, y); c.lineTo(w, y); c.stroke();
    }
    g = c.createLinearGradient(0, hz - 2, 0, hz + fh * 0.16);
    g.addColorStop(0, "rgba(255,160,200,0.9)"); g.addColorStop(0.12, "rgba(255,61,154,0.45)"); g.addColorStop(1, "rgba(255,61,154,0)");
    c.fillStyle = g; c.fillRect(0, hz - 2, w, fh * 0.16);
  }
  let lastSky = 0;
  function skyLoop(t) {
    window.requestAnimationFrame(skyLoop);
    if (document.hidden || !document.body.classList.contains("arena-on")) return;
    if (t - lastSky < (reduced() ? 2000 : 33)) return;
    lastSky = t;
    drawSky(reduced() ? 0 : t);
  }

  // ---------------------------------------------------------------- chart
  // Same source order as the classic wall chart: the pipeline's own candles when it is
  // working a stock, otherwise the watchlist feed (which also has bars after hours).
  function screenPick() {
    const st = S(), ms = st.market_screen || {}, pipe = st.active_pipeline || {};
    const tape = String(st.tape_symbol || "").toUpperCase();
    const own = (st.candles || []).filter((b) => num(b.high) > 0);
    const working = pipe.stage && pipe.stage !== "IDLE" && pipe.symbol && own.length >= 2;
    if (working && tape) return { sym: tape, bars: own };
    const sym = String(ms.active_symbol || tape || pipe.symbol || "QQQ").toUpperCase();
    let bars = (ms.bars || {})[sym];
    if (!(bars && bars.length) && String(ms.active_symbol || "").toUpperCase() === sym) bars = ms.active_bars;
    if (!(bars && bars.length) && tape === sym) bars = own;
    return { sym, bars: (bars || []).filter((b) => num(b.high) > 0) };
  }
  const chart = $("ar-chart");
  function drawChart() {
    const box = chart.parentElement.getBoundingClientRect();
    if (box.width < 20 || box.height < 20) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const W = Math.round(box.width * dpr), H = Math.round(box.height * dpr);
    if (chart.width !== W || chart.height !== H) { chart.width = W; chart.height = H; }
    const c = chart.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = box.width, h = box.height;
    c.clearRect(0, 0, w, h);
    const st = S(), pipe = st.active_pipeline || {};
    const pick = screenPick(), bars = pick.bars.slice(-64);
    const fs = Math.max(10, Math.min(15, h / 26));
    c.font = `500 ${fs}px "JetBrains Mono", monospace`;
    if (bars.length < 2) {
      c.fillStyle = "#b3a3d6"; c.textAlign = "center";
      c.fillText("Waiting for candles on this stock", w / 2, h / 2);
      return;
    }
    const padL = 10, padR = fs * 5.4, padT = fs * 1.2, padB = fs * 1.9;
    let lo = Math.min(...bars.map((b) => num(b.low))), hi = Math.max(...bars.map((b) => num(b.high)));
    const span0 = Math.max(hi - lo, hi * 0.002);
    const plan = pipe.plan && pipe.plan.symbol === pick.sym ? pipe.plan : null;
    const levels = plan ? [["TARGET", num(plan.take_profit), "#3dffa2"], ["ENTRY", num(plan.entry_price), "#2de2e6"], ["STOP", num(plan.stop_loss), "#ff4d6d"]].filter((l) => l[1] > 0) : [];
    levels.forEach((l) => { // let levels widen the view, but never squash the candles
      if (l[1] > hi) hi = Math.min(l[1], hi + span0 * 0.6);
      if (l[1] < lo) lo = Math.max(l[1], lo - span0 * 0.6);
    });
    const span = (hi - lo) || 1; lo -= span * 0.06; hi += span * 0.06;
    const X = (i) => padL + (i + 0.5) * ((w - padL - padR) / bars.length);
    const Y = (p) => padT + (hi - p) / (hi - lo) * (h - padT - padB);
    const lastY = Y(num(bars[bars.length - 1].close));
    // grid + price axis (a label that would sit under the last-price tag is skipped)
    c.textAlign = "left"; c.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const p = lo + (hi - lo) * (i / 4), y = Y(p);
      c.strokeStyle = "rgba(179,163,214,0.14)"; c.lineWidth = 1;
      c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
      if (Math.abs(y - lastY) > fs * 1.5) { c.fillStyle = "#b3a3d6"; c.fillText(p.toFixed(2), w - padR + 8, y); }
    }
    // time axis
    c.textAlign = "center"; c.textBaseline = "alphabetic";
    const step = Math.ceil(bars.length / 7);
    bars.forEach((b, i) => { if (i % step === Math.floor(step / 2) && b.time) { c.fillStyle = "#b3a3d6"; c.fillText(String(b.time), X(i), h - fs * 0.5); } });
    // VWAP (running, from the bars shown)
    let pv = 0, vol = 0;
    c.beginPath();
    bars.forEach((b, i) => {
      const v = num(b.volume) || 1; pv += (num(b.high) + num(b.low) + num(b.close)) / 3 * v; vol += v;
      const y = Y(pv / vol); if (i) c.lineTo(X(i), y); else c.moveTo(X(i), y);
    });
    c.strokeStyle = "#ffb347"; c.lineWidth = 1.6; c.setLineDash([]); c.stroke();
    c.fillStyle = "#ffb347"; c.textAlign = "left"; c.fillText("VWAP", padL + 4, Math.max(padT + fs, Math.min(h - padB - 4, Y(pv / vol) - 6)));
    // candles
    const bw = Math.max(2, Math.min(18, (w - padL - padR) / bars.length * 0.62));
    bars.forEach((b, i) => {
      const up = num(b.close) >= num(b.open), col = up ? "#3dffa2" : "#ff4d6d", x = X(i);
      c.strokeStyle = col; c.lineWidth = Math.max(1, bw / 7);
      c.beginPath(); c.moveTo(x, Y(num(b.high))); c.lineTo(x, Y(num(b.low))); c.stroke();
      const y0 = Y(Math.max(num(b.open), num(b.close))), y1 = Y(Math.min(num(b.open), num(b.close)));
      c.fillStyle = col; c.shadowColor = col; c.shadowBlur = 6;
      c.fillRect(x - bw / 2, y0, bw, Math.max(1.5, y1 - y0));
      c.shadowBlur = 0;
    });
    // plan levels
    levels.forEach(([label, p, col]) => {
      if (p < lo || p > hi) return;
      const y = Y(p);
      c.strokeStyle = col; c.lineWidth = 1.2; c.setLineDash([6, 5]);
      c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke(); c.setLineDash([]);
      const text = `${label} ${p.toFixed(2)}`; c.textAlign = "left"; c.textBaseline = "middle";
      const tw = c.measureText(text).width + 10;
      c.fillStyle = "rgba(11,2,33,0.9)"; c.fillRect(padL + 46, y - fs * 0.7, tw, fs * 1.4);
      c.fillStyle = col; c.fillText(text, padL + 51, y);
    });
    // last price tag
    const last = num(bars[bars.length - 1].close), ly = Y(last);
    c.fillStyle = "#2de2e6"; c.fillRect(w - padR + 2, ly - fs * 0.75, padR - 4, fs * 1.5);
    c.fillStyle = "#0b0221"; c.textAlign = "left"; c.textBaseline = "middle";
    c.font = `700 ${fs}px "JetBrains Mono", monospace`; c.fillText(last.toFixed(2), w - padR + 8, ly);
  }

  // ---------------------------------------------------------------- renderers
  function activeIndex() {
    const st = S(), pipe = st.active_pipeline || {};
    if (!(st.account || {}).market_open && st.mode !== "DEMO") return -1;
    const idx = STAGE_BOT[String(pipe.stage || "").toUpperCase()];
    return idx == null ? -1 : idx;
  }

  let lastActive = -1, packetTimer = 0;
  function firePacket(from, to) {
    const p = $("ar-packet");
    if (!p || reduced() || from === to || from < 0 || to < 0) return;
    window.clearTimeout(packetTimer);
    const at = (i) => (8.333 + i * 16.667) + "%";
    p.style.transition = "none"; p.style.left = at(from); p.style.setProperty("--c", BOTS[to].color); p.style.opacity = "1";
    void p.offsetWidth;
    p.style.transition = ""; p.style.left = at(to);
    packetTimer = window.setTimeout(() => { p.style.opacity = "0"; }, 560);
  }

  function renderPods() {
    const st = S(), live = st.live_desks || {}, active = activeIndex();
    const all = typeof window.crewCommsAll === "function" ? window.crewCommsAll() : [];
    BOTS.forEach((b, i) => {
      const pod = pods[b.id];
      const desk = live[b.id] || {};
      const m = typeof window.floorDeskMetric === "function" ? window.floorDeskMetric(b.id) : { status: "", metric: "" };
      const err = desk.agent_status === "ERROR";
      const closed = st.account && !st.account.market_open && st.mode !== "DEMO";
      const state = err ? "err" : (closed ? "idle" : (i === active ? "active" : "ready"));
      pod.className = "ar-pod " + state + (pod.classList.contains("talk") ? " talk" : "");
      const statusText = err ? `<b class="ar-errbadge">ERROR</b> output failed checks` : closed ? "Market closed" : esc(clip(m.metric || m.status || "ready", 26));
      setHtml(pod.querySelector('[data-r="status"]'), statusText);
      const mine = all.find((cm) => cm.from === b.id);
      const said = mine && Date.now() - new Date(mine.at).getTime() < 45000 ? clip(mine.text, 80) : "";
      const bubble = pod.querySelector(".ar-say span");
      if (bubble._t !== said) {
        bubble._t = said; bubble.firstChild.textContent = said; bubble.classList.toggle("off", !said);
        if (said) { pod.classList.remove("talk"); void pod.offsetWidth; pod.classList.add("talk"); }
      }
    });
    if (active !== lastActive) {
      if (active > lastActive && lastActive >= 0) firePacket(lastActive, active);
      else if (active >= 0) firePacket(Math.max(0, active - 1), active);
      lastActive = active;
    }
  }

  let feedKey = "";
  function renderFeed() {
    const all = (typeof window.crewCommsAll === "function" ? window.crewCommsAll() : []).slice(0, 16);
    const key = all.length + "|" + (all[0] ? all[0].text + all[0].at : "");
    if (key === feedKey) return;
    const fresh = feedKey !== "";
    feedKey = key;
    const list = $("ar-feed");
    if (!all.length) { list.innerHTML = `<li class="ar-empty">Quiet for now. Messages appear here as the bots hand work to each other.</li>`; return; }
    list.innerHTML = all.map((cm, i) => {
      const b = BY_ID[cm.from] || { name: "Desk", color: "#2de2e6" };
      const to = cm.to === "wall" ? "big screen" : cm.to === "desk" ? "desk" : (BY_ID[cm.to] || {}).name || "";
      return `<li class="ar-msg kind-${esc(cm.kind || "info")}${fresh && i === 0 ? " new" : ""}" style="--bot:${b.color}"><header><b>${esc(b.name)}</b>${to ? `<span class="to">to ${esc(to)}</span>` : ""}<time>${hhmm(cm.at)}</time></header><p>${esc(cm.text)}</p></li>`;
    }).join("");
  }

  let stampKey = "";
  function renderScreen() {
    const st = S(), pipe = st.active_pipeline || {}, pick = screenPick(), sym = pick.sym;
    const row = ((st.market_screen || {}).tickers || []).find((t) => t.symbol === sym) || {};
    const an = pipe.anomaly && pipe.anomaly.symbol === sym ? pipe.anomaly : {};
    const bars = pick.bars;
    const px = num(an.price) || num(row.price) || (bars.length ? num(bars[bars.length - 1].close) : 0);
    const chg = an.change_pct != null ? num(an.change_pct) : num(row.change_pct);
    $("ar-sym").textContent = sym;
    $("ar-px").textContent = px ? "$" + px.toFixed(2) : "";
    const chgEl = $("ar-chg"); chgEl.textContent = px ? signed(chg) + "%" : ""; chgEl.className = "ar-chg " + cls(chg);
    const closed = st.account && !st.account.market_open && st.mode !== "DEMO";
    const stageNames = { VOLUME_SCANNER: "Aiden found a mover", NEWS_CATALYST: "Cray is checking the news", TACTICIAN: "AJ is building the plan", SKEPTIC_VERDICT: "Elijah made the call" };
    $("ar-stage").textContent = closed ? "Market closed · bots idle until 9:30 AM ET" : (stageNames[String(pipe.stage || "").toUpperCase()] || "Scanning");
    const matches = pipe.symbol === sym ? (pipe.playbook || []) : [];
    setHtml($("ar-chips"), matches.length
      ? matches.map((m) => `<span class="ar-chip${m.clean ? "" : " trap"}" title="${esc((m.trap_labels || []).join(" · ") || "No known failure mode present")}">${esc(m.name)} · ${m.clean ? "clean" : (m.traps.length + (m.traps.length === 1 ? " trap" : " traps"))}</span>`).join("")
      : (pipe.playbook ? `<span class="ar-chip none">no playbook match</span>` : ""));
    // verdict stamp for the stock on screen
    const d = (st.decisions || []).find((x) => x.symbol === sym);
    const stamp = $("ar-stamp");
    if (d && d.verdict && Date.now() - new Date(d.timestamp).getTime() < 10 * 60000) {
      const cmd = String(d.verdict.command || "SKIP").toUpperCase();
      const key = d.id + cmd;
      stamp.hidden = false;
      setHtml(stamp, `${esc(cmd)} ${esc(sym)}<small>Elijah · ${num(d.verdict.confidence)}% confident${d.execution && d.execution.executed ? " · order placed" : ""}</small>`);
      stamp.className = "ar-stamp " + (cmd === "BUY" ? "buy" : cmd === "SELL" ? "sell" : "skip") + (key !== stampKey && !reduced() ? " pop" : "");
      stampKey = key;
    } else { stamp.hidden = true; }
  }

  function renderScore() {
    const st = S(), a = st.account || {}, stats = st.stats || {}, ls = st.learning_summary || {};
    const wins = num(stats.wins), losses = num(stats.losses), total = wins + losses;
    $("ar-mode").textContent = (st.mode === "LIVE" ? "LIVE MONEY" : st.mode === "DEMO" ? "DEMO DATA" : "PAPER MONEY") + " · " + (a.market_open ? "MARKET OPEN" : "MARKET CLOSED");
    setHtml($("ar-tiles"), `
      <div class="ar-tile"><span>EQUITY</span><b>${money(a.equity, true)}</b><small>${(a.open_positions || []).length} open</small></div>
      <div class="ar-tile"><span>TODAY</span><b class="${cls(a.day_pnl)}">${num(a.day_pnl) >= 0 ? "+" : ""}${money(a.day_pnl, Math.abs(num(a.day_pnl)) >= 1000)}</b><small class="${cls(a.day_pnl_pct)}">${signed(a.day_pnl_pct)}%</small></div>
      <div class="ar-tile"><span>WINS · LOSSES</span><b>${wins} · ${losses}</b><small>${total ? Math.round(wins / total * 100) + "% win rate" : "no closed trades"}</small></div>`);
    const lossUsed = Math.max(0, -num(a.day_pnl_pct)), n = num(ls.journal_trade_count), need = num(ls.min_sample_size, 50);
    setHtml($("ar-meters"), `
      <div class="ar-meter"><span>Daily loss limit</span><span class="ar-bar${lossUsed >= 2 ? " warn" : ""}"><i style="width:${Math.min(100, lossUsed / 3 * 100).toFixed(1)}%"></i></span><b>${lossUsed.toFixed(2)} / 3%</b></div>
      <div class="ar-meter"><span>Trades logged</span><span class="ar-bar"><i style="width:${Math.min(100, n / need * 100).toFixed(1)}%"></i></span><b>${n} / ${need}</b></div>`);
  }

  let playbook = null;
  function renderLab() {
    const body = $("ar-lab");
    if (!playbook || !playbook.strategies) return;
    const pipe = S().active_pipeline || {};
    const now = new Set((pipe.playbook || []).map((m) => m.strategy_id));
    const need = num(playbook.min_sample_size, 50);
    const rows = playbook.strategies.map((s) => {
      const st = s.stats || {}, grade = String(s.evidence || "?").charAt(0);
      const rec = st.closed ? `<span class="ar-rec ${cls(st.expectancy_r)}">${signed(st.expectancy_r)}R</span>` : `<span class="ar-rec" style="color:var(--ar-dim)">no results</span>`;
      const part = (label, b) => b && b.closed ? `<span>${label} <b class="${cls(b.expectancy_r)}">${signed(b.expectancy_r)}R</b> (${b.wins}W ${b.losses}L)</span>` : "";
      const split = part("Clean", st.clean) + part("With traps", st.trapped);
      return `<div class="ar-strat${now.has(s.id) ? " match" : ""}">
        <div class="ar-strat-top"><span class="ar-grade g-${esc(grade)}" title="Public evidence grade: ${esc(s.evidence)}">${esc(grade)}</span><strong>${esc(s.name)}</strong>${now.has(s.id) ? `<span class="now">ON SCREEN</span>` : ""}${rec}</div>
        <p class="ar-claim" title="${esc(s.source)}"><b>Posted claim:</b> ${esc(s.claimed)}</p>
        <div class="ar-strat-row"><span class="ar-bar"><i style="width:${Math.min(100, num(st.closed) / need * 100).toFixed(1)}%"></i></span><span>${num(st.wins)}W ${num(st.losses)}L · ${num(st.closed)} / ${need} closed${st.open ? ` · ${st.open} open` : ""}</span></div>
        ${split ? `<div class="ar-split">${split}</div>` : ""}
      </div>`;
    }).join("");
    const lessons = (playbook.lessons || []).slice(0, 4);
    const lessonHtml = lessons.length
      ? lessons.map((l) => `<div class="ar-lesson">${esc(l.text)}<small>${l.eligible ? "Enough data to act on" : `Early read: ${l.closed} of ${need} signals`}${l.vs_clean_r != null ? ` · ${signed(l.vs_clean_r)}R vs clean setups` : ""}</small></div>`).join("")
      : `<p class="ar-empty" style="padding:0.3em 0.2em">No lessons yet. A mistake pattern shows up here after 3 practice signals with it have closed.</p>`;
    setHtml(body, rows + `<h3 class="ar-sub">LESSONS FROM MISTAKES</h3>` + lessonHtml);
    setHtml($("ar-note"), `Grades rate the public evidence (B replicated, C self-reported, D unverified). The desk's own record counts only after <b>${need}</b> closed signals. Bots see this in their prompts: <b>${playbook.live_context ? "ON" : "OFF"}</b> (only you can switch it).`);
  }
  async function loadPlaybook() {
    try {
      const r = await fetch("/api/playbook", { cache: "no-store" });
      if (r.ok) { playbook = await r.json(); renderLab(); }
    } catch (e) { /* keep last good */ }
  }

  function renderTape() {
    const ds = (S().decisions || []).slice(0, 9);
    setHtml($("ar-tape"), ds.length ? ds.map((d) => {
      const cmd = String((d.verdict || {}).command || "SKIP").toUpperCase();
      const col = cmd === "BUY" ? "#3dffa2" : cmd === "SELL" ? "#ff4d6d" : "#ffb347";
      const placed = d.execution && d.execution.executed;
      return `<div class="ar-dec" style="--c:${col}"><span>${hhmm(d.timestamp)}</span><b>${esc(cmd)} ${esc(d.symbol)}</b><span>${num((d.verdict || {}).confidence)}% · ${num((d.plan || {}).risk_reward_ratio).toFixed(1)}R${placed ? " · order placed" : ""}</span></div>`;
    }).join("") : `<span class="ar-empty" style="padding:0">No calls yet this session.</span>`);
  }

  // ---------------------------------------------------------------- dossier
  let dossierId = null;
  function renderDossier() {
    const node = $("ar-dossier");
    if (!dossierId) { node.hidden = true; return; }
    const b = BY_ID[dossierId], st = S(), pipe = st.active_pipeline || {};
    const m = typeof window.floorDeskMetric === "function" ? window.floorDeskMetric(b.id) : {};
    const said = typeof window.crewCommsFor === "function" ? window.crewCommsFor(b.id, 6) : [];
    const kv = [];
    const an = pipe.anomaly, cat = pipe.catalyst, plan = pipe.plan, v = pipe.verdict, rc = pipe.risk_check;
    if (b.id === "size" && an) kv.push(["Stock", an.symbol], ["Relative volume", num(an.relative_volume).toFixed(1) + "x normal"], ["Move today", signed(an.change_pct) + "%"], ["Score", num(an.anomaly_score) + " / 100"]);
    if (b.id === "news" && cat) kv.push(["Catalyst", cat.catalyst_category], ["Verified", cat.is_verified_catalyst ? "Yes" : "No"], ["News tone", signed(cat.sentiment_score)], ["Freshest headline", num(cat.freshness_minutes) + " min old"]);
    if (b.id === "social") kv.push(["Crowd mood", (typeof window.floorSentiment === "function" ? window.floorSentiment() : "—") + " / 100"]);
    if (b.id === "chart" && plan) kv.push(["Plan", plan.direction + " " + plan.symbol], ["Entry", "$" + num(plan.entry_price).toFixed(2)], ["Stop", "$" + num(plan.stop_loss).toFixed(2)], ["Target", "$" + num(plan.take_profit).toFixed(2)], ["Reward to risk", num(plan.risk_reward_ratio).toFixed(2)]);
    if (b.id === "vet") { if (rc) kv.push(["Risk check", rc.approved ? "Approved" : "Blocked"]); if (plan) kv.push(["Risk on this trade", (num(plan.risk_pct_of_equity)).toFixed(2) + "% of equity"]); kv.push(["Limits", "1% per trade · 3% per day"]); }
    if (b.id === "chief" && v) kv.push(["Call", v.command + " " + v.symbol], ["Confidence", num(v.confidence) + "%"], ["Flaws named", String((v.flaws_identified || []).length)]);
    node.style.setProperty("--bot", b.color);
    setHtml(node, `
      <div class="ar-dos-top"><img src="${ART}${b.sprite}?v=24" alt="" /><div><h2 id="ar-dos-name">${esc(b.name.toUpperCase())}</h2><p>${esc(b.role)} · ${esc(clip(m.status || "", 20))}</p></div><button type="button" class="ar-x" id="ar-dos-x" aria-label="Close">×</button></div>
      <div class="ar-dos-body">
        <div><h3>JOB</h3><p>${esc(b.job)}</p></div>
        <div><h3>RIGHT NOW</h3>${kv.length ? `<dl class="ar-kv">${kv.map(([k, val]) => `<dt>${esc(k)}</dt><dd>${esc(val)}</dd>`).join("")}</dl>` : `<p>${esc(m.metric || "Waiting for the next stock.")}</p>`}</div>
        ${b.id === "chief" && v && v.reasoning ? `<div><h3>REASONING</h3><p>${esc(clip(v.reasoning, 420))}</p></div>` : ""}
        <div><h3>RECENT MESSAGES</h3>${said.length ? `<ul>${said.map((cm) => `<li>${esc(clip(cm.text, 160))}</li>`).join("")}</ul>` : `<p>Nothing said yet.</p>`}</div>
        <button type="button" class="ar-btn" id="ar-dos-open">OPEN ${esc(b.name.toUpperCase())}'S FULL STATION</button>
      </div>`);
    node.hidden = false;
  }
  arena.addEventListener("click", (e) => {
    const pod = e.target.closest(".ar-pod");
    if (pod) { dossierId = dossierId === pod.dataset.bot ? null : pod.dataset.bot; renderDossier(); return; }
    if (e.target.closest("#ar-dos-x")) { dossierId = null; renderDossier(); return; }
    if (e.target.closest("#ar-dos-open") && typeof window.floorOpenZoom === "function") { window.floorOpenZoom(dossierId); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && dossierId) { dossierId = null; renderDossier(); } });

  // ---------------------------------------------------------------- loop
  function tick() {
    if (!document.body.classList.contains("arena-on")) return;
    renderPods(); renderFeed(); renderScreen(); renderScore(); renderTape(); renderLab(); drawChart();
    if (dossierId) renderDossier();
  }
  window.addEventListener("resize", () => { sizeSky(); drawSky(reduced() ? 0 : performance.now()); drawChart(); });
  sizeSky();
  window.requestAnimationFrame(skyLoop);
  tick();
  window.setInterval(tick, 1000);
  loadPlaybook();
  window.setInterval(loadPlaybook, 8000);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { sizeSky(); tick(); });
})();
