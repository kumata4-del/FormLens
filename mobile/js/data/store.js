// Persistent training log. Everything lives in IndexedDB (works offline in the
// gym): the sets, the form reports of filmed sets and the app settings.
//   sets     one row of a set table            (key: id)
//   reports  analysis result of a filmed set   (key: id)   -> re-opened from the history
//   kv       settings / UI state               (key: key)
// The sets and kv stores are small and are mirrored in memory after init(), so
// the views read synchronously; reports are loaded on demand.
// Without IndexedDB (private mode, Node tests) the same API runs on a Map.

export const DB_NAME = "formlens", DB_VERSION = 1, BACKUP_VERSION = 1;
const STORES = { sets: "id", reports: "id", kv: "key" };

const req = (r) => new Promise((ok, fail) => { r.onsuccess = () => ok(r.result); r.onerror = () => fail(r.error); });

export class IdbBackend {
  constructor(idb = globalThis.indexedDB, name = DB_NAME) { this.idb = idb; this.name = name; this.db = null; this._opening = null; this.persistent = true; }
  async open() {
    if (this.db) return this;
    if (this._opening) return this._opening;
    this._opening = (async () => {
      const r = this.idb.open(this.name, DB_VERSION);
      r.onupgradeneeded = () => {
        const db = r.result;
        for (const [store, keyPath] of Object.entries(STORES)) {
          if (db.objectStoreNames.contains(store)) continue;
          const os = db.createObjectStore(store, { keyPath });
          if (store === "sets") { os.createIndex("date", "date"); os.createIndex("exercise", "exercise"); }
          if (store === "reports") os.createIndex("setId", "setId");
        }
      };
      const db = await req(r);
      db.onversionchange = () => { db.close(); if (this.db === db) this.db = null; };
      db.onclose = () => { if (this.db === db) this.db = null; };
      this.db = db;
      return this;
    })().finally(() => { this._opening = null; });
    return this._opening;
  }
  async _ensureOpen() {
    if (!this.db) await this.open();
    return this.db;
  }
  async _tx(stores, mode, fn) {
    const db = await this._ensureOpen();
    return new Promise((ok, fail) => {
      const tx = db.transaction(stores, mode);
      let out;
      tx.oncomplete = () => ok(out);
      tx.onerror = tx.onabort = () => fail(tx.error || new Error("transaction aborted"));
      out = fn(tx);
    });
  }
  async getAll(store) { const db = await this._ensureOpen(); return req(db.transaction(store).objectStore(store).getAll()); }
  async get(store, key) { const db = await this._ensureOpen(); return req(db.transaction(store).objectStore(store).get(key)); }
  put(store, value) { return this._tx([store], "readwrite", (tx) => { tx.objectStore(store).put(value); }); }
  delete(store, key) { return this._tx([store], "readwrite", (tx) => { tx.objectStore(store).delete(key); }); }
  /** delete multiple [store, key] pairs atomically in one transaction */
  deleteMany(items) {
    if (!items?.length) return Promise.resolve();
    const stores = [...new Set(items.map(([s]) => s))];
    return this._tx(stores, "readwrite", (tx) => {
      for (const [s, k] of items) tx.objectStore(s).delete(k);
    });
  }
  /** replace = clear the stores first; all in one transaction (a failed import changes nothing) */
  bulk(data, replace) {
    const names = Object.keys(data);
    return this._tx(names, "readwrite", (tx) => {
      for (const n of names) {
        const os = tx.objectStore(n);
        if (replace) os.clear();
        for (const v of data[n]) os.put(v);
      }
    });
  }
}

export class MemoryBackend {
  constructor() { this.persistent = false; this.data = Object.fromEntries(Object.keys(STORES).map((s) => [s, new Map()])); }
  async open() { return this; }
  async getAll(store) { return [...this.data[store].values()].map((v) => structuredClone(v)); }
  async get(store, key) { const v = this.data[store].get(key); return v === undefined ? undefined : structuredClone(v); }
  async put(store, value) { this.data[store].set(value[STORES[store]], structuredClone(value)); }
  async delete(store, key) { this.data[store].delete(key); }
  async deleteMany(items) { for (const [s, k] of items || []) this.data[s].delete(k); }
  async bulk(data, replace) {
    for (const [n, rows] of Object.entries(data)) {
      if (replace) this.data[n].clear();
      for (const v of rows) this.data[n].set(v[STORES[n]], structuredClone(v));
    }
  }
}

