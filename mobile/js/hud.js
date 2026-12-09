// Canvas HUD for the live view (mirrors formlens/render/hud_renderer.py, sized
// for a phone placed a few metres away: big numbers on translucent panels).
import { SKELETON } from "./engine/landmarks.js";

export const COLORS = {
  good: "#00CDB4", warn: "#FFB000", bad: "#FF28C8", "": "#00CDB4",
  orange: "#FF8C00", white: "#FFFFFF", grey: "#969696", panel: "rgba(14,16,22,0.62)",
};
const PHASE_COLOR = { ECC: "#46BEFF", CON: COLORS.good, BTM: "#FFFFFF", PEAK: "#FFFFFF", HOLD: "#969696", SETUP: "#5F5F5F", END: "#5F5F5F" };
const PHASE_LABEL = { ECC: "下降 ECC", CON: "挙上 CON", BTM: "BOTTOM", PEAK: "TOP", HOLD: "READY", SETUP: "SETUP", END: "END" };
const SEG_FALLBACK = { shoulders: "trunk", hips: "trunk" };

export function scoreColor(s) {
  if (s == null || !Number.isFinite(s)) return COLORS.grey;
  return s >= 90 ? COLORS.good : s >= 70 ? COLORS.warn : COLORS.bad;
}

function roundRect(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}

function panel(g, x, y, w, h, u) {
  g.fillStyle = COLORS.panel;
  roundRect(g, x, y, w, h, u * 0.5);
  g.fill();
}

function text(g, s, x, y, size, color = "#fff", align = "left", weight = 800) {
  g.font = `${weight} ${size}px system-ui, -apple-system, "Hiragino Sans", "Noto Sans JP", sans-serif`;
  g.textAlign = align;
  g.textBaseline = "alphabetic";
  g.lineWidth = Math.max(2, size / 8);
  g.strokeStyle = "rgba(0,0,0,0.55)";
  g.strokeText(s, x, y);
  g.fillStyle = color;
  g.fillText(s, x, y);
}

/**
 * Draw one HUD frame.
 * @param g     CanvasRenderingContext2D (canvas already contains the video frame)
 * @param st    state from LiveAnalyzer.push (or null)
 * @param o     {W, H, mirror, ghost, exercise, xy (filtered landmark px), side, alert, lastUnit, recording, elapsed, iso}
 */
export function drawHUD(g, st, o) {
  const { W, H } = o;
  const u = Math.min(W, H) / 22;            // base unit (~5% of the short side)
  g.save();
  if (o.mirror) { g.translate(W, 0); g.scale(-1, 1); }
  if (st && o.xy) {
    if (o.ghost && st.ghostLines) drawGhost(g, st.ghostLines, u);
    drawStrobes(g, st.strobes, u);
    drawSkeleton(g, o.xy, st, u);
    if (st.lumbarPts) {
      g.fillStyle = COLORS.white;
      for (const p of st.lumbarPts) if (p) { g.beginPath(); g.arc(p[0], p[1], u * 0.08, 0, Math.PI * 2); g.fill(); }
    }
  }
  g.restore();
  drawPanels(g, st, o, u);
}

function drawSkeleton(g, xy, st, u) {
  const lw = Math.max(3, u * 0.22);
  g.lineCap = "round";
  for (const [a, b, seg, side] of SKELETON) {
    const pa = xy[a], pb = xy[b];
    if (!pa || !pb || !Number.isFinite(pa[0]) || !Number.isFinite(pb[0])) continue;
    const s = st.segStatus[seg] ?? st.segStatus[SEG_FALLBACK[seg]] ?? "";
    const far = side && side !== st.side && st.view !== "front" && st.view !== "back";
    g.globalAlpha = far ? 0.4 : 0.95;
    g.strokeStyle = COLORS[s] || COLORS.good;
    g.lineWidth = far ? lw * 0.7 : lw;
    g.beginPath(); g.moveTo(pa[0], pa[1]); g.lineTo(pb[0], pb[1]); g.stroke();
  }
  g.globalAlpha = 1;
  g.fillStyle = "#fff";
  for (const i of [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]) {
    const p = xy[i];
    if (p && Number.isFinite(p[0])) { g.beginPath(); g.arc(p[0], p[1], lw * 0.55, 0, Math.PI * 2); g.fill(); }
  }
}

function drawGhost(g, lines, u) {
  g.save();
  g.globalAlpha = 0.55;
  g.strokeStyle = "#fff";
  g.lineWidth = Math.max(2, u * 0.16);
  g.setLineDash([u * 0.35, u * 0.2]);
  g.lineCap = "round";
  for (const [a, b] of lines) {
    if (!a || !b || !Number.isFinite(a[0]) || !Number.isFinite(b[0])) continue;
    g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke();
  }
  g.restore();
}

