/* Trading City HQ — 60 FPS neon skyline, typing agents, courier packets. */

(function () {
  const city = {
    t: 0,
    packets: [],
    beams: [],
    sparks: [],
    lastStage: "IDLE",
    stars: [],
  };

  const DISTRICTS = [
    { id: "volume_scanner", label: "SCANNER", color: "#22d3ee", x: 0.13 },
    { id: "news_catalyst", label: "CATALYST", color: "#c084fc", x: 0.32 },
    { id: "skeptic", label: "PRESIDENT", color: "#fbbf24", x: 0.50 },
    { id: "tactician", label: "TACTICIAN", color: "#f59e0b", x: 0.68 },
    { id: "alpaca", label: "ALPACA", color: "#3b82f6", x: 0.87 },
  ];

  function desk() {
    return window.deskState || {};
  }

  function marketClosed() {
    const acct = desk().account || {};
    const mode = desk().mode || "DEMO";
    return mode !== "DEMO" && !acct.market_open;
  }

  function agentBusy(name) {
    const ag = (desk().agents || {})[name] || {};
    return ["SCANNING", "ANALYZING", "COMPUTING", "DELIBERATING"].includes(ag.state);
  }

  function bubbleText(id) {
    const state = desk();
    const p = state.active_pipeline || {};
    const agents = state.agents || {};
    const closed = marketClosed();
    if (closed) return "Market closed — monitoring watchlist";

    if (id === "volume_scanner") {
      const a = p.anomaly;
      const ag = agents.volume_scanner || {};
      if (a && a.symbol) return "Scanning " + a.symbol + ": RVOL " + Number(a.relative_volume).toFixed(1) + "x";
      if (ag.active_symbol) return "Scanning " + ag.active_symbol + "...";
      return ag.last_summary || "Scanning watchlist for RVOL spikes";
    }
    if (id === "news_catalyst") {
      const c = p.catalyst;
      const ag = agents.news_catalyst || {};
      if (c && c.catalyst_category === "earnings") return "Checking earnings catalyst...";
      if (c && c.symbol) return "Reading " + c.symbol + " " + (c.catalyst_category || "news");
      if (ag.active_symbol) return "Checking " + ag.active_symbol + " catalyst...";
      return "Awaiting scanner handoff";
    }
    if (id === "tactician") {
      const pl = p.plan;
      if (pl) return "Sizing 1% risk @ $" + Number(pl.entry_price).toFixed(2);
      const ag = agents.tactician || {};
      if (ag.active_symbol) return "Planning " + ag.active_symbol + " entry/SL/TP";
      return "Awaiting catalyst handoff";
    }
    if (id === "skeptic") {
      const v = p.verdict;
      if (v && p.symbol) {
        if (v.command === "BUY" || v.command === "SELL") {
          return "APPROVED: " + v.command + " " + p.symbol + " " + v.confidence + "%";
        }
        return "SKIP " + p.symbol + " " + v.confidence + "%";
      }
      const ag = agents.skeptic || {};
      if (ag.active_symbol) return "Auditing " + ag.active_symbol + "...";
      return "President standing by";
    }
    return "";
  }

  function seedStars(W, H) {
    city.stars = [];
    for (let i = 0; i < 70; i++) {
      city.stars.push({
        x: Math.random() * W,
        y: Math.random() * H * 0.42,
        r: Math.random() * 1.3 + 0.3,
        p: Math.random() * Math.PI * 2,
      });
    }
  }

  window.cityOnPipeline = function (pipeline) {
    const stage = pipeline && pipeline.stage;
    if (!stage || stage === city.lastStage) {
      if (stage === "SKEPTIC_VERDICT" && pipeline.execution && pipeline.execution.executed) {
        city.beams.push({ progress: 0, color: pipeline.verdict && pipeline.verdict.command === "SELL" ? "#ff4d6d" : "#00f59b" });
      }
      return;
    }
    city.lastStage = stage;
    const route = {
      VOLUME_SCANNER: { from: 0.13, to: 0.32, color: "#22d3ee" },
      NEWS_CATALYST: { from: 0.32, to: 0.68, color: "#c084fc" },
      TACTICIAN: { from: 0.68, to: 0.50, color: "#fbbf24" },
      SKEPTIC_VERDICT: { from: 0.50, to: 0.50, color: "#fbbf24" },
    };
    const hop = route[stage];
    if (hop && hop.from !== hop.to) {
      city.packets.push({ from: hop.from, to: hop.to, progress: 0, color: hop.color, symbol: pipeline.symbol || "" });
    }
    if (stage === "SKEPTIC_VERDICT" && pipeline.execution && pipeline.execution.executed) {
      city.beams.push({
        progress: 0,
        color: pipeline.verdict && pipeline.verdict.command === "SELL" ? "#ff4d6d" : "#00f59b",
      });
    }
  };

  function drawSky(ctx, W, H) {
    const sky = ctx.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, "#070b1c");
    sky.addColorStop(0.45, "#10183a");
    sky.addColorStop(1, "#070b16");
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, W, H);

    city.stars.forEach((s) => {
      const tw = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(city.t * 2.2 + s.p));
      ctx.globalAlpha = tw;
      ctx.fillStyle = "#e8f1ff";
      ctx.beginPath();
      ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.globalAlpha = 1;

    // distant skyline
    ctx.fillStyle = "#0b1228";
    const bases = [0.04, 0.1, 0.18, 0.24, 0.38, 0.57, 0.74, 0.8, 0.91];
    bases.forEach((bx, i) => {
      const bw = W * (0.045 + (i % 3) * 0.012);
      const bh = H * (0.16 + ((i * 17) % 9) * 0.012);
      const x = bx * W;
      const y = H * 0.62 - bh;
      ctx.fillRect(x, y, bw, bh);
      ctx.fillStyle = "rgba(255, 214, 120, 0.18)";
      for (let wy = y + 6; wy < y + bh - 6; wy += 8) {
        for (let wx = x + 3; wx < x + bw - 3; wx += 7) {
          if (((wx + wy + i) | 0) % 3 !== 0) ctx.fillRect(wx, wy, 2.2, 3);
        }
      }
      ctx.fillStyle = "#0b1228";
    });
  }

  function drawRoad(ctx, W, H) {
    const roadY = H * 0.86;
    ctx.fillStyle = "#0a1020";
    ctx.fillRect(0, roadY, W, H - roadY);
    ctx.strokeStyle = "rgba(34, 211, 238, 0.35)";
    ctx.lineWidth = 2;
    ctx.shadowColor = "#22d3ee";
    ctx.shadowBlur = 10;
    ctx.beginPath();
    ctx.moveTo(W * 0.08, roadY + 10);
    ctx.lineTo(W * 0.92, roadY + 10);
    ctx.stroke();
    ctx.shadowBlur = 0;

    ctx.setLineDash([10, 12]);
    ctx.strokeStyle = "rgba(251, 191, 36, 0.45)";
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(W * 0.08, roadY + 22);
    ctx.lineTo(W * 0.92, roadY + 22);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  function officeHeight(h) {
    return Math.max(78, h * 0.40);
  }

  function drawBuilding(ctx, x, ground, w, h, color, title) {
    const y = ground - h;
    const officeH = officeHeight(h);
    const grad = ctx.createLinearGradient(x, y, x, ground);
    grad.addColorStop(0, "#152044");
    grad.addColorStop(1, "#0b132c");
    ctx.fillStyle = grad;
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.8;
    ctx.shadowColor = color;
    ctx.shadowBlur = 12;
    ctx.strokeRect(x, y, w, h);
    ctx.shadowBlur = 0;

    ctx.fillStyle = "rgba(255, 220, 140, 0.55)";
    for (let wy = y + 10; wy < ground - officeH - 6; wy += 11) {
      for (let wx = x + 6; wx < x + w - 8; wx += 10) {
        const on = Math.sin(city.t * 1.4 + wx * 0.2 + wy * 0.1) > -0.15;
        ctx.globalAlpha = on ? 0.75 : 0.18;
        ctx.fillRect(wx, wy, 4, 5);
      }
    }
    ctx.globalAlpha = 1;

    // Glass office floor
    ctx.fillStyle = "rgba(8, 16, 36, 0.72)";
    ctx.fillRect(x + 2, ground - officeH, w - 4, officeH - 2);
    ctx.strokeStyle = color;
    ctx.globalAlpha = 0.45;
    ctx.strokeRect(x + 4, ground - officeH + 2, w - 8, officeH - 6);
    ctx.globalAlpha = 1;

    ctx.fillStyle = color;
    ctx.font = "700 9px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText(title, x + w / 2, y - 8);
  }

  function drawKeyboard(ctx, x, y, w, color, busy) {
    ctx.fillStyle = "rgba(8, 14, 28, 0.95)";
    ctx.fillRect(x, y, w, 13);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.2;
    ctx.shadowColor = color;
    ctx.shadowBlur = 8;
    ctx.strokeRect(x, y, w, 13);
    ctx.shadowBlur = 0;
    const keys = 9;
    for (let i = 0; i < keys; i++) {
      const kx = x + 3 + i * ((w - 6) / keys);
      const press = Math.sin(city.t * (busy ? 18 : 7) + i) > 0.25;
      ctx.fillStyle = press ? color : "rgba(180, 210, 255, 0.28)";
      ctx.fillRect(kx, y + 3, 6, 7);
      if (press && Math.random() < 0.22) {
        city.sparks.push({ x: kx + 2, y: y, life: 1, color: color });
      }
    }
  }

  function drawCharacter(ctx, cx, deskY, color, busy, president) {
    const bob = Math.sin(city.t * (busy ? 6.5 : 2.4)) * (busy ? 2.6 : 1.3);
    const type = Math.sin(city.t * (busy ? 16 : 6));
    const scale = president ? 1.18 : 1;
    const headY = deskY - 40 * scale + bob;

    // chair
    ctx.fillStyle = president ? "#3a2a10" : "#1a2444";
    ctx.fillRect(cx - 13 * scale, deskY - 10, 26 * scale, 20);

    // body
    ctx.fillStyle = president ? "#5a3d12" : "#24365f";
    ctx.beginPath();
    ctx.ellipse(cx, deskY - 20 + bob * 0.3, 14 * scale, 16 * scale, 0, 0, Math.PI * 2);
    ctx.fill();
    if (president) {
      ctx.fillStyle = "#fbbf24";
      ctx.fillRect(cx - 3, deskY - 28, 6, 10);
    }

    // head
    ctx.fillStyle = "#f1d2b0";
    ctx.beginPath();
    ctx.arc(cx, headY, (president ? 11 : 9.4), 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = president ? "#2a1c08" : "#1a1a22";
    ctx.beginPath();
    ctx.arc(cx, headY - 4, president ? 10.6 : 9, Math.PI, 0);
    ctx.fill();

    // arms + typing hands
    ctx.strokeStyle = "#f1d2b0";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(cx - 10, deskY - 22);
    ctx.lineTo(cx - 16, deskY - 6 + type * 2.2);
    ctx.moveTo(cx + 10, deskY - 22);
    ctx.lineTo(cx + 16, deskY - 6 - type * 2.2);
    ctx.stroke();
    ctx.fillStyle = "#f1d2b0";
    ctx.beginPath();
    ctx.arc(cx - 16, deskY - 6 + type * 2.2, 2.8, 0, Math.PI * 2);
    ctx.arc(cx + 16, deskY - 6 - type * 2.2, 2.8, 0, Math.PI * 2);
    ctx.fill();
  }

  function drawBubble(ctx, x, y, text, color, maxW, canvasW) {
    if (!text) return;
    ctx.font = "700 10px JetBrains Mono, monospace";
    const label = text.length > 34 ? text.slice(0, 33) + "…" : text;
    const tw = Math.min(maxW, ctx.measureText(label).width + 14);
    const bx = Math.max(6, Math.min(x - tw / 2, canvasW - tw - 6));
    const by = Math.max(22, y - 22);
    ctx.fillStyle = "rgba(8, 14, 30, 0.92)";
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(bx, by, tw, 18, 5);
    else ctx.rect(bx, by, tw, 18);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#f4f8ff";
    ctx.textAlign = "center";
    ctx.fillText(label, bx + tw / 2, by + 12.5);
  }

  function drawOfficeInterior(ctx, x, ground, w, h, color, id) {
    const officeH = officeHeight(h);
    const deskY = ground - 16;
    const deskX = x + 8;
    const deskW = w - 16;
    ctx.fillStyle = "#1a2748";
    ctx.fillRect(deskX, deskY, deskW, 10);

    const monW = Math.max(22, w * 0.22);
    const monH = 20;
    ctx.fillStyle = "#07101f";
    ctx.fillRect(x + 10, deskY - monH - 4, monW, monH);
    ctx.fillRect(x + w - 10 - monW, deskY - monH - 4, monW, monH);
    ctx.strokeStyle = color;
    ctx.shadowColor = color;
    ctx.shadowBlur = 8;
    ctx.strokeRect(x + 10, deskY - monH - 4, monW, monH);
    ctx.strokeRect(x + w - 10 - monW, deskY - monH - 4, monW, monH);
    ctx.shadowBlur = 0;

    const p = desk().active_pipeline || {};
    ctx.fillStyle = color;
    ctx.font = "700 8px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    if (id === "volume_scanner") {
      const a = p.anomaly;
      ctx.fillText(a ? "RVOL " + Number(a.relative_volume).toFixed(1) : "RVOL --", x + 12, deskY - 14);
      ctx.fillText(a ? "VWAP" : "FLOW", x + w - 8 - monW, deskY - 14);
      ctx.save();
      ctx.translate(x + w / 2, ground - h + 16);
      ctx.rotate(Math.sin(city.t * 1.4) * 0.7);
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.shadowColor = color;
      ctx.shadowBlur = 10;
      ctx.beginPath();
      ctx.arc(0, 0, 13, -0.9, 0.9);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(12, 0);
      ctx.stroke();
      ctx.restore();
      ctx.shadowBlur = 0;
    } else if (id === "news_catalyst") {
      const c = p.catalyst;
      const sent = c ? Number(c.sentiment_score) : 0;
      ctx.fillStyle = sent >= 0 ? "#00f59b" : "#ff4d6d";
      ctx.fillRect(x + 12, ground - officeH + 8, Math.max(8, (w - 24) * Math.abs(sent || 0.25)), 4);
      ctx.fillStyle = color;
      ctx.fillText("NEWS", x + 12, deskY - 14);
      ctx.fillText(c ? (c.sentiment_score >= 0 ? "+" : "") + Number(c.sentiment_score).toFixed(2) : "SENT", x + w - 8 - monW, deskY - 14);
    } else if (id === "tactician") {
      const pl = p.plan;
      ctx.fillText(pl ? "E " + Number(pl.entry_price).toFixed(0) : "ENTRY", x + 12, deskY - 14);
      ctx.fillText(pl ? "SL " + Number(pl.stop_loss).toFixed(0) : "SL/TP", x + w - 8 - monW, deskY - 14);
      if (pl) {
        ctx.fillStyle = "#fde68a";
        ctx.fillText("TP " + Number(pl.take_profit).toFixed(0) + "  1%", x + 12, ground - officeH + 16);
      }
    } else if (id === "skeptic") {
      const v = p.verdict;
      ctx.fillText(v ? v.command : "GATE", x + 12, deskY - 14);
      ctx.fillText(v ? v.confidence + "%" : "--%", x + w - 8 - monW, deskY - 14);
    }

    const busy = agentBusy(id === "skeptic" ? "skeptic" : id);
    drawCharacter(ctx, x + w / 2, deskY, color, busy, id === "skeptic");
    drawKeyboard(ctx, x + w / 2 - 28, deskY - 1, 56, color, busy);
  }

  function drawPresidentCrest(ctx, x, y, w, verdict) {
    ctx.fillStyle = "rgba(251, 191, 36, 0.16)";
    ctx.strokeStyle = "#fbbf24";
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x + 8, y + 8, w - 16, 16, 4);
    else ctx.rect(x + 8, y + 8, w - 16, 16);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#fde68a";
    ctx.font = "800 8px JetBrains Mono, monospace";
    ctx.textAlign = "center";
    ctx.fillText("THE PRESIDENT · SKEPTIC", x + w / 2, y + 19);

    const cmd = verdict && verdict.command ? verdict.command : "IDLE";
    const conf = verdict && verdict.confidence != null ? verdict.confidence + "%" : "--";
    const stampColor = cmd === "BUY" ? "#00f59b" : cmd === "SELL" ? "#ff4d6d" : "#94a3b8";
    ctx.save();
    ctx.translate(x + w / 2, y + 40);
    ctx.rotate(-0.08);
    ctx.strokeStyle = stampColor;
    ctx.lineWidth = 2;
    ctx.shadowColor = stampColor;
    ctx.shadowBlur = 10;
    ctx.strokeRect(-28, -12, 56, 24);
    ctx.fillStyle = stampColor;
    ctx.font = "800 10px JetBrains Mono, monospace";
    ctx.fillText(cmd + " " + conf, 0, 4);
    ctx.restore();
    ctx.shadowBlur = 0;
  }

  function drawHeadlineStrip(ctx, x, y, w) {
    const headlines = [];
    const feed = desk().volume_feed || [];
    const decisions = desk().decisions || [];
    if (decisions[0] && decisions[0].catalyst && decisions[0].catalyst.top_headlines) {
      headlines.push.apply(headlines, decisions[0].catalyst.top_headlines);
    }
    if (!headlines.length && feed[0]) headlines.push(feed[0].symbol + " unusual volume " + Number(feed[0].relative_volume).toFixed(1) + "x");
    if (!headlines.length) headlines.push("CITY WIRE  ·  waiting for catalyst tape");
    const text = headlines.join("   ◆   ") + "   ◆   ";
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, y, w, 12);
    ctx.clip();
    ctx.fillStyle = "rgba(168, 85, 247, 0.18)";
    ctx.fillRect(x, y, w, 12);
    ctx.fillStyle = "#e9d5ff";
    ctx.font = "700 8px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    const offset = (city.t * 28) % (ctx.measureText(text).width || 1);
    ctx.fillText(text + text, x + 4 - offset, y + 9);
    ctx.restore();
  }

  function drawTickerBillboard(ctx, W, H) {
    const state = desk();
    const acct = state.account || {};
    const p = state.active_pipeline || {};
    const equity = acct.equity != null ? Number(acct.equity).toLocaleString("en-US", { maximumFractionDigits: 0 }) : "100000";
    const text = "  LIVE  EQ $" + equity + "   ·   ACTIVE " + (p.symbol || state.tape_symbol || "NVDA") + "   ·   STAGE " + (p.stage || "IDLE") + "   ·   ";
    const y = H * 0.08;
    ctx.fillStyle = "rgba(4, 10, 24, 0.82)";
    ctx.fillRect(W * 0.18, y, W * 0.64, 16);
    ctx.strokeStyle = "#22d3ee";
    ctx.strokeRect(W * 0.18, y, W * 0.64, 16);
    ctx.save();
    ctx.beginPath();
    ctx.rect(W * 0.18, y, W * 0.64, 16);
    ctx.clip();
    ctx.fillStyle = "#67e8f9";
    ctx.font = "700 10px JetBrains Mono, monospace";
    ctx.textAlign = "left";
    const offset = (city.t * 36) % (ctx.measureText(text).width || 1);
    ctx.fillText(text + text, W * 0.18 + 6 - offset, y + 12);
    ctx.restore();
  }

  function drawPackets(ctx, W, H) {
    const roadY = H * 0.86 + 10;
    for (let i = city.packets.length - 1; i >= 0; i--) {
      const pk = city.packets[i];
      pk.progress += 0.018;
      if (pk.progress >= 1) {
        city.packets.splice(i, 1);
        continue;
      }
      const x = W * (pk.from + (pk.to - pk.from) * pk.progress);
      ctx.beginPath();
      ctx.arc(x, roadY, 5, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.shadowColor = pk.color;
      ctx.shadowBlur = 14;
      ctx.fill();
      ctx.shadowBlur = 0;
      if (pk.symbol) {
        ctx.fillStyle = pk.color;
        ctx.font = "700 8px JetBrains Mono, monospace";
        ctx.textAlign = "center";
        ctx.fillText(pk.symbol, x, roadY - 8);
      }
    }
  }

  function drawBeams(ctx, W, H, presidentX, alpacaX, ground) {
    for (let i = city.beams.length - 1; i >= 0; i--) {
      const b = city.beams[i];
      b.progress += 0.03;
      if (b.progress >= 1) {
        city.beams.splice(i, 1);
        continue;
      }
      const x1 = presidentX;
      const y1 = ground - 90;
      const x2 = alpacaX;
      const y2 = ground - 70;
      const px = x1 + (x2 - x1) * b.progress;
      const py = y1 + (y2 - y1) * b.progress;
      ctx.strokeStyle = b.color;
      ctx.lineWidth = 3;
      ctx.shadowColor = b.color;
      ctx.shadowBlur = 16;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(px, py);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(px, py, 5, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.fill();
      ctx.shadowBlur = 0;
    }
  }

  function drawSparks(ctx) {
    for (let i = city.sparks.length - 1; i >= 0; i--) {
      const s = city.sparks[i];
      s.life -= 0.08;
      s.y -= 0.6;
      if (s.life <= 0) {
        city.sparks.splice(i, 1);
        continue;
      }
      ctx.globalAlpha = s.life;
      ctx.fillStyle = s.color;
      ctx.fillRect(s.x, s.y, 2, 2);
      ctx.globalAlpha = 1;
    }
  }

  function drawCity() {
    const canvas = document.getElementById("city-canvas");
    if (!canvas) {
      requestAnimationFrame(drawCity);
      return;
    }
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 20 || rect.height < 20 || window.deskView === "orbital") {
      requestAnimationFrame(drawCity);
      return;
    }
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(rect.width * dpr) || canvas.height !== Math.round(rect.height * dpr)) {
      canvas.width = Math.round(rect.width * dpr);
      canvas.height = Math.round(rect.height * dpr);
      seedStars(rect.width, rect.height);
    }
    const ctx = canvas.getContext("2d");
    ctx.save();
    ctx.scale(dpr, dpr);
    const W = rect.width;
    const H = rect.height;
    city.t += 0.016;

    drawSky(ctx, W, H);
    drawTickerBillboard(ctx, W, H);
    drawRoad(ctx, W, H);

    const ground = H * 0.86;
    const compact = W < 720;
    const specs = [
      { id: "volume_scanner", title: compact ? "SCAN" : "SCANNER", color: "#22d3ee", x: 0.02, w: compact ? 0.19 : 0.17, h: compact ? 0.48 : 0.56 },
      { id: "news_catalyst", title: compact ? "NEWS" : "CATALYST", color: "#c084fc", x: compact ? 0.22 : 0.225, w: compact ? 0.19 : 0.17, h: compact ? 0.44 : 0.52 },
      { id: "skeptic", title: "CAPITOL", color: "#fbbf24", x: compact ? 0.42 : 0.415, w: compact ? 0.22 : 0.19, h: compact ? 0.56 : 0.66 },
      { id: "tactician", title: compact ? "TACT" : "TACTICIAN", color: "#f59e0b", x: compact ? 0.65 : 0.625, w: compact ? 0.19 : 0.17, h: compact ? 0.46 : 0.54 },
      { id: "alpaca", title: compact ? "ALPACA" : "ALPACA EXCH", color: "#3b82f6", x: compact ? 0.85 : 0.815, w: compact ? 0.13 : 0.15, h: compact ? 0.36 : 0.46 },
    ];

    let presidentX = W * 0.5;
    let alpacaX = W * 0.88;
    specs.forEach((b) => {
      const x = b.x * W;
      const w = b.w * W;
      const h = b.h * H;
      drawBuilding(ctx, x, ground, w, h, b.color, b.title);
      if (b.id === "news_catalyst") drawHeadlineStrip(ctx, x + 4, ground - h + 28, w - 8);
      if (b.id !== "alpaca") {
        drawOfficeInterior(ctx, x, ground, w, h, b.color, b.id);
        const stage = (desk().active_pipeline || {}).stage;
        const activeId = {
          VOLUME_SCANNER: "volume_scanner",
          NEWS_CATALYST: "news_catalyst",
          TACTICIAN: "tactician",
          SKEPTIC_VERDICT: "skeptic",
        }[stage];
        if (!compact || b.id === (activeId || "skeptic")) {
          const rawBubble = bubbleText(b.id);
          const bubble = compact ? rawBubble.slice(0, 18) : rawBubble;
          drawBubble(ctx, x + w / 2, ground - h - (compact ? 2 : 6), bubble, b.color, compact ? Math.max(70, w + 16) : Math.min(210, w + 70), W);
        }
      } else {
        ctx.fillStyle = "#93c5fd";
        ctx.font = "800 9px JetBrains Mono, monospace";
        ctx.textAlign = "center";
        ctx.fillText("NY4 / IEX", x + w / 2, ground - h / 2);
        alpacaX = x + w / 2;
      }
      if (b.id === "skeptic") {
        drawPresidentCrest(ctx, x, ground - h, w, (desk().active_pipeline || {}).verdict);
        presidentX = x + w / 2;
      }
    });

    drawPackets(ctx, W, H);
    drawBeams(ctx, W, H, presidentX, alpacaX, ground);
    drawSparks(ctx);

    ctx.restore();
    requestAnimationFrame(drawCity);
  }

  requestAnimationFrame(drawCity);
})();
