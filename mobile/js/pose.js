// MediaPipe Pose Landmarker running in the browser (@mediapipe/tasks-vision).
// GPU delegate first, CPU fallback. Lite / Full models.

export const TASKS_VISION_VERSION = "1.2.3";
const CDN = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${TASKS_VISION_VERSION}`;
export const MODEL_URLS = {
  lite: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
  full: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task",
};

let visionMod = null, fileset = null, visionPromise = null;

async function loadVision() {
  if (visionMod && fileset) return visionMod;
  if (!visionPromise) {
    visionPromise = (async () => {
      if (!visionMod) visionMod = await import(`${CDN}/vision_bundle.mjs`);
      if (!fileset) fileset = await visionMod.FilesetResolver.forVisionTasks(`${CDN}/wasm`);
      return visionMod;
    })().catch((e) => { visionPromise = null; throw e; });
  }
  return visionPromise;
}

export class PoseEstimator {
  constructor() {
    this.landmarker = null; this.model = null; this.masks = false; this.delegate = null; this.lastTs = -1;
    this._loading = null; this._loadKey = null; this._loadSeq = 0;
  }

  /** (Re)create the landmarker. Returns the delegate actually used. */
  async load(model = "lite", masks = false, onStatus = () => {}) {
    if (this.landmarker && this.model === model && this.masks === masks) return this.delegate;
    const key = `${model}|${masks}`;
    if (this._loading && this._loadKey === key) return this._loading;
    const prev = this._loading;
    const seq = ++this._loadSeq;
    this._loadKey = key;
    const p = (async () => {
      if (prev) await prev.catch(() => {});
      if (seq !== this._loadSeq) return this.delegate;
      if (this.landmarker && this.model === model && this.masks === masks) return this.delegate;
      onStatus("姿勢推定モデルを読み込み中…");
      const { PoseLandmarker } = await loadVision();
      if (seq !== this._loadSeq) return this.delegate;
      this.close();
      const mk = (delegate) => PoseLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: MODEL_URLS[model], delegate },
        runningMode: "VIDEO",
        numPoses: 1,
        minPoseDetectionConfidence: 0.5,
        minPosePresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
        outputSegmentationMasks: masks,
      });
      let lm = null, del = null;
      try {
        lm = await mk("GPU");
        del = "GPU";
      } catch (e) {
        console.warn("GPU delegate unavailable, falling back to CPU", e);
        lm = await mk("CPU");
        del = "CPU";
      }
      if (seq !== this._loadSeq) {
        try { lm.close(); } catch (e) { /* ignore */ }
        return this.delegate;
      }
      this.landmarker = lm;
      this.delegate = del;
      this.model = model;
      this.masks = masks;
      onStatus("");
      return this.delegate;
    })().finally(() => {
      if (this._loading === p) { this._loading = null; this._loadKey = null; }
    });
    this._loading = p;
    return p;
  }

  /**
   * Run on the current video frame. Returns {landmarks, world, mask} or null.
   * Timestamps must increase strictly (ms).
   */
  detect(video, tsMs) {
    if (!this.landmarker) return null;
    const ts = Math.max(tsMs, this.lastTs + 1);
    this.lastTs = ts;
    let out = null;
    // callback form: no mask copy inside MediaPipe; masks are only valid
    // during the callback, so the needed data is copied here
    this.landmarker.detectForVideo(video, ts, (res) => {
      if (!res.landmarks?.length) return;
      let mask = null;
      if (this.masks && res.segmentationMasks?.length) {
        const m = res.segmentationMasks[0];
        mask = { data: new Float32Array(m.getAsFloat32Array()), width: m.width, height: m.height };
      }
      out = { landmarks: res.landmarks[0].map((l) => ({ x: l.x, y: l.y, z: l.z, visibility: l.visibility })),
        world: res.worldLandmarks?.[0]?.map((l) => ({ x: l.x, y: l.y, z: l.z })) || null, mask };
    });
    return out;
  }

  close() { try { this.landmarker?.close(); } catch (e) { /* ignore */ } this.landmarker = null; this.model = null; this.lastTs = -1; }
}