function drawStrobes(g, strobes, u) {
  g.fillStyle = COLORS.orange;
  for (const tr of strobes || []) {
    tr.forEach(([x, y, age], i) => {
      if (i % 2) return;                      // strobe effect: every other frame
      g.globalAlpha = Math.max(0.1, 1 - age / 2.5);
      g.beginPath(); g.arc(x, y, u * (0.1 + 0.08 * (1 - age / 2.5)), 0, Math.PI * 2); g.fill();
    });
  }
  g.globalAlpha = 1;
}

function measure(g, s, size, weight = 800) {
  g.font = `${weight} ${size}px system-ui, -apple-system, "Hiragino Sans", "Noto Sans JP", sans-serif`;
  return g.measureText(s).width;
}
/** Truncate with an ellipsis so the text fits maxW. */
function fit(g, s, maxW, size, weight = 800) {
  if (measure(g, s, size, weight) <= maxW) return s;
  let t = s;
  while (t.length > 1 && measure(g, t + "…", size, weight) > maxW) t = t.slice(0, -1);
  return t + "…";
}
function fmtTime(s) {
  const m = Math.floor(s / 60), r = s - m * 60;
  return m ? `${m}:${r.toFixed(1).padStart(4, "0")}` : `${r.toFixed(1)}`;
}

