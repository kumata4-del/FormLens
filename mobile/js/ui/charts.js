// Small SVG charts of the training log (pure strings; colours come from app.css).

const fin = (v) => typeof v === "number" && Number.isFinite(v);

/** bars: [{label, value, text, now}] -> weekly load comparison */
export function barChart(bars, { height = 150 } = {}) {
  const W = 340, H = height, top = 20, bottom = 22, left = 6, right = 6;
  const max = Math.max(...bars.map((b) => b.value || 0), 0);
  const slot = (W - left - right) / bars.length, bw = Math.min(34, slot * 0.62);
  const y0 = H - bottom, span = y0 - top;
  let out = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="週ごとの総負荷量">`
    + `<line class="g" x1="${left}" x2="${W - right}" y1="${y0}" y2="${y0}"/>`;
  bars.forEach((b, i) => {
    const cx = left + slot * (i + 0.5);
    const h = max > 0 ? Math.max(b.value > 0 ? 3 : 0, (b.value / max) * span) : 0;
    if (h > 0) out += `<rect class="b${b.now ? " now" : ""}" x="${(cx - bw / 2).toFixed(1)}" y="${(y0 - h).toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="5"/>`;
    if (b.text) out += `<text class="v" x="${cx.toFixed(1)}" y="${(y0 - h - 6).toFixed(1)}" text-anchor="middle">${b.text}</text>`;
    out += `<text class="ax" x="${cx.toFixed(1)}" y="${H - 6}" text-anchor="middle">${b.label}</text>`;
  });
  return out + `</svg>`;
}

/** points: [{label, value}] (null values are skipped) -> trend line with min / max grid */
export function trendChart(points, { fmt = (v) => String(Math.round(v)), height = 170 } = {}) {
  const pts = points.filter((p) => fin(p.value));
  if (!pts.length) return "";
  const W = 340, H = height, top = 18, bottom = 24, left = 38, right = 14;
  let lo = Math.min(...pts.map((p) => p.value)), hi = Math.max(...pts.map((p) => p.value));
  if (hi - lo < 1e-9) { lo -= Math.abs(lo) * 0.1 || 1; hi += Math.abs(hi) * 0.1 || 1; }
  else { const pad = (hi - lo) * 0.12; lo -= pad; hi += pad; }
  const x = (i) => (pts.length === 1 ? (left + W - right) / 2 : left + ((W - left - right) * i) / (pts.length - 1));
  const y = (v) => top + (H - top - bottom) * (1 - (v - lo) / (hi - lo));
  let out = `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="推移グラフ">`;
  for (const t of [0, 0.5, 1]) {
    const v = lo + (hi - lo) * t, yy = y(v).toFixed(1);
    out += `<line class="g" x1="${left}" x2="${W - right}" y1="${yy}" y2="${yy}"/><text class="ax" x="${left - 6}" y="${(+yy + 3.5).toFixed(1)}" text-anchor="end">${fmt(v)}</text>`;
  }
  const xy = pts.map((p, i) => `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`);
  if (pts.length > 1) {
    out += `<polygon class="a" points="${x(0).toFixed(1)},${H - bottom} ${xy.join(" ")} ${x(pts.length - 1).toFixed(1)},${H - bottom}"/>`
      + `<polyline class="l" points="${xy.join(" ")}"/>`;
  }
  const every = Math.max(1, Math.ceil(pts.length / 6));
  pts.forEach((p, i) => {
    const last = i === pts.length - 1;
    out += `<circle class="d" cx="${x(i).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="${last ? 5 : 3.5}"/>`;
    if (last || (i % every === 0 && pts.length - 1 - i >= every * 0.6)) {
      out += `<text class="ax" x="${x(i).toFixed(1)}" y="${H - 7}" text-anchor="${last && pts.length > 1 ? "end" : i === 0 && pts.length > 1 ? "start" : "middle"}">${p.label}</text>`;
    }
  });
  const lastPt = pts[pts.length - 1];
  out += `<text class="v" x="${x(pts.length - 1).toFixed(1)}" y="${(y(lastPt.value) - 10).toFixed(1)}" text-anchor="${pts.length > 1 ? "end" : "middle"}">${fmt(lastPt.value)}</text>`;
  return out + `</svg>`;
}
