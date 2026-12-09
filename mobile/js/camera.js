// Camera (getUserMedia), recording (MediaRecorder) and Screen Wake Lock.

/** Wait until a video element has its first frame, rejecting cleanly on decode error or timeout. */
export function waitLoadedData(video, timeoutMs = 15_000) {
  if (video.readyState >= 2) return Promise.resolve();
  return new Promise((resolve, reject) => {
    let done = false;
    const finish = (fn, arg) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      video.removeEventListener("loadeddata", onOk);
      video.removeEventListener("error", onErr);
      fn(arg);
    };
    const onOk = () => finish(resolve);
    const onErr = () => {
      const code = video.error?.code;
      finish(reject, new Error(code === 4 ? "この動画形式には対応していません" : "映像を読み込めませんでした"));
    };
    const timer = setTimeout(() => finish(reject, new Error("映像の読み込みがタイムアウトしました")), timeoutMs);
    video.addEventListener("loadeddata", onOk, { once: true });
    video.addEventListener("error", onErr, { once: true });
  });
}

export async function openCamera(video, facing = "environment") {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("このブラウザはカメラに対応していません（HTTPS が必要です）");
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: false,
    video: {
      facingMode: { ideal: facing },
      width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30, max: 60 },
    },
  });
  try {
    video.srcObject = stream;
    video.muted = true;
    video.setAttribute("playsinline", "");
    await video.play();
    await waitLoadedData(video);
  } catch (e) {
    stopStream(stream);
    video.srcObject = null;
    throw e;
  }
  const settings = stream.getVideoTracks()[0]?.getSettings?.() || {};
  return { stream, facing: settings.facingMode || facing };
}

export function stopStream(stream) {
  stream?.getTracks().forEach((t) => t.stop());
}

/** First supported container: iOS Safari -> mp4 (H.264), Chrome/Android -> webm (VP9/VP8). */
export function pickMime() {
  if (typeof MediaRecorder === "undefined") return null;
  const cands = [
    "video/mp4;codecs=avc1.42E01E", "video/mp4;codecs=avc1", "video/mp4",
    "video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm",
  ];
  return cands.find((m) => MediaRecorder.isTypeSupported?.(m)) || "";
}

export class Recorder {
  constructor() { this.rec = null; this.chunks = []; this.blob = null; this.mime = ""; this._onDone = null; }

  get active() { return !!this.rec && this.rec.state !== "inactive"; }

  start(stream) {
    this.blob = null;
    this.chunks = [];
    this._onDone = null;
    this.mime = pickMime();
    if (this.mime === null) throw new Error("MediaRecorder 非対応のため録画できません");
    const opts = this.mime ? { mimeType: this.mime, videoBitsPerSecond: 4_000_000 } : {};
    this.rec = new MediaRecorder(stream, opts);
    this.mime = this.rec.mimeType || this.mime || "video/webm";
    this.rec.ondataavailable = (e) => { if (e.data && e.data.size) this.chunks.push(e.data); };
    this.rec.onerror = (e) => {
      console.error("MediaRecorder error", e?.error || e);
      this.chunks = [];
      this.blob = null;
      const done = this._onDone;
      this._onDone = null;
      if (done) done(null);
    };
    this.rec.start(1000);
  }

  stop() {
    return new Promise((resolve) => {
      if (!this.rec || this.rec.state === "inactive") {
        this.chunks = [];
        return resolve(this.blob);
      }
      let settled = false;
      const done = (blob) => {
        if (settled) return;
        settled = true;
        this._onDone = null;
        this.chunks = [];
        resolve(blob);
      };
      this._onDone = done;
      this.rec.onstop = () => {
        const blob = this.chunks.length ? new Blob(this.chunks, { type: this.mime.split(";")[0] }) : null;
        this.blob = blob;
        done(blob);
      };
      try {
        this.rec.stop();
      } catch (e) {
        console.error("MediaRecorder stop failed", e);
        done(null);
      }
    });
  }

  get ext() { return /mp4/.test(this.mime) ? "mp4" : "webm"; }
}

/** Download a blob, or hand it to the share sheet (iOS: "ビデオを保存"). */
export async function saveBlob(blob, filename, preferShare = false) {
  const file = new File([blob], filename, { type: blob.type });
  if (preferShare && navigator.canShare?.({ files: [file] })) {
    try { await navigator.share({ files: [file], title: filename }); return "shared"; }
    catch (e) { if (e.name === "AbortError") return "cancelled"; }
  }
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
  return "downloaded";
}

/** Keeps the screen on while recording (re-acquired after tab switches). */
export class WakeLock {
  constructor() { this.lock = null; this.wanted = false; this._onVis = () => this._reacquire(); }
  get supported() { return "wakeLock" in navigator; }
  async acquire() {
    this.wanted = true;
    document.addEventListener("visibilitychange", this._onVis);
    return this._request();
  }
  async _request() {
    if (!this.supported) return false;
    if (this.lock) return true;      // already held (countdown -> set): no second sentinel
    try {
      this.lock = await navigator.wakeLock.request("screen");
      this.lock.addEventListener?.("release", () => { this.lock = null; });
      return true;
    } catch (e) { return false; }
  }
  _reacquire() { if (this.wanted && document.visibilityState === "visible" && !this.lock) this._request(); }
  async release() {
    this.wanted = false;
    document.removeEventListener("visibilitychange", this._onVis);
    try { await this.lock?.release(); } catch (e) { /* ignore */ }
    this.lock = null;
  }
}