const uid = () => (globalThis.crypto?.randomUUID ? crypto.randomUUID() : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);
const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const jsonSafe = (v) => JSON.parse(JSON.stringify(v, (k, x) => (typeof x === "number" && !Number.isFinite(x) ? null : x)));

/** a stored set with every field present and typed (also used to validate imports) */
export function cleanSet(s) {
  if (!s || typeof s !== "object" || typeof s.exercise !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(String(s.date))) return null;
  const pos = (v) => (num(v) != null && v > 0 ? v : null);
  return {
    id: typeof s.id === "string" && s.id ? s.id : uid(), date: s.date, exercise: s.exercise,
    order: num(s.order) ?? 0, weightKg: num(s.weightKg) != null && s.weightKg >= 0 ? s.weightKg : null,
    reps: pos(s.reps) != null ? Math.round(s.reps) : null, holdS: pos(s.holdS), targetReps: pos(s.targetReps),
    assisted: !!s.assisted, memo: typeof s.memo === "string" ? s.memo.slice(0, 400) : "",
    score: num(s.score), bestVel: num(s.bestVel), reportId: typeof s.reportId === "string" ? s.reportId : null,
    source: ["manual", "camera", "demo"].includes(s.source) ? s.source : "manual", demo: !!s.demo,
    createdAt: num(s.createdAt) ?? Date.now(), updatedAt: num(s.updatedAt) ?? Date.now(),
  };
}

/** a stored form report validated before persisting (blocks malformed imports) */
export function cleanReport(r) {
  if (!r || typeof r !== "object" || typeof r.id !== "string" || !r.id) return null;
  const res = r.result;
  if (!res || typeof res !== "object" || Array.isArray(res)) return null;
  if (!res.summary || typeof res.summary !== "object" || Array.isArray(res.summary)) return null;
  if (res.units !== undefined && !Array.isArray(res.units)) return null;
  if (res.exercise !== undefined && (!res.exercise || typeof res.exercise !== "object" || Array.isArray(res.exercise))) return null;
  const out = {
    id: r.id,
    setId: typeof r.setId === "string" ? r.setId : null,
    createdAt: num(r.createdAt) ?? Date.now(),
    result: res,
  };
  if (typeof r.exercise === "string") out.exercise = r.exercise;
  if (typeof r.date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(r.date)) out.date = r.date;
  return jsonSafe(out);
}

export class Store extends EventTarget {
  constructor(backend) { super(); this.backend = backend; this.sets = []; this.kv = new Map(); this._q = Promise.resolve(); }
  get persistent() { return this.backend.persistent; }
  _enqueue(fn) {
    const run = this._q.then(fn, fn);
    this._q = run.catch(() => {});
    return run;
  }
  async init() {
    await this.backend.open();
    this.sets = (await this.backend.getAll("sets")).map(cleanSet).filter(Boolean);
    this.kv = new Map((await this.backend.getAll("kv")).map((r) => [r.key, r.value]));
    return this;
  }
  _changed(what) { this.dispatchEvent(new CustomEvent("change", { detail: what })); }

  // ---- settings / UI state
  get(key, dflt = null) { return this.kv.has(key) ? this.kv.get(key) : dflt; }
  set(key, value) {
    return this._enqueue(async () => {
      const safe = jsonSafe(value);
      await this.backend.put("kv", { key, value: safe });
      this.kv.set(key, value);
    });
  }

