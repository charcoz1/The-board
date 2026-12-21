/* Arena: the "Guild Hall" workspace — a medieval fantasy guild. The Tome of Tactics
 * (social-strategy playbook with the desk's practice record), the enchanted map (chart),
 * the six bots at the high table, the guild ledger, the town crier and the royal decrees.
 *
 * 100% presentation. It only READS window.deskState, the crew comms list and
 * GET /api/playbook. Nothing here gates, delays, or alters a scan, decision, or order.
 */
(function () {
  const shell = document.querySelector(".desk-shell");
  const tape = document.querySelector(".ticker-tape");
  if (!shell || !tape) return;

  const BOTS = [
    { id: "size", name: "Aiden", role: "SCOUT", title: "Ranger · scout", color: "#e8b923", sprite: "room-scout.png", job: "Ranges ahead of the guild looking for stocks moving on unusual volume, and brings the best ones back to the table." },
    { id: "news", name: "Cray", role: "NEWS", title: "Herald · news", color: "#d8404c", sprite: "room-news.png", job: "Reads the headlines and filings to check whether a real, fresh catalyst is behind the move." },
    { id: "social", name: "Alex", role: "SENTIMENT", title: "Bard · crowd mood", color: "#a05fe0", sprite: "room-sentiment.png", job: "Listens to what the crowd is saying in the taverns and how one-sided the mood is." },
    { id: "chart", name: "AJ", role: "CHARTS", title: "Mapmaker · charts", color: "#3f86e8", sprite: "room-charts.png", job: "Reads trend, VWAP and levels on the map, then draws the entry, stop and target." },
    { id: "vet", name: "Tim", role: "RISK", title: "Warden · risk", color: "#2fae62", sprite: "room-risk.png", job: "Guards the treasury. He checks every plan against the hard risk rules and can block a trade; he cannot change a limit." },
    { id: "chief", name: "Elijah", role: "DECISION", title: "King · final call", color: "#f08a2c", sprite: "room-decision.png", job: "Issues the final BUY / SELL / SKIP decree and has to state the flaws he sees." },
  ];
  // Pixel hats (12 columns wide), one per role. Letters index HAT_COL.
  const HAT_COL = { Y: "#f2c230", y: "#b8860b", R: "#c8323e", B: "#3b6fd6", b: "#274c99", G: "#2f8f4e", g: "#1f6336", S: "#c9ced6", s: "#7d8591", P: "#8a4fd0", p: "#5e3496", W: "#f4f1e6" };
  const HATS = {
    size: ["........W...", ".......WW...", "...GGGGGW...", "..GGGGGGGG..", ".GGGGGGGGGG.", "gggggggggggg"],
    news: ["..RRRRRR..W.", ".RRRRRRRRWW.", "RRRRRRRRRRW.", "YYYYYYYYYYYY"],
    social: ["....PPPP..Y.", "..PPPPPPPYY.", ".PPPPPPPPPY.", "pppppppppppp"],
    chart: ["......BB....", ".....BBB....", "....BBYB....", "....BBBB....", "...BBBBYB...", "...BYBBBB...", "..BBBBBBBB..", "YYYYYYYYYYYY", "bbbbbbbbbbbb"],
    vet: [".....RR.....", "....RRRR....", "..SSSSSSSS..", ".SSSSSSSSSS.", ".SssssssssS.", "SSSSSSSSSSSS"],
    chief: ["Y..Y.YY.Y..Y", "Y.YYYYYYYY.Y", "YYYYYYYYYYYY", "YRYYBYYBYYRY", "yyyyyyyyyyyy"],
  };
  function hatSvg(id) {
    const rows = HATS[id] || [];
    let cells = "";
    rows.forEach((row, y) => { for (let x = 0; x < row.length; x++) { const col = HAT_COL[row[x]]; if (col) cells += `<rect x="${x}" y="${y}" width="1.03" height="1.03" fill="${col}"/>`; } });
    return `<svg class="ar-hat" viewBox="0 0 12 ${rows.length}" aria-hidden="true">${cells}</svg>`;
  }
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
  arena.setAttribute("aria-label", "Guild hall trading floor");
  arena.innerHTML = `
    <section class="ar-panel ar-lab" aria-label="Tome of Tactics: strategy practice record">
      <div class="ar-head"><h2>TOME OF TACTICS</h2><small>ranked by years of history · no real orders</small></div>
      <div class="ar-lab-body" id="ar-lab"><p class="ar-empty">Opening the tome…</p></div>
      <p class="ar-note" id="ar-note"></p>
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
          <canvas class="ar-chart" id="ar-chart" aria-label="Candlestick chart of the stock on the enchanted map"></canvas>
          <div class="ar-stamp" id="ar-stamp" hidden></div>
        </div>
      </div>
      <div class="ar-hall" aria-label="The six bots at the high table">
        <canvas class="ar-sky" aria-hidden="true"></canvas>
        <div class="ar-table" aria-hidden="true"></div>
        <div class="ar-rail" aria-hidden="true"></div>
        <div class="ar-packet" id="ar-packet" aria-hidden="true"></div>
        <div class="ar-track" id="ar-track">
          ${BOTS.map((b, i) => `
            <button type="button" class="ar-pod idle" data-bot="${b.id}" style="--bot:${b.color};--d:${(-i * 0.43).toFixed(2)}s" aria-label="Open ${b.name}, ${b.role.toLowerCase()} bot">
              <span class="ar-say"><span class="off"><q></q></span></span>
              <span class="ar-body"><span class="ar-fig"><img class="ar-sprite" src="${ART}${b.sprite}?v=31" alt="" />${hatSvg(b.id)}</span></span>
              <span class="ar-rune"><i></i></span>
              <span class="ar-plate"><strong>${b.name.toUpperCase()}</strong><em>${b.title}</em><i><span class="ar-led"></span><span data-r="status">—</span></i></span>
            </button>`).join("")}
        </div>
      </div>
    </section>
    <section class="ar-right">
      <div class="ar-panel ar-score">
        <div class="ar-head"><h2>GUILD LEDGER</h2><small id="ar-mode"></small></div>
        <div class="ar-tiles" id="ar-tiles"></div>
        <div class="ar-meters" id="ar-meters"></div>
        <div class="ar-hold" id="ar-hold"></div>
      </div>
      <div class="ar-panel ar-left" aria-label="Town crier: what the bots tell each other">
        <div class="ar-head"><h2>TOWN CRIER</h2><small>what the bots tell each other</small></div>
        <ol class="ar-feed" id="ar-feed"></ol>
      </div>
    </section>
    <footer class="ar-panel ar-tape" aria-label="Recent decisions">
      <h2>ROYAL DECREES</h2>
      <div class="ar-tape-list" id="ar-tape"></div>
    </footer>
    <aside class="ar-panel ar-dossier" id="ar-dossier" hidden role="dialog" aria-modal="false" aria-labelledby="ar-dos-name"></aside>`;
  tape.insertAdjacentElement("afterend", arena);

  const $ = (id) => document.getElementById(id);
  const pods = Object.fromEntries(Array.from(arena.querySelectorAll(".ar-pod")).map((p) => [p.dataset.bot, p]));

  // view toggle (the guild hall is the default; the pixel room stays one click away)
  const actions = document.querySelector(".header-actions");
  const toggle = document.createElement("button");
  toggle.type = "button"; toggle.className = "action-btn"; toggle.id = "arena-toggle";
  function setView(on) {
    document.body.classList.toggle("arena-on", on);
    toggle.textContent = on ? "Classic" : "Guild";
    toggle.title = on ? "Switch to the classic pixel room" : "Switch to the guild hall";
    try { localStorage.setItem("deskView", on ? "arena" : "classic"); } catch (e) { /* private mode */ }
    window.dispatchEvent(new Event("resize"));
  }
  toggle.addEventListener("click", () => setView(!document.body.classList.contains("arena-on")));
  if (actions) actions.insertBefore(toggle, actions.firstChild);
  let stored = null;
  try { stored = localStorage.getItem("deskView"); } catch (e) { /* ignore */ }
  setView(stored !== "classic");

  // ---------------------------------------------------------------- hall scene
  const sky = arena.querySelector(".ar-sky");
  const sctx = sky.getContext("2d");
  let skyW = 0, skyH = 0;
  const stars = Array.from({ length: 40 }, (_, i) => ({ x: (i * 0.6180339) % 1, y: (i * 0.3819) % 1, p: i * 1.7 }));
  const embers = Array.from({ length: 22 }, (_, i) => ({ torch: i % 2, phase: (i * 0.137) % 1, speed: 0.00009 + (i % 5) * 0.00002, drift: (i * 2.3) % 6.28 }));
  function sizeSky() {
    const r = sky.parentElement.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    skyW = Math.max(1, Math.round(r.width * dpr)); skyH = Math.max(1, Math.round(r.height * dpr));
    if (sky.width !== skyW || sky.height !== skyH) { sky.width = skyW; sky.height = skyH; }
  }
  function drawSky(t) {
    const w = skyW, h = skyH, c = sctx, u = h / 100;
    let g = c.createLinearGradient(0, 0, 0, h);
    g.addColorStop(0, "#322c3b"); g.addColorStop(1, "#17141c");
    c.fillStyle = g; c.fillRect(0, 0, w, h);
    // stone blocks
    const rows = 7, bh = h / rows, bw = Math.max(40, w / 13);
    c.lineWidth = Math.max(1, u * 0.7);
    for (let r = 0; r < rows; r++) {
      const y = r * bh;
      c.strokeStyle = "rgba(0,0,0,0.45)"; c.beginPath(); c.moveTo(0, y); c.lineTo(w, y); c.stroke();
      c.strokeStyle = "rgba(255,255,255,0.045)"; c.beginPath(); c.moveTo(0, y + c.lineWidth); c.lineTo(w, y + c.lineWidth); c.stroke();
      c.strokeStyle = "rgba(0,0,0,0.38)";
      for (let x = (r % 2) * bw / 2; x < w; x += bw) { c.beginPath(); c.moveTo(x, y); c.lineTo(x, y + bh); c.stroke(); }
    }
    // arched windows with the night sky behind them (the middle one holds the moon)
    [[1 / 6, 0.82], [0.5, 1], [5 / 6, 0.82]].forEach(([fx, sc], wi) => {
      const ww = Math.min(w * 0.085, h * 0.34) * sc, wh = h * 0.47 * sc, x = fx * w - ww / 2, top = h * 0.09;
      const arch = () => { c.beginPath(); c.moveTo(x, top + wh); c.lineTo(x, top + ww / 2); c.arc(x + ww / 2, top + ww / 2, ww / 2, Math.PI, 0); c.lineTo(x + ww, top + wh); c.closePath(); };
      c.save(); arch(); c.clip();
      g = c.createLinearGradient(0, top, 0, top + wh);
      g.addColorStop(0, "#0b1738"); g.addColorStop(1, "#2c4a8c");
      c.fillStyle = g; c.fillRect(x, top, ww, wh);
      stars.forEach((s, i) => {
        if (i % 3 !== wi) return;
        const a = 0.4 + 0.6 * Math.abs(Math.sin(t * 0.001 + s.p));
        c.fillStyle = `rgba(255,250,230,${a.toFixed(2)})`;
        const px = Math.max(1, Math.round(u * 0.9));
        c.fillRect(Math.round(x + s.x * ww), Math.round(top + s.y * wh * 0.8), px, px);
      });
      if (wi === 1) {
        const mx = x + ww * 0.6, my = top + wh * 0.3, mr = ww * 0.2;
        const halo = c.createRadialGradient(mx, my, mr * 0.5, mx, my, mr * 3);
        halo.addColorStop(0, "rgba(255,246,210,0.5)"); halo.addColorStop(1, "rgba(255,246,210,0)");
        c.fillStyle = halo; c.fillRect(x, top, ww, wh);
        c.fillStyle = "#fff6d2"; c.beginPath(); c.arc(mx, my, mr, 0, Math.PI * 2); c.fill();
      }
      c.restore();
      c.strokeStyle = "#0f0c13"; c.lineWidth = Math.max(1, u * 0.9);
      c.beginPath(); c.moveTo(x + ww / 2, top); c.lineTo(x + ww / 2, top + wh); c.moveTo(x, top + wh * 0.55); c.lineTo(x + ww, top + wh * 0.55); c.stroke();
      arch(); c.strokeStyle = "#5a5266"; c.lineWidth = Math.max(2, u * 2.2); c.stroke();
    });
    // torches
    const torchY = h * 0.34;
    [1 / 3, 2 / 3].forEach((fx, i) => {
      const x = fx * w, flick = 0.86 + 0.1 * Math.sin(t * 0.011 + i * 2.1) + 0.05 * Math.sin(t * 0.033 + i);
      const glow = c.createRadialGradient(x, torchY - u * 4, u, x, torchY - u * 4, h * 0.8);
      glow.addColorStop(0, `rgba(255,170,70,${(0.42 * flick).toFixed(3)})`); glow.addColorStop(0.4, `rgba(255,130,40,${(0.14 * flick).toFixed(3)})`); glow.addColorStop(1, "rgba(255,130,40,0)");
      c.fillStyle = glow; c.fillRect(0, 0, w, h);
      c.fillStyle = "#1a0e05"; c.fillRect(x - u * 1.1, torchY, u * 2.2, u * 13);           // shaft
      c.fillStyle = "#3a2a1c"; c.fillRect(x - u * 2.6, torchY - u * 1.2, u * 5.2, u * 2.6);   // cup
      const sway = Math.sin(t * 0.008 + i * 3) * u * 0.7;
      [["#ff6a1a", 1], ["#ffb347", 0.68], ["#fff2b0", 0.36]].forEach(([col, k]) => {
        const fw = u * 3 * k, fh = u * 10.5 * k * flick, by = torchY - u * 1.2;
        c.fillStyle = col; c.beginPath(); c.moveTo(x - fw, by);
        c.bezierCurveTo(x - fw, by - fh * 0.5, x + sway * k, by - fh * 0.75, x + sway, by - fh);
        c.bezierCurveTo(x + sway * k, by - fh * 0.75, x + fw, by - fh * 0.5, x + fw, by);
        c.closePath(); c.fill();
      });
    });
    // embers
    embers.forEach((e) => {
      const p = (t * e.speed + e.phase) % 1, x = (e.torch ? 2 / 3 : 1 / 3) * w + Math.sin(p * 9 + e.drift) * u * 5;
      c.fillStyle = `rgba(255,190,90,${(0.9 * (1 - p)).toFixed(2)})`;
      const px = Math.max(1, Math.round(u * 0.8));
      c.fillRect(Math.round(x), Math.round(torchY - u * 8 - p * h * 0.3), px, px);
    });
  }
  let lastSky = 0;
  function skyLoop(t) {
    window.requestAnimationFrame(skyLoop);
    if (document.hidden || !document.body.classList.contains("arena-on")) return;
    if (t - lastSky < (reduced() ? 2000 : 40)) return;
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
    const fs = Math.max(11, Math.min(17, h / 24));
    c.font = `600 ${fs}px "Spectral", Georgia, serif`;
    if (bars.length < 2) {
      c.fillStyle = "#b9a98a"; c.textAlign = "center";
      c.fillText("The map is blank. Waiting for candles on this stock.", w / 2, h / 2);
      return;
    }
    const padL = 10, padR = fs * 5.4, padT = fs * 1.2, padB = fs * 1.9;
    let lo = Math.min(...bars.map((b) => num(b.low))), hi = Math.max(...bars.map((b) => num(b.high)));
    const span0 = Math.max(hi - lo, hi * 0.002);
    const plan = pipe.plan && pipe.plan.symbol === pick.sym ? pipe.plan : null;
    const levels = plan ? [["TARGET", num(plan.take_profit), "#5fe39a"], ["ENTRY", num(plan.entry_price), "#f6dc9a"], ["STOP", num(plan.stop_loss), "#ff6b7c"]].filter((l) => l[1] > 0) : [];
    levels.forEach((l) => { // let levels widen the view, but never squash the candles
      if (l[1] > hi) hi = Math.min(l[1], hi + span0 * 0.6);
      if (l[1] < lo) lo = Math.max(l[1], lo - span0 * 0.6);
    });
    const span = (hi - lo) || 1; lo -= span * 0.06; hi += span * 0.06;
    const X = (i) => padL + (i + 0.5) * ((w - padL - padR) / bars.length);
    const Y = (p) => padT + (hi - p) / (hi - lo) * (h - padT - padB);
    { // faint compass rose in the corner of the map
      const cr = Math.min(w, h) * 0.085, ox = w - padR - cr * 1.6, oy = h - padB - cr * 1.5;
      c.save(); c.translate(ox, oy); c.strokeStyle = "rgba(230,180,80,0.26)"; c.fillStyle = "rgba(230,180,80,0.14)"; c.lineWidth = 1;
      c.beginPath(); c.arc(0, 0, cr, 0, Math.PI * 2); c.stroke();
      for (let i = 0; i < 8; i++) {
        const len = i % 2 ? cr * 1.2 : cr * 0.55;
        c.rotate(Math.PI / 4); c.beginPath(); c.moveTo(0, -len); c.lineTo(cr * 0.13, 0); c.lineTo(-cr * 0.13, 0); c.closePath(); c.fill(); c.stroke();
      }
      c.restore();
    }
    const lastY = Y(num(bars[bars.length - 1].close));
    // grid + price axis (a label that would sit under the last-price tag is skipped)
    c.textAlign = "left"; c.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const p = lo + (hi - lo) * (i / 4), y = Y(p);
      c.strokeStyle = "rgba(230,180,80,0.13)"; c.lineWidth = 1;
      c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
      if (Math.abs(y - lastY) > fs * 1.5) { c.fillStyle = "#b9a98a"; c.fillText(p.toFixed(2), w - padR + 8, y); }
    }
    // time axis
    c.textAlign = "center"; c.textBaseline = "alphabetic";
    const step = Math.ceil(bars.length / 7);
    bars.forEach((b, i) => { if (i % step === Math.floor(step / 2) && b.time) { c.fillStyle = "#b9a98a"; c.fillText(String(b.time), X(i), h - fs * 0.5); } });
    // VWAP (running, from the bars shown)
    let pv = 0, vol = 0;
    c.beginPath();
    bars.forEach((b, i) => {
      const v = num(b.volume) || 1; pv += (num(b.high) + num(b.low) + num(b.close)) / 3 * v; vol += v;
      const y = Y(pv / vol); if (i) c.lineTo(X(i), y); else c.moveTo(X(i), y);
    });
    c.strokeStyle = "#e6b450"; c.lineWidth = 1.8; c.setLineDash([]); c.stroke();
    c.fillStyle = "#e6b450"; c.textAlign = "left"; c.fillText("VWAP", padL + 4, Math.max(padT + fs, Math.min(h - padB - 4, Y(pv / vol) - 6)));
    // candles
    const bw = Math.max(2, Math.min(18, (w - padL - padR) / bars.length * 0.62));
    bars.forEach((b, i) => {
      const up = num(b.close) >= num(b.open), col = up ? "#5fe39a" : "#ff6b7c", x = X(i);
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
      c.fillStyle = "rgba(7,16,21,0.92)"; c.fillRect(padL + 46, y - fs * 0.7, tw, fs * 1.4);
      c.fillStyle = col; c.fillText(text, padL + 51, y);
    });
    // last price tag
    const last = num(bars[bars.length - 1].close), ly = Y(last);
    c.fillStyle = "#e6b450"; c.fillRect(w - padR + 2, ly - fs * 0.75, padR - 4, fs * 1.5);
    c.fillStyle = "#2b1705"; c.textAlign = "left"; c.textBaseline = "middle";
    c.font = `700 ${fs}px "Spectral", Georgia, serif`; c.fillText(last.toFixed(2), w - padR + 8, ly);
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
      pod.className = "ar-pod " + state + (active >= 0 && i <= active ? " lit" : "") + (pod.classList.contains("talk") ? " talk" : "");
      const statusText = err ? `<b class="ar-errbadge">ERROR</b> output failed checks` : closed ? "Resting" : esc(clip(m.metric || m.status || "ready", 26));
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
    if (!all.length) { list.innerHTML = `<li class="ar-empty">The hall is quiet. Messages appear here as the bots hand work to each other.</li>`; return; }
    list.innerHTML = all.map((cm, i) => {
      const b = BY_ID[cm.from] || { name: "Desk", color: "#2de2e6" };
      const to = cm.to === "wall" ? "the map" : cm.to === "desk" ? "desk" : (BY_ID[cm.to] || {}).name || "";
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
    const stageNames = { VOLUME_SCANNER: "Aiden spotted a mover", NEWS_CATALYST: "Cray is checking the news", TACTICIAN: "AJ is drawing the plan", SKEPTIC_VERDICT: "Elijah has issued his decree" };
    $("ar-stage").textContent = closed ? "The market is closed. The guild rests until 9:30 AM ET." : (stageNames[String(pipe.stage || "").toUpperCase()] || "Aiden is scouting");
    const matches = pipe.symbol === sym ? (pipe.playbook || []) : [];
    setHtml($("ar-chips"), matches.length
      ? matches.map((m) => `<span class="ar-chip${m.clean ? "" : " trap"}" title="${esc((m.trap_labels || []).join(" · ") || "No known failure mode present")}">${esc(m.name)} · ${m.clean ? "clean" : (m.traps.length + (m.traps.length === 1 ? " trap" : " traps"))}</span>`).join("")
      : (pipe.playbook ? `<span class="ar-chip none">no tactic from the tome fits</span>` : ""));
    // verdict stamp for the stock on screen
    const d = (st.decisions || []).find((x) => x.symbol === sym);
    const stamp = $("ar-stamp");
    if (d && d.verdict && Date.now() - new Date(d.timestamp).getTime() < 10 * 60000) {
      const cmd = String(d.verdict.command || "SKIP").toUpperCase();
      const key = d.id + cmd;
      stamp.hidden = false;
      setHtml(stamp, `<span>${esc(cmd)} ${esc(sym)}<small>King Elijah · ${num(d.verdict.confidence)}% confident${d.execution && d.execution.executed ? " · order placed" : ""}</small></span>`);
      stamp.className = "ar-stamp " + (cmd === "BUY" ? "buy" : cmd === "SELL" ? "sell" : "skip") + (key !== stampKey && !reduced() ? " pop" : "");
      stampKey = key;
    } else { stamp.hidden = true; }
  }

  function renderScore() {
    const st = S(), a = st.account || {}, stats = st.stats || {}, ls = st.learning_summary || {};
    const wins = num(stats.wins), losses = num(stats.losses), total = wins + losses;
    $("ar-mode").textContent = (st.mode === "LIVE" ? "live money" : st.mode === "DEMO" ? "demo data" : "paper money") + " · " + (a.market_open ? "market open" : "market closed") + ((st.runtime || {}).free_trading ? " · test mode" : "");
    setHtml($("ar-tiles"), `
      <div class="ar-tile"><span>TREASURY</span><b>${money(a.equity, true)}</b><small>${(a.open_positions || []).length} open</small></div>
      <div class="ar-tile"><span>TODAY</span><b class="${cls(a.day_pnl)}">${num(a.day_pnl) >= 0 ? "+" : ""}${money(a.day_pnl, Math.abs(num(a.day_pnl)) >= 1000)}</b><small class="${cls(a.day_pnl_pct)}">${signed(a.day_pnl_pct)}%</small></div>
      <div class="ar-tile"><span>WON · LOST</span><b>${wins} · ${losses}</b><small>${total ? Math.round(wins / total * 100) + "% won" : "none closed"}</small></div>`);
    const lossUsed = Math.max(0, -num(a.day_pnl_pct)), n = num(ls.journal_trade_count), need = num(ls.min_sample_size, 50);
    setHtml($("ar-meters"), `
      <div class="ar-meter"><span>Daily loss limit</span><span class="ar-bar${lossUsed >= 2 ? " warn" : ""}"><i style="width:${Math.min(100, lossUsed / 3 * 100).toFixed(1)}%"></i></span><b>${lossUsed.toFixed(2)} / 3%</b></div>
      <div class="ar-meter"><span>Trades logged</span><span class="ar-bar"><i style="width:${Math.min(100, n / need * 100).toFixed(1)}%"></i></span><b>${n} / ${need}</b></div>`);
  }

  function renderHoldings() {
    const st = S(), a = st.account || {}, pos = a.open_positions || [];
    const pts = (st.equity_history || []).map((p) => num(p.equity)).filter((v) => v > 0);
    let spark = "";
    if (pts.length >= 3) {
      const lo = Math.min(...pts), hi = Math.max(...pts), span = (hi - lo) || 1;
      const xy = pts.map((v, i) => `${(i / (pts.length - 1) * 100).toFixed(2)},${(28 - (v - lo) / span * 24).toFixed(2)}`);
      const up = pts[pts.length - 1] >= pts[0], col = up ? "#1b7a43" : "#a8222f", last = xy[xy.length - 1].split(",");
      spark = `<div class="ar-sparkrow"><span>Treasury, this session</span><b class="${up ? "ar-pos" : "ar-neg"}">${up ? "+" : "−"}${money(Math.abs(pts[pts.length - 1] - pts[0]), true).replace("−", "")}</b></div>
        <svg class="ar-spark" viewBox="0 0 100 30" preserveAspectRatio="none" role="img" aria-label="Account value over this session"><polygon points="0,30 ${xy.join(" ")} 100,30" fill="${col}" opacity="0.14"/><polyline points="${xy.join(" ")}" fill="none" stroke="${col}" stroke-width="1.6" vector-effect="non-scaling-stroke"/><circle cx="${last[0]}" cy="${last[1]}" r="1.6" fill="${col}"/></svg>`;
    }
    const rows = pos.slice(0, 6).map((p) => `<li><b>${esc(p.symbol)}</b><span>${esc(String(p.side || "long"))} ${num(p.qty)}</span><span class="${cls(p.unrealized_pl)}">${num(p.unrealized_pl) >= 0 ? "+" : ""}${money(p.unrealized_pl)}</span></li>`).join("");
    setHtml($("ar-hold"), spark + `<h3 class="ar-sub">HOLDINGS</h3>` + (rows ? `<ul class="ar-poslist">${rows}</ul>${pos.length > 6 ? `<p class="ar-more">and ${pos.length - 6} more</p>` : ""}` : `<p class="ar-empty" style="padding:0.2em 0.1em">Nothing held right now.</p>`));
  }

  let playbook = null;
  function renderLab() {
    const body = $("ar-lab");
    if (!playbook || !playbook.strategies) return;
    const pipe = S().active_pipeline || {};
    const now = new Set((pipe.playbook || []).map((m) => m.strategy_id));
    const need = num(playbook.min_sample_size, 50);
    const hist = playbook.history || null, hs = (hist && hist.strategies) || {};
    const histOf = (id) => (hs[id] && hs[id].testable && hs[id].all.trades ? hs[id] : null);
    // Leaderboard order: best history result first, untested strategies last.
    const ordered = playbook.strategies.slice().sort((a, b) => {
      const ha = histOf(a.id), hb = histOf(b.id);
      return (hb ? hb.all.expectancy_r : -99) - (ha ? ha.all.expectancy_r : -99);
    });
    const rows = ordered.map((s, i) => {
      const st = s.stats || {}, grade = String(s.evidence || "?").charAt(0), h = histOf(s.id);
      const head = h ? `<span class="ar-rec ${cls(h.all.expectancy_r)}">${signed(h.all.expectancy_r)}R</span>` : `<span class="ar-rec" style="color:var(--dim)">no history</span>`;
      const histLine = h
        ? `<div class="ar-hist"><b>History:</b> ${h.all.trades.toLocaleString("en-US")} past trades · ${h.all.win_rate}% won · check year <b class="${cls(h.check.expectancy_r)}">${signed(h.check.expectancy_r)}R</b> (${h.check.trades.toLocaleString("en-US")})${h.clean.trades ? ` · clean setups <b class="${cls(h.clean.expectancy_r)}">${signed(h.clean.expectancy_r)}R</b>` : ""}</div>`
        : `<div class="ar-hist"><b>History:</b> ${hs[s.id] && hs[s.id].testable === false ? "cannot be replayed (needs news history)" : (hist ? "no trades found" : "study has not run yet")}</div>`;
      return `<div class="ar-strat${now.has(s.id) ? " match" : ""}">
        <div class="ar-strat-top"><span class="ar-rank">${i + 1}</span><span class="ar-grade g-${esc(grade)}" title="Public evidence grade: ${esc(s.evidence)}">${esc(grade)}</span><strong>${esc(s.name)}</strong>${now.has(s.id) ? `<span class="now">ON THE MAP</span>` : ""}${head}</div>
        <p class="ar-claim" title="${esc(s.source)}"><b>Claimed online:</b> ${esc(s.claimed)}</p>
        ${histLine}
        <div class="ar-strat-row"><span class="ar-bar"><i style="width:${Math.min(100, num(st.closed) / need * 100).toFixed(1)}%"></i></span><span>Live practice: ${st.closed ? `<b class="${cls(st.expectancy_r)}">${signed(st.expectancy_r)}R</b> · ` : ""}${num(st.wins)}W ${num(st.losses)}L · ${num(st.closed)} / ${need}${st.open ? ` · ${st.open} open` : ""}</span></div>
      </div>`;
    }).join("");
    const patterns = ((hist && hist.lessons) || []).slice(0, 4);
    const patternHtml = patterns.length
      ? `<h3 class="ar-sub">PATTERNS FROM HISTORY</h3>` + patterns.map((l) => `<div class="ar-lesson hist">${esc(l.text)}<small>${num(l.trades).toLocaleString("en-US")} past trades</small></div>`).join("")
      : "";
    const lessons = (playbook.lessons || []).slice(0, 3);
    const lessonHtml = lessons.length
      ? lessons.map((l) => `<div class="ar-lesson">${esc(l.text)}<small>${l.eligible ? "Enough data to act on" : `Early read: ${l.closed} of ${need} signals`}${l.vs_clean_r != null ? ` · ${signed(l.vs_clean_r)}R vs clean setups` : ""}</small></div>`).join("")
      : `<p class="ar-empty" style="padding:0.3em 0.2em">No live lessons yet. A mistake pattern shows up here after 3 practice signals with it have closed.</p>`;
    setHtml(body, rows + patternHtml + `<h3 class="ar-sub">LESSONS FROM LIVE MISTAKES</h3>` + lessonHtml);
    let study = "History study has not run yet.";
    if (hist && hist.status === "running") study = `History study running: ${(hist.symbols || []).length} of ${num(hist.symbols_total)} stocks done.`;
    else if (hist && hist.status === "done") study = `History: ${num(hist.signals).toLocaleString("en-US")} replayed trades on ${(hist.symbols || []).length} stocks, ${esc(hist.from)} to ${esc(hist.to)}; the last 12 months are the held-back check year.`;
    else if (hist && hist.status === "no_data") study = "History study found no price data.";
    setHtml($("ar-note"), `${study} R is profit per trade in units of the amount risked, after costs. Past results do not guarantee future ones. Bots see this in their prompts: <b>${playbook.live_context ? "ON" : "OFF"}</b> (only you can switch it).`);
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
      const col = cmd === "BUY" ? "#1b7a43" : cmd === "SELL" ? "#a8222f" : "#9a6410";
      const placed = d.execution && d.execution.executed;
      return `<button type="button" class="ar-dec" data-decree="${esc(d.id)}" style="--c:${col}" title="See why the guild made this call"><span>${hhmm(d.timestamp)}</span><b>${esc(cmd)} ${esc(d.symbol)}</b><span>${num((d.verdict || {}).confidence)}% · ${num((d.plan || {}).risk_reward_ratio).toFixed(1)}R${placed ? " · order placed" : ""}</span></button>`;
    }).join("") : `<span class="ar-empty" style="padding:0">No decrees yet this session.</span>`);
  }

  // ---------------------------------------------------------------- dossier
  let dossierId = null, decreeId = null;
  function renderDecree() {
    const node = $("ar-dossier");
    const d = (S().decisions || []).find((x) => x.id === decreeId);
    if (!d) { decreeId = null; node.hidden = true; return; }
    const an = d.anomaly || {}, cat = d.catalyst || {}, plan = d.plan || {}, v = d.verdict || {}, rc = d.risk_check || {}, ex = d.execution || {};
    const cmd = String(v.command || "SKIP").toUpperCase();
    const col = cmd === "BUY" ? "#1b7a43" : cmd === "SELL" ? "#a8222f" : "#9a6410";
    const step = (id, text) => `<li style="--bot:${BY_ID[id].color}"><b>${esc(BY_ID[id].name)}</b> ${text}</li>`;
    node.style.setProperty("--bot", col);
    setHtml(node, `
      <div class="ar-dos-top"><div><h2 id="ar-dos-name" style="color:${col}">${esc(cmd)} ${esc(d.symbol)}</h2><p>Decree of ${hhmm(d.timestamp)} · ${num(v.confidence)}% confident${ex.executed ? " · order placed" : " · no order"}</p></div><button type="button" class="ar-x" id="ar-dos-x" aria-label="Close">×</button></div>
      <div class="ar-dos-body">
        <div><h3>HOW THE GUILD GOT THERE</h3><ul class="ar-trace">
          ${step("size", `saw ${num(an.relative_volume).toFixed(1)}x normal volume and a ${signed(an.change_pct)}% move at $${num(an.price).toFixed(2)}.`)}
          ${step("news", `${cat.is_verified_catalyst ? "verified" : "could not verify"} the story (${esc(cat.catalyst_category || "none")}, tone ${signed(cat.sentiment_score)}): ${esc(clip(cat.catalyst_summary, 170))}`)}
          ${step("chart", `drew a ${esc(String(plan.direction || "").toLowerCase())} plan: in at $${num(plan.entry_price).toFixed(2)}, stop $${num(plan.stop_loss).toFixed(2)}, target $${num(plan.take_profit).toFixed(2)} (${num(plan.risk_reward_ratio).toFixed(1)} reward to risk, ${num(plan.position_size)} shares).`)}
          ${step("vet", rc.approved ? `cleared it: ${num(plan.risk_pct_of_equity).toFixed(2)}% of the treasury at risk.` : `blocked it: ${esc(clip((rc.reasons || []).join("; "), 200))}`)}
          ${step("chief", `ruled ${esc(cmd)}${v.guardrail_override ? " (a hard rule overrode his own call)" : ""}.`)}
        </ul></div>
        <div><h3>ELIJAH'S REASONING</h3><p>${esc(clip(v.reasoning, 600))}</p></div>
        ${(v.flaws_identified || []).length ? `<div><h3>FLAWS HE NAMED</h3><ul>${v.flaws_identified.slice(0, 6).map((f) => `<li>${esc(clip(f, 180))}</li>`).join("")}</ul></div>` : ""}
      </div>`);
    node.hidden = false;
  }
  function renderDossier() {
    const node = $("ar-dossier");
    if (decreeId) { renderDecree(); return; }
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
      <div class="ar-dos-top"><img src="${ART}${b.sprite}?v=31" alt="" /><div><h2 id="ar-dos-name">${esc(b.name.toUpperCase())}</h2><p>${esc(b.title)}</p></div><button type="button" class="ar-x" id="ar-dos-x" aria-label="Close">×</button></div>
      <div class="ar-dos-body">
        <div><h3>JOB</h3><p>${esc(b.job)}</p></div>
        <div><h3>RIGHT NOW</h3>${kv.length ? `<dl class="ar-kv">${kv.map(([k, val]) => `<dt>${esc(k)}</dt><dd>${esc(val)}</dd>`).join("")}</dl>` : `<p>${esc(m.metric || "Waiting for the next stock.")}</p>`}</div>
        ${b.id === "chief" && v && v.reasoning ? `<div><h3>REASONING</h3><p>${esc(clip(v.reasoning, 420))}</p></div>` : ""}
        <div><h3>RECENT MESSAGES</h3>${said.length ? `<ul>${said.map((cm) => `<li>${esc(clip(cm.text, 160))}</li>`).join("")}</ul>` : `<p>Nothing said yet.</p>`}</div>
        <button type="button" class="ar-btn" id="ar-dos-open">OPEN ${esc(b.name.toUpperCase())}'S FULL STATION (CLASSIC VIEW)</button>
      </div>`);
    node.hidden = false;
  }
  arena.addEventListener("click", (e) => {
    const pod = e.target.closest(".ar-pod");
    if (pod) { decreeId = null; dossierId = dossierId === pod.dataset.bot ? null : pod.dataset.bot; renderDossier(); return; }
    const dec = e.target.closest(".ar-dec");
    if (dec) { dossierId = null; decreeId = decreeId === dec.dataset.decree ? null : dec.dataset.decree; renderDossier(); return; }
    if (e.target.closest("#ar-dos-x")) { dossierId = null; decreeId = null; renderDossier(); return; }
    if (e.target.closest("#ar-dos-open") && typeof window.floorOpenZoom === "function") { window.floorOpenZoom(dossierId); }
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && (dossierId || decreeId)) { dossierId = null; decreeId = null; renderDossier(); } });

  // ---------------------------------------------------------------- loop
  function tick() {
    if (!document.body.classList.contains("arena-on")) return;
    renderPods(); renderFeed(); renderScreen(); renderScore(); renderHoldings(); renderTape(); renderLab(); drawChart();
    if (dossierId || decreeId) renderDossier();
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