function drawPanels(g, st, o, u) {
  const { W, H } = o;
  const pad = u * 0.6;
  // ---- top-left: count / hold time -----------------------------------
  const ex = o.exercise;
  const tlW = u * 6.2, tlH = u * 4.6;
  panel(g, pad, pad, tlW, tlH, u);
  // row 1: exercise name (left) + live phase (right); row 2: big number + unit
  const ph = st ? st.phase : "SETUP";
  const phLabel = PHASE_LABEL[ph] || ph;
  const rowY = pad + u * 1.25, inner = tlW - u;
  const phW = measure(g, phLabel, u * 0.66, 800);
  text(g, phLabel, pad + tlW - u * 0.5, rowY, u * 0.66, PHASE_COLOR[ph] || "#fff", "right");
  text(g, fit(g, ex ? ex.nameJa : "", inner - phW - u * 0.4, u * 0.62, 700), pad + u * 0.5, rowY, u * 0.62, "#cfd6e4", "left", 700);
  const big = o.iso ? fmtTime(st ? st.holdTime : 0) : String(st ? st.repCount : 0);
  const unit = o.iso ? "sec" : "REP";
  const unitW = measure(g, unit, u * 0.7, 700);
  let size = u * 2.8;
  while (size > u * 1.2 && measure(g, big, size, 800) > inner - unitW - u * 0.3) size *= 0.92;
  text(g, big, pad + u * 0.5, pad + u * 4.05, size, o.iso && st?.holding ? COLORS.good : "#fff");
  text(g, unit, pad + tlW - u * 0.5, pad + u * 4.05, u * 0.7, "#cfd6e4", "right", 700);

  // ---- camera mode (small, under the count panel) ------------------------
  // e.g. 「正面モード（一部項目省略）」: items that this camera position cannot
  // measure are skipped without deduction
  const modeShown = !!(st && st.viewMode && (st.view !== "side" || st.viewLocked || (st.skipped && st.skipped.length)));
  if (modeShown) {
    const fs = u * 0.56;
    const label = fit(g, st.viewMode, W - 2 * pad - u * 0.8, fs, 700);
    const mw = measure(g, label, fs, 700) + u * 0.7;
    g.fillStyle = "rgba(11,13,18,0.62)";
    roundRect(g, pad, pad + tlH + u * 0.25, mw, fs + u * 0.5, u * 0.25);
    g.fill();
    text(g, label, pad + u * 0.35, pad + tlH + u * 0.25 + fs + u * 0.12, fs, st.skipped && st.skipped.length ? COLORS.warn : "#cfd6e4", "left", 700);
  }

  // ---- top-right: score badge -----------------------------------------
  const last = o.lastUnit;
  const trW = u * 5.6, trH = u * 4.6, trX = W - pad - trW;
  panel(g, trX, pad, trW, trH, u);
  const sc = o.iso ? o.liveScore : last?.score;
  const col = scoreColor(sc);
  text(g, o.iso ? "POSTURE" : last ? `REP ${last.index} SCORE` : "SCORE", trX + trW / 2, pad + u * 1.0, u * 0.6, "#cfd6e4", "center", 700);
  text(g, sc != null && Number.isFinite(sc) ? String(Math.round(sc)) : "--", trX + trW / 2, pad + u * 3.25, u * 2.4, col, "center");
  if (sc != null && Number.isFinite(sc)) {
    text(g, sc >= 90 ? "GOOD FORM" : "CHECK FORM", trX + trW / 2, pad + u * 4.15, u * 0.62, col, "center");
  }

  // ---- bottom-left: velocity + metrics ----------------------------------
  const ms = (st?.metrics || []).filter((m) => m.hud).slice(0, o.maxMetrics || 3);
  const rowH = u * 1.35;
  const blH = u * 2.6 + ms.length * rowH + u * 0.3;
  const blW = u * 7.4;
  const blY = H - pad - blH - (o.bottomInset || 0);
  panel(g, pad, blY, blW, blH, u);
  if (o.iso) {
    text(g, "保持中", pad + u * 0.5, blY + u * 1.0, u * 0.6, "#cfd6e4", "left", 700);
    text(g, st?.holding ? "HOLD" : "—", pad + u * 0.5, blY + u * 2.25, u * 1.3, st?.holding ? COLORS.good : "#fff");
  } else {
    text(g, "VELOCITY", pad + u * 0.5, blY + u * 1.0, u * 0.6, "#cfd6e4", "left", 700);
    const v = st?.speed;
    text(g, Number.isFinite(v) ? v.toFixed(2) : "-.--", pad + u * 0.5, blY + u * 2.3, u * 1.5, COLORS.orange);
    text(g, "m/s", pad + u * 4.3, blY + u * 2.3, u * 0.7, "#cfd6e4", "left", 700);
  }
  ms.forEach((m, i) => {
    const y = blY + u * 2.6 + (i + 1) * rowH - u * 0.25;
    const c = COLORS[m.status] || "#fff";
    const val = `${m.text}${m.unit === "°" ? "°" : m.unit ? " " + m.unit : ""}`;
    const valW = measure(g, val, u * 1.0, 800);
    // sign conventions in parentheses are for the report; the HUD shows the name only
    const label = (m.labelJa || m.label).replace(/[（(].*?[)）]/g, "").trim();
    text(g, fit(g, label, blW - u * 1.4 - valW, u * 0.62, 700), pad + u * 0.5, y, u * 0.62, "#cfd6e4", "left", 700);
    text(g, val, pad + blW - u * 0.5, y, u * 1.0, m.status ? c : "#fff", "right");
  });

  // ---- rep strip (scores) ------------------------------------------------
  const units = st?.units || [];
  if (units.length) {
    const n = Math.min(units.length, 10);
    const cw = u * 1.25, x0 = W - pad - n * (cw + u * 0.15);
    const y = pad + trH + u * 0.4;
    units.slice(-n).forEach((un, i) => {
      g.fillStyle = scoreColor(un.score);
      roundRect(g, x0 + i * (cw + u * 0.15), y, cw, u * 1.0, u * 0.2);
      g.fill();
      text(g, String(Math.round(un.score)), x0 + i * (cw + u * 0.15) + cw / 2, y + u * 0.75, u * 0.55, "#0b0d12", "center");
    });
  }

  // ---- alert banner (below the panels and the rep strip) ---------------
  if (o.alert) {
    const msg = `⚠ ${o.alert}`;
    const maxW = W - 2 * pad - u * 1.2;
    let fs = u * 0.95;
    while (fs > u * 0.55 && measure(g, msg, fs, 800) > maxW) fs *= 0.92;
    const shown = fit(g, msg, maxW, fs, 800);
    const w = measure(g, shown, fs, 800) + u * 1.2;
    const y = pad + Math.max(tlH, trH) + u * (units.length || modeShown ? 1.8 : 0.5);
    g.fillStyle = "rgba(255,40,200,0.88)";
    roundRect(g, (W - w) / 2, y, w, fs + u * 0.75, u * 0.4);
    g.fill();
    text(g, shown, W / 2, y + fs * 0.88 + u * 0.3, fs, "#fff", "center");
  }

  // ---- counting gate: camera handling (locked) / a required joint is hidden ----
  if (o.gateNote) {
    const locked = !!st?.gate?.locked || !!st?.gate?.camera;
    const maxW = W - 2 * pad - u * 1.2;
    let fs = u * 0.85;
    while (fs > u * 0.5 && measure(g, o.gateNote, fs, 800) > maxW) fs *= 0.92;
    const shown = fit(g, o.gateNote, maxW, fs, 800);
    const w = measure(g, shown, fs, 800) + u * 1.2, h = fs + u * 0.8, y = H * 0.5 - h / 2;
    g.fillStyle = locked ? "rgba(245,158,11,0.94)" : "rgba(14,16,22,0.8)";
    roundRect(g, (W - w) / 2, y, w, h, u * 0.4);
    g.fill();
    text(g, shown, W / 2, y + fs * 0.88 + u * 0.32, fs, locked ? "#1a1204" : COLORS.warn, "center");
  }

  // ---- recording dot ----------------------------------------------------------
  if (o.recording) {
    const x = W / 2, y = pad + u * 0.55;
    g.fillStyle = "#ff3b30";
    g.beginPath(); g.arc(x - u * 1.4, y, u * 0.28, 0, Math.PI * 2); g.fill();
    text(g, `REC ${fmtTime(o.elapsed || 0)}`, x - u * 0.9, y + u * 0.25, u * 0.62, "#fff", "left", 700);
  }
}