  // ---- sets
  /** silent: no change event (typing in the set table must not re-render it) */
  addSet(partial, { silent = false } = {}) {
    return this._enqueue(async () => {
      const now = Date.now();
      const s = cleanSet({ ...partial, id: partial.id || uid(), createdAt: now, updatedAt: now });
      if (!s) throw new Error("invalid set");
      await this.backend.put("sets", s);
      this.sets.push(s);
      if (!silent) this._changed("sets");
      return s;
    });
  }
  updateSet(id, patch, { silent = false } = {}) {
    return this._enqueue(async () => {
      const i = this.sets.findIndex((s) => s.id === id);
      if (i < 0) return null;
      const s = cleanSet({ ...this.sets[i], ...patch, id, updatedAt: Date.now() });
      if (!s) throw new Error("invalid set");
      await this.backend.put("sets", s);
      const idx = this.sets.findIndex((x) => x.id === id);
      if (idx >= 0) this.sets[idx] = s;
      if (!silent) this._changed("sets");
      return s;
    });
  }
  deleteSet(id, { silent = false } = {}) {
    return this._enqueue(async () => {
      const s = this.sets.find((x) => x.id === id);
      if (!s) return;
      if (s.reportId && typeof this.backend.deleteMany === "function") {
        await this.backend.deleteMany([["sets", id], ["reports", s.reportId]]);
      } else {
        await this.backend.delete("sets", id);
        if (s.reportId) await this.backend.delete("reports", s.reportId);
      }
      this.sets = this.sets.filter((x) => x.id !== id);
      if (!silent) this._changed("sets");
    });
  }
  /** planned rows that were never performed: all of them before `today`, blank ones of any day */
  async prune(today) {
    const blank = (s) => s.weightKg == null && !s.targetReps && !s.memo;
    const stale = this.sets.filter((s) => !(s.reps > 0 || s.holdS > 0) && (s.date < today || blank(s)));
    for (const s of stale) await this.deleteSet(s.id, { silent: true });
    return stale.length;
  }

  // ---- form reports of filmed sets
  async saveReport(setId, result, extra = {}) {
    const rec = { id: uid(), setId, createdAt: Date.now(), ...extra, result: jsonSafe(result) };
    await this.backend.put("reports", rec);
    return rec.id;
  }
  getReport(id) { return this.backend.get("reports", id); }

  // ---- backup
  async exportAll() {
    return { app: "formlens", version: BACKUP_VERSION, exportedAt: new Date().toISOString(),
      sets: this.sets.map((s) => ({ ...s })), reports: await this.backend.getAll("reports"),
      // only the settings travel with a backup (not the running timer or the open screen)
      kv: [...this.kv].filter(([key]) => key === "settings").map(([key, value]) => ({ key, value })) };
  }
  /** mode "replace": restore the backup as it is; "merge": add to / overwrite by id. Returns the counts. */
  async importAll(data, { mode = "replace" } = {}) {
    if (!data || data.app !== "formlens" || !Array.isArray(data.sets)) throw new Error("FORMLENS のバックアップファイルではありません");
    if (data.version > BACKUP_VERSION) throw new Error("新しいバージョンのバックアップです。アプリを更新してください");
    const sets = data.sets.map(cleanSet).filter(Boolean);
    const reports = (Array.isArray(data.reports) ? data.reports : []).map(cleanReport).filter(Boolean);
    const kv = (Array.isArray(data.kv) ? data.kv : []).filter((r) => r && r.key === "settings" && r.value && typeof r.value === "object");
    await this.backend.bulk({ sets, reports, kv }, mode === "replace");
    await this.init();
    this._changed("import");
    return { sets: sets.length, reports: reports.length, skipped: data.sets.length - sets.length };
  }
  async clearAll() {
    await this.backend.bulk({ sets: [], reports: [], kv: [] }, true);
    await this.init();
    this._changed("import");
  }
}

/** IndexedDB when available, otherwise an in-memory store (store.persistent === false) */
export async function openStore() {
  if (globalThis.indexedDB) {
    try { return await new Store(new IdbBackend()).init(); }
    catch (e) { console.warn("IndexedDB unavailable, data will not be kept", e); }
  }
  return new Store(new MemoryBackend()).init();
}
