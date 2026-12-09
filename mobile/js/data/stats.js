// Training-log maths (pure functions: no DOM, no storage - shared by every view
// and tested in Node). A "set" is one stored row:
//   { id, date: "YYYY-MM-DD", exercise, order, weightKg, reps, holdS, targetReps,
//     assisted, memo, score, bestVel, reportId, source, demo, createdAt, updatedAt }
// Weights are always stored in kg; lbs is a display unit.

export const LB_PER_KG = 2.2046226218;
export const STEP = { kg: 2.5, lbs: 5 };                 // weight fine-adjust buttons
export const TIMER_PRESETS = [60, 90, 120, 180, 240];

const fin = (v) => typeof v === "number" && Number.isFinite(v);
export const toUnit = (kg, unit) => (unit === "lbs" ? kg * LB_PER_KG : kg);
export const fromUnit = (v, unit) => (unit === "lbs" ? v / LB_PER_KG : v);
const trim = (v, d) => String(Number(v.toFixed(d)));
/** "62.5" / "137.8" (no unit) */
export const fmtWeight = (kg, unit = "kg") => (fin(kg) ? trim(toUnit(kg, unit), unit === "lbs" ? 1 : 2) : "");
/** total load: "12.4 t" (kg) or "27.3 k lb" (lbs) */
export function fmtLoad(kg, unit = "kg") {
  if (!fin(kg)) return "—";
  if (unit === "lbs") { const v = (kg * LB_PER_KG) / 1000; return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} k lb`; }
  const t = kg / 1000;
  return `${t >= 100 ? t.toFixed(0) : t >= 10 ? t.toFixed(1) : t.toFixed(2)} t`;
}
export function parseNum(text) {
  const v = parseFloat(String(text ?? "").replace(",", ".").replace(/[^\d.\-]/g, ""));
  return Number.isFinite(v) ? v : null;
}

// ---- one set ---------------------------------------------------------------
/** Epley: w x (1 + reps / 30); a single is its own 1RM */
export function e1rm(weightKg, reps) {
  if (!(weightKg > 0) || !(reps > 0)) return null;
  return reps === 1 ? weightKg : weightKg * (1 + reps / 30);
}
/** % of 1RM table: 100 % ... 50 % with the reps Epley predicts at that load */
export function pctTable(oneRm) {
  const rows = [];
  for (let pct = 100; pct >= 50; pct -= 5) rows.push({ pct, weight: (oneRm * pct) / 100, reps: Math.max(1, Math.round(30 * (100 / pct - 1))) });
  return rows;
}
export const isDone = (s) => s.reps > 0 || s.holdS > 0;
/** load of a set: weight x reps (bodyweight / isometric sets carry none) */
export const volumeOf = (s) => (s.reps > 0 && s.weightKg > 0 ? s.weightKg * s.reps : 0);
/** sets that count in statistics: performed and not a demo replay */
export const counted = (sets) => sets.filter((s) => isDone(s) && !s.demo);

// ---- dates (local time, "YYYY-MM-DD") --------------------------------------
const p2 = (n) => String(n).padStart(2, "0");
export const dateKey = (d = new Date()) => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}`;
export function parseKey(key) { const [y, m, d] = key.split("-").map(Number); return new Date(y, m - 1, d); }
export function addDays(key, n) { const d = parseKey(key); d.setDate(d.getDate() + n); return dateKey(d); }
export const daysBetween = (a, b) => Math.round((parseKey(b) - parseKey(a)) / 86400000);
/** Monday of the week that contains `key` */
export function weekStart(key) { const d = parseKey(key); return addDays(key, -((d.getDay() + 6) % 7)); }
export const fmtDay = (key) => { const d = parseKey(key); return `${d.getMonth() + 1}/${d.getDate()}`; };
const WD = ["日", "月", "火", "水", "木", "金", "土"];
export const fmtDayLong = (key) => { const d = parseKey(key); return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日（${WD[d.getDay()]}）`; };
export function agoLabel(key, today) {
  const n = daysBetween(key, today);
  return n <= 0 ? "今日" : n === 1 ? "昨日" : n < 7 ? `${n}日前` : n < 35 ? `${Math.floor(n / 7)}週間前` : `${Math.floor(n / 30)}か月前`;
}

// ---- dashboard -------------------------------------------------------------
/** month: 0-11. Weeks start on Monday; each cell {key, day, inMonth, trained, today, future}. */
export function monthGrid(year, month, sets, today = dateKey()) {
  const days = new Set(counted(sets).map((s) => s.date));
  const first = dateKey(new Date(year, month, 1));
  let key = weekStart(first);
  const weeks = [];
  for (let w = 0; w < 6; w++) {
    const row = [];
    for (let i = 0; i < 7; i++, key = addDays(key, 1)) {
      const d = parseKey(key);
      row.push({ key, day: d.getDate(), inMonth: d.getMonth() === month, trained: days.has(key), today: key === today, future: key > today });
    }
    if (w >= 4 && !row.some((c) => c.inMonth)) break;
    weeks.push(row);
  }
  const prefix = `${year}-${p2(month + 1)}-`;
  return { weeks, monthDays: [...days].filter((k) => k.startsWith(prefix)).length, totalDays: days.size };
}

/** rolling 7 / 28 days, all time, and six calendar weeks (five weeks ago ... this week) */
export function volumeSummary(sets, today = dateKey()) {
  const all = counted(sets);
  const sum = (from) => all.reduce((a, s) => a + (s.date >= from && s.date <= today ? volumeOf(s) : 0), 0);
  const w0 = weekStart(today);
  const weeks = [];
  for (let i = 5; i >= 0; i--) {
    const start = addDays(w0, -7 * i), end = addDays(start, 6);
    const inWeek = all.filter((s) => s.date >= start && s.date <= end);
    weeks.push({ start, label: i === 0 ? "今週" : i === 1 ? "先週" : `${i}週前`, volume: inWeek.reduce((a, s) => a + volumeOf(s), 0),
      sets: inWeek.length, days: new Set(inWeek.map((s) => s.date)).size });
  }
  return { last7: sum(addDays(today, -6)), last28: sum(addDays(today, -27)), total: all.reduce((a, s) => a + volumeOf(s), 0), weeks };
}

// ---- per exercise ----------------------------------------------------------
/** personal records (assisted sets do not count) */
export function prOf(sets, exercise) {
  let maxWeightKg = null, maxE1rmKg = null, weightDate = null, e1rmDate = null;
  for (const s of counted(sets)) {
    if (s.exercise !== exercise || s.assisted || !(s.weightKg > 0) || !(s.reps > 0)) continue;
    if (maxWeightKg == null || s.weightKg > maxWeightKg) { maxWeightKg = s.weightKg; weightDate = s.date; }
    const e = e1rm(s.weightKg, s.reps);
    if (e != null && (maxE1rmKg == null || e > maxE1rmKg)) { maxE1rmKg = e; e1rmDate = s.date; }
  }
  return { maxWeightKg, maxE1rmKg, weightDate, e1rmDate };
}
const byOrder = (a, b) => (a.order ?? 0) - (b.order ?? 0) || (a.createdAt ?? 0) - (b.createdAt ?? 0);
/** the most recent session of `exercise` before `before` (today): {date, sets, avgScore} or null */
export function lastSession(sets, exercise, before = dateKey()) {
  const mine = counted(sets).filter((s) => s.exercise === exercise && s.date < before);
  if (!mine.length) return null;
  const date = mine.reduce((m, s) => (s.date > m ? s.date : m), "");
  const rows = mine.filter((s) => s.date === date).sort(byOrder);
  const sc = rows.map((s) => s.score).filter(fin);
  return { date, sets: rows, avgScore: sc.length ? sc.reduce((a, b) => a + b, 0) / sc.length : null };
}
/** today's rows of one exercise in table order (performed or still planned, demo rows included) */
export const rowsOf = (sets, exercise, date) => sets.filter((s) => s.exercise === exercise && s.date === date).sort(byOrder);

/** one point per training day: max weight, best e1RM, volume, mean form score */
export function exerciseSeries(sets, exercise) {
  const days = new Map();
  for (const s of counted(sets)) {
    if (s.exercise !== exercise) continue;
    const d = days.get(s.date) || { date: s.date, maxWeightKg: null, maxE1rmKg: null, volumeKg: 0, scores: [], nSets: 0, holdS: 0 };
    d.nSets++;
    d.volumeKg += volumeOf(s);
    if (s.holdS > 0) d.holdS = Math.max(d.holdS, s.holdS);
    if (s.weightKg > 0 && s.reps > 0 && !s.assisted) {
      d.maxWeightKg = Math.max(d.maxWeightKg ?? 0, s.weightKg);
      d.maxE1rmKg = Math.max(d.maxE1rmKg ?? 0, e1rm(s.weightKg, s.reps));
    }
    if (fin(s.score)) d.scores.push(s.score);
    days.set(s.date, d);
  }
  return [...days.values()].sort((a, b) => (a.date < b.date ? -1 : 1)).map((d) => ({
    date: d.date, maxWeightKg: d.maxWeightKg, maxE1rmKg: d.maxE1rmKg, volumeKg: d.volumeKg, nSets: d.nSets, holdS: d.holdS || null,
    avgScore: d.scores.length ? d.scores.reduce((a, b) => a + b, 0) / d.scores.length : null,
  }));
}

/** sets per body part: this week and last week. partOf(exerciseKey) -> body part key */
export function weeklyPartSets(sets, partOf, parts, today = dateKey()) {
  const w0 = weekStart(today), w1 = addDays(w0, -7);
  const out = Object.fromEntries(parts.map((p) => [p, { thisWeek: 0, lastWeek: 0 }]));
  for (const s of counted(sets)) {
    const p = out[partOf(s.exercise)];
    if (!p) continue;
    if (s.date >= w0 && s.date <= addDays(w0, 6)) p.thisWeek++;
    else if (s.date >= w1 && s.date < w0) p.lastWeek++;
  }
  return out;
}

/** sessions (one per training day), newest first: {date, volume, nSets, avgScore, exercises: [{exercise, sets}]} */
export function sessions(sets, { includeDemo = false } = {}) {
  const days = new Map();
  for (const s of sets) {
    if (!isDone(s) || (s.demo && !includeDemo)) continue;
    const d = days.get(s.date) || { date: s.date, volume: 0, nSets: 0, scores: [], ex: new Map() };
    d.volume += s.demo ? 0 : volumeOf(s);
    d.nSets++;
    if (fin(s.score)) d.scores.push(s.score);
    if (!d.ex.has(s.exercise)) d.ex.set(s.exercise, []);
    d.ex.get(s.exercise).push(s);
    days.set(s.date, d);
  }
  return [...days.values()].sort((a, b) => (a.date < b.date ? 1 : -1)).map((d) => ({
    date: d.date, volume: d.volume, nSets: d.nSets,
    avgScore: d.scores.length ? d.scores.reduce((a, b) => a + b, 0) / d.scores.length : null,
    exercises: [...d.ex].map(([exercise, rows]) => ({ exercise, sets: rows.sort(byOrder) })),
  }));
}

// ---- export ----------------------------------------------------------------
const csvSafeText = (v) => { const t = v == null ? "" : String(v); return /^[=+\-@\t\r]/.test(t) ? `'${t}` : t; };
const csvCell = (v) => { const t = v == null ? "" : String(v); return /[",\n\r]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
/** every performed set as CSV (kg, one row per set). nameOf(key) -> {nameJa, bodyPartJa} */
export function toCSV(sets, nameOf) {
  const head = ["date", "exercise_id", "exercise", "body_part", "set", "weight_kg", "reps", "hold_s", "est_1rm_kg", "volume_kg",
    "form_score", "best_velocity_mps", "assisted", "source", "memo"];
  const rows = sets.filter(isDone).slice().sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.exercise < b.exercise ? -1 : a.exercise > b.exercise ? 1 : byOrder(a, b)));
  const perDay = new Map();
  const lines = rows.map((s) => {
    const k = `${s.date}|${s.exercise}`;
    perDay.set(k, (perDay.get(k) || 0) + 1);
    const info = nameOf(s.exercise) || {};
    const e = e1rm(s.weightKg, s.reps);
    return [s.date, csvSafeText(s.exercise), csvSafeText(info.nameJa || s.exercise), csvSafeText(info.bodyPartJa || ""), perDay.get(k), s.weightKg ?? "", s.reps ?? "", s.holdS ?? "",
      e == null ? "" : e.toFixed(1), volumeOf(s) || "", fin(s.score) ? Math.round(s.score) : "", fin(s.bestVel) ? s.bestVel.toFixed(2) : "",
      s.assisted ? 1 : 0, s.demo ? "demo" : s.source || "manual", csvSafeText(s.memo || "")].map(csvCell).join(",");
  });
  return [head.join(","), ...lines].join("\r\n") + "\r\n";
}

// ---- camera -> log ---------------------------------------------------------
/** what one analysed set writes into its table row */
export function rowFromResult(res) {
  const s = res.summary || {}, iso = res.exercise?.mode === "isometric";
  const n = (res.units || []).length;
  const lost = (s.lostPoints || []).slice(0, 2).map((l) => `${l.label}（−${(Number(l.avgDeduction) || 0).toFixed(1)}）`);
  return {
    reps: iso ? null : n,
    holdS: iso ? Math.round(s.holdS || 0) : null,
    score: fin(s.scoreAvg) ? Math.round(s.scoreAvg * 10) / 10 : null,
    bestVel: fin(s.velocityBest) ? s.velocityBest : null,
    memo: lost.length ? `改善: ${lost.join(" / ")}` : "",
  };
}
