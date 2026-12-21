/* Cockpit holo walls: big readable live projections in the empty upper half of each
 * zoomed cockpit, plus per-bot relay strips (what this bot received / passed on).
 * Decision cockpit gets overlays aligned to its painted tiles, status strip and wall screens.
 *
 * Read-only and cosmetic: renders desk state, never calls an order or control endpoint.
 */
(function () {
  const BOTS = {
    size: { name: "Aiden", color: "#ffd43b" },
    news: { name: "Cray", color: "#ff4d5a" },
    social: { name: "Alex", color: "#c04bff" },
    chart: { name: "AJ", color: "#2b9cff" },
    vet: { name: "Tim", color: "#22e57b" },
    chief: { name: "Elijah", color: "#ff8c24" },
  };
  const TITLES = {
    size: ["OPPORTUNITY BOARD", "watchlist ranked by move"],
    news: ["CATALYST WIRE", "what's moving it"],
    social: ["CROWD PULSE", "mentions · mood"],
    chart: ["", ""],
    vet: ["RISK BUDGET", "hard rails · owner-only"],
  };

  function st() { return window.deskState || {}; }
  function live() { return st().live_desks || {}; }
  function cog() { return live().cognition || st().cognition || {}; }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function n(v, d) { const x = Number(v); return Number.isFinite(x) ? x : (d || 0); }
  function clip(s, k) { s = String(s || "").replace(/\s+/g, " ").trim(); return s.length > k ? s.slice(0, k - 1) + "…" : s; }
  function signed(v, d) { const x = n(v); return (x >= 0 ? "+" : "") + x.toFixed(d == null ? 2 : d); }
  function ago(iso) {
    const t = Date.parse(iso || "");
    if (!Number.isFinite(t)) return "";
    const m = Math.max(0, Math.round((Date.now() - t) / 60000));
    return m < 60 ? m + "m ago" : m < 1440 ? Math.round(m / 60) + "h ago" : Math.round(m / 1440) + "d ago";
  }
  function setHtml(node, html) { if (node && node.innerHTML !== html) node.innerHTML = html; }
  function pipeline() { return st().active_pipeline || {}; }

  // ------------------------------------------------------------------ relay strip
  function relayHtml(id) {
    const rows = typeof window.crewCommsFor === "function" ? window.crewCommsFor(id, 3) : [];
    if (!rows.length) return `<span class="relay-empty">relay idle · waiting on the next hand-off</span>`;
    return rows.map((r) => {
      const inbound = r.to === id;
      const other = inbound ? r.from : r.to;
      const otherName = other === "wall" ? "BIG SCREEN" : other === "desk" ? "DESK" : (BOTS[other] || {}).name || "";
      const color = (BOTS[inbound ? r.from : id] || {}).color || "#22d3ee";
      return `<span class="relay-row ${inbound ? "in" : "out"}" style="--bot:${color}"><b>${inbound ? "◀ " + esc(otherName) : otherName ? "▶ " + esc(otherName) : "● note"}</b>${esc(clip(r.text, 96))}</span>`;
    }).join("");
  }

  // ------------------------------------------------------------------ bodies
  function scoutBody() {
    const rows = ((st().market_screen || {}).tickers || []).slice()
      .filter((r) => n(r.price) > 0)
      .sort((a, b) => Math.abs(n(b.change_pct)) - Math.abs(n(a.change_pct)))
      .slice(0, 12);
    const max = Math.max(1, ...rows.map((r) => Math.abs(n(r.change_pct))));
    const active = String(pipeline().symbol || "").toUpperCase();
    if (!rows.length) return `<p class="holo-empty">Waiting on live quotes…</p>`;
    return `<ol class="opp-board">${rows.map((r, i) => {
      const chg = n(r.change_pct);
      const w = Math.max(3, Math.abs(chg) / max * 50);
      return `<li class="${String(r.symbol).toUpperCase() === active ? "is-active" : ""}${r.stale ? " is-stale" : ""}">
        <span class="opp-rank">${i + 1}</span>
        <b class="opp-sym">${esc(r.symbol)}</b>
        <span class="opp-px">$${n(r.price).toFixed(2)}</span>
        <span class="opp-bar"><i class="${chg >= 0 ? "up" : "down"}" style="${chg >= 0 ? "left:50%" : "right:50%"};width:${w}%"></i><em></em></span>
        <span class="opp-chg ${chg >= 0 ? "pos" : "neg"}">${signed(chg)}%</span>
        <span class="opp-rvol">${n(r.rvol) ? n(r.rvol).toFixed(1) + "x" : "—"}</span>
        <span class="opp-src">${esc(r.stale ? "STALE" : (r.source_badge || r.source || ""))}</span>
      </li>`;
    }).join("")}</ol>`;
  }

  function newsBody() {
    const c = pipeline().catalyst;
    const news = live().news || {};
    const heads = (news.headlines || []).slice(0, 4);
    let card = `<div class="cat-card idle"><span class="cat-tag">NO ACTIVE CATALYST</span><p>Cray is watching ${esc(news.source || "the wires")} for the next mover.</p></div>`;
    if (c && c.symbol) {
      const s = Math.max(-1, Math.min(1, n(c.sentiment_score)));
      card = `<div class="cat-card ${c.dilution_or_offering_risk ? "danger" : ""}">
        <div class="cat-top"><b>${esc(c.symbol)}</b><span class="cat-tag">${esc(String(c.catalyst_category || "none").replace(/_/g, " ").toUpperCase())}</span>
          <span class="cat-tag ${c.is_verified_catalyst ? "ok" : "warn"}">${c.is_verified_catalyst ? "VERIFIED" : "UNVERIFIED"}</span>
          ${c.dilution_or_offering_risk ? `<span class="cat-tag bad">DILUTION RISK</span>` : ""}
          <span class="cat-fresh">${n(c.freshness_minutes)}m old</span></div>
        <div class="sent-scale"><i style="left:${(s + 1) * 50}%"></i><span>BEARISH</span><span>${signed(s)}</span><span>BULLISH</span></div>
        <p>${esc(clip(c.catalyst_summary, 220))}</p>
      </div>`;
    }
    const list = heads.length
      ? heads.map((h) => `<li><b>${esc(h.symbol || (h.tickers || [])[0] || "")}</b><span>${esc(clip(h.title, 110))}</span><em>${esc(h.source || "")} · ${esc(ago(h.published))}</em></li>`).join("")
      : `<li><span>Waiting on live headlines…</span></li>`;
    return `<div class="news-holo">${card}<ol class="wire-list">${list}</ol></div>`;
  }

  function socialBody() {
    const social = live().social || {};
    const mood = Math.round(typeof window.floorSentiment === "function" ? window.floorSentiment() : 50);
    const out = social.agent_output || {};
    const mentions = (social.mentions || []).slice().sort((a, b) => n(b.count) - n(a.count)).slice(0, 7);
    const maxC = Math.max(1, ...mentions.map((m) => n(m.count)));
    const label = mood >= 70 ? "EUPHORIC" : mood >= 58 ? "LEANING IN" : mood <= 30 ? "FEARFUL" : mood <= 42 ? "FADING" : "UNDECIDED";
    return `<div class="pulse-holo">
      <div class="mood-dial">
        <strong>${mood}</strong><span>${label}</span>
        <div class="mood-scale"><i style="left:${Math.max(0, Math.min(100, mood))}%"></i></div>
        <p>${esc(clip(out.reason || "Alex is listening to Stocktwits + Reddit.", 120))}</p>
      </div>
      <ol class="mention-list">${mentions.map((m) => `<li class="${n(m.spike) >= 1.5 ? "hot" : ""}">
        <b>$${esc(m.symbol)}</b><span class="m-bar"><i style="width:${Math.max(4, n(m.count) / maxC * 100)}%"></i></span>
        <span class="m-num">${n(m.count)}</span><span class="m-spike">${n(m.spike || 1).toFixed(2)}x</span></li>`).join("") || "<li>No mention data yet</li>"}</ol>
    </div>`;
  }

  function riskBody() {
    const acct = st().account || {};
    const plan = pipeline().plan || {};
    const runtime = st().runtime || {};
    const loss = Math.max(0, -n(acct.day_pnl_pct));
    const open = (acct.open_positions || []).length;
    const maxOpen = 5;
    const mtc = acct.minutes_to_close;
    const kill = Boolean(st().kill_switch);
    const pips = Array.from({ length: maxOpen }, (_, i) => `<i class="${i < open ? "on" : ""}"></i>`).join("");
    const planRisk = n(plan.risk_pct_of_equity);
    const bell = !acct.market_open ? ["CLOSED", "no orders reach the broker"] : mtc == null ? ["OPEN", "session live"] : mtc <= 10 ? ["FLAT", "EOD flatten window"] : mtc <= 20 ? [Math.round(mtc) + "m", "no new entries"] : [Math.round(mtc) + "m", "to the closing bell"];
    const sim = (typeof window.floorSimilarTrades === "function" ? window.floorSimilarTrades() : []).slice(0, 5);
    const w = sim.filter((t) => n(t.result_r) >= 0).length;
    return `<div class="budget-row">
      <div class="budget-tile ${loss >= 2 ? "hot" : ""}"><span>DAILY LOSS</span><strong>${loss.toFixed(2)}%</strong><div class="b-meter"><i style="width:${Math.min(100, loss / 3 * 100)}%"></i></div><em>breaker at 3.00%</em></div>
      <div class="budget-tile"><span>OPEN POSITIONS</span><strong>${open}<small>/${maxOpen}</small></strong><div class="pips">${pips}</div><em>max ${maxOpen} concurrent</em></div>
      <div class="budget-tile"><span>LAST PLAN RISK</span><strong>${planRisk ? planRisk.toFixed(2) + "%" : "—"}</strong><div class="b-meter cap"><i style="width:${Math.min(100, planRisk * 100)}%"></i></div><em>hard cap 1.00% / trade</em></div>
      <div class="budget-tile"><span>CLOSING BELL</span><strong>${esc(bell[0])}</strong><em>${esc(bell[1])}</em></div>
      <div class="budget-tile ${kill ? "hot" : ""}"><span>KILL SWITCH</span><strong>${kill ? "ENGAGED" : "ARMED"}</strong><em>${kill ? "all entries blocked" : "owner can stop desk"}</em></div>
      <div class="budget-tile"><span>MEMORY</span><strong>${sim.length ? w + "W " + (sim.length - w) + "L" : "—"}</strong><em>${sim.length} similar past setups</em></div>
    </div>
    <p class="budget-foot">Guardrails: min confidence ${n(runtime.min_skeptic_confidence, 65)} · min R:R ${n(runtime.min_risk_reward, 1.6).toFixed(1)} · min RVOL ${n(runtime.min_relative_volume, 2.5).toFixed(1)}x — bots cannot change risk limits.</p>`;
  }

  // ------------------------------------------------------------------ decision overlays
  function decisionOverlay() {
    const p = pipeline();
    const v = p.verdict || {};
    const chief = live().chief || {};
    const elijah = (cog().outputs || {}).elijah || chief.agent_output || {};
    let cmd = String(v.command || "").toUpperCase();
    if (!cmd) cmd = typeof window.floorDecisionCommand === "function" ? window.floorDecisionCommand() : "WAIT";
    const sym = v.symbol || p.symbol || elijah.ticker || "";
    const conf = v.confidence != null ? n(v.confidence) : n(elijah.confidence, 0);
    const minConf = n((st().runtime || {}).min_skeptic_confidence, 65);
    const acted = cmd === "BUY" || cmd === "SELL";
    const executed = (p.execution || {}).executed;
    const tiles = { act: acted, wait: cmd === "WAIT", skip: cmd === "SKIP" };
    const actLabel = cmd === "SELL" ? "SELL" : "BUY";
    const strip = acted
      ? `${cmd} ${sym} · ${conf}% · ${executed ? "ORDER SENT" : "NOT FILLED"}`
      : cmd === "SKIP" ? `SKIP ${sym} · ${conf}% · ${clip((v.flaws_identified || [])[0] || "", 42)}` : `WAITING · ${st().account && st().account.market_open ? "scanning for setups" : "market closed"}`;
    const flaws = (v.flaws_identified || []).slice(0, 3);
    const reason = v.reasoning || elijah.main_reason || chief.summary || "";
    const sim = (typeof window.floorSimilarTrades === "function" ? window.floorSimilarTrades() : []).slice(0, 5);
    const w = sim.filter((t) => n(t.result_r) >= 0).length;
    return {
      tiles: `
        <div class="dec-tile t-act ${tiles.act ? "on " + cmd.toLowerCase() : ""}"><span>${actLabel}</span></div>
        <div class="dec-tile t-wait ${tiles.wait ? "on" : ""}"><span>WAIT</span></div>
        <div class="dec-tile t-skip ${tiles.skip ? "on" : ""}"><span>SKIP</span></div>
        <div class="dec-strip ${acted ? cmd.toLowerCase() : cmd === "SKIP" ? "skip" : ""}">${esc(strip)}</div>`,
      call: `<h4>ELIJAH'S CALL ${sym ? "· " + esc(sym) : ""}</h4>
        <div class="conf-meter" title="Confidence vs ${minConf}% minimum"><i style="width:${Math.max(0, Math.min(100, conf))}%" class="${conf >= minConf ? "ok" : ""}"></i><em style="left:${minConf}%"></em></div>
        <p class="conf-line"><strong>${conf}%</strong> confidence · min ${minConf}%</p>
        <p>${esc(clip(reason, 170))}</p>
        ${flaws.length ? `<ul>${flaws.map((f) => `<li>${esc(clip(f, 70))}</li>`).join("")}</ul>` : ""}`,
      memory: `<h4>MEMORY · ${sim.length ? w + "W " + (sim.length - w) + "L" : "NO MATCHES"}</h4>
        <ol>${sim.map((t) => {
          const r = n(t.result_r);
          return `<li class="${r >= 0 ? "win" : "loss"}"><b>${esc(t.market || t.symbol || "")}</b><span>${esc(String(t.setup_name || "").replace(/_/g, " ").toLowerCase())}</span><strong>${signed(r)}R</strong></li>`;
        }).join("") || "<li>No similar past setups yet</li>"}</ol>`,
    };
  }

  // ------------------------------------------------------------------ lifecycle
  let currentId = null;
  function build(id, stage) {
    currentId = id;
    if (!stage) return;
    stage.querySelectorAll(".holo-wall, .dec-overlay").forEach((el) => el.remove());
    if (id === "chief") {
      const ov = document.createElement("div");
      ov.className = "dec-overlay";
      ov.innerHTML = `<div class="dec-tiles"></div><section class="dec-screen dec-call"></section><section class="dec-screen dec-memory"></section>`;
      stage.appendChild(ov);
    } else {
      const wall = document.createElement("section");
      wall.className = "holo-wall holo-" + id;
      wall.style.setProperty("--bot", BOTS[id].color);
      const [title, sub] = TITLES[id];
      wall.innerHTML = `${title ? `<header class="holo-wall-head"><i></i><strong>${title}</strong><em>${sub}</em><span class="holo-owner">${BOTS[id].name}</span></header>` : ""}
        <div class="holo-wall-body"></div>
        <footer class="holo-relay"></footer>`;
      stage.appendChild(wall);
    }
    update(id);
  }

  function update(id) {
    id = id || currentId;
    const zoom = document.getElementById("desk-zoom");
    if (!zoom || zoom.hidden) return;
    const stage = document.querySelector("#desk-zoom-body .cockpit-stage");
    if (!stage) return;
    if (id === "chief") {
      const ov = stage.querySelector(".dec-overlay");
      if (!ov) return build(id, stage);
      const parts = decisionOverlay();
      setHtml(ov.querySelector(".dec-tiles"), parts.tiles);
      setHtml(ov.querySelector(".dec-call"), parts.call);
      setHtml(ov.querySelector(".dec-memory"), parts.memory);
      return;
    }
    const wall = stage.querySelector(".holo-wall");
    if (!wall) return build(id, stage);
    const body = wall.querySelector(".holo-wall-body");
    if (id === "size") setHtml(body, scoutBody());
    else if (id === "news") setHtml(body, newsBody());
    else if (id === "social") setHtml(body, socialBody());
    else if (id === "vet") setHtml(body, riskBody());
    setHtml(wall.querySelector(".holo-relay"), relayHtml(id));
  }

  window.holoOnBuild = build;
  window.holoOnUpdate = update;
  window.setInterval(() => update(), 1500);
})();
