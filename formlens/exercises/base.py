"""Declarative exercise plugin interface.

An exercise is a subclass of :class:`BaseExercise` that *declares*:

    key, name, name_ja, body_part, mode, camera_angle      identity / UX
    variants        auto-classified variations (shown as names, not errors)
    rep_tags        per-rep classifications (e.g. squat depth)
    tracked_metrics per-frame metrics -> HUD left panel + skeleton colours
    contour_checks  silhouette (mask) checks such as the lumbar window
    scoring_rules   100-point deductions, thresholds and feedback text
    ghost_*         ideal posture keyframes for the proportional ghost

and implements one signal:

    excursion(ctx)  rep_based: 0 at the start position, increasing away from it
    holding(ctx)    isometric: bool per frame, True while the hold is held

Subclasses register themselves automatically (``__init_subclass__``) as soon
as their module is imported; every module in ``formlens.exercises`` is
imported on start-up, so adding a file is enough to add an exercise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, ClassVar, Optional, Union

import numpy as np

from .. import specs
from ..core.context import Context
from ..core.contour import LumbarROI
from ..core.ghost_model import GhostModel, interp_keyframes

REGISTRY: dict[str, type["BaseExercise"]] = {}

BODY_PARTS = specs.body_parts() or {
    "legs": "脚・臀部", "chest": "胸", "back": "背中",
    "shoulders": "肩", "arms": "腕", "core": "体幹",
}
CAMERA_LABELS = specs.camera_labels() or {
    "side": "側面", "front": "正面", "back": "背面", "oblique": "斜め前",
}
MUSCLES = specs.muscles()      # muscle key -> Japanese name

Range = Optional[tuple]  # (lo, hi) with None for open ends


def in_range(v: float, rng: Range) -> bool:
    if rng is None or v is None or not np.isfinite(v):
        return True
    lo, hi = rng
    return (lo is None or v >= lo) and (hi is None or v <= hi)


@dataclass
class Metric:
    """A per-frame metric shown on the HUD and usable by scoring rules."""
    key: str
    label: str                                  # HUD label, e.g. "KNEE"
    fn: Callable[[Context], np.ndarray]
    unit: str = "°"
    good: Range = None                          # live "good" band
    warn: Range = None                          # live "caution" band (outside -> bad)
    phases: Optional[tuple] = None              # status evaluated only in these phases
    segments: tuple = ()                        # skeleton segments it colours
    fmt: str = "{:.0f}"
    hud: bool = True
    label_ja: str = ""
    views: Optional[tuple] = None               # only for these camera views

    def status(self, v: float, phase: str) -> str:
        if v is None or not np.isfinite(v):
            return ""
        if self.phases is not None and phase not in self.phases:
            return ""
        if self.good is None and self.warn is None:
            return ""
        if in_range(v, self.good):
            return "good"
        if self.warn is not None and in_range(v, self.warn):
            return "warn"
        return "bad"


@dataclass
class ContourCheck:
    """Silhouette check inside a lumbar ROI; becomes a Metric.

    relative=True reports the change from the start posture, which cancels
    clothing / body-shape offsets."""
    key: str = "low_back"
    label: str = "LOW BACK"
    label_ja: str = "腰部の丸まり/反り"
    roi: LumbarROI = field(default_factory=LumbarROI)
    relative: bool = True
    good: Range = (-8, 8)
    warn: Range = (-15, 15)
    phases: Optional[tuple] = None
    segments: tuple = ("trunk",)
    views: Optional[tuple] = ("side",)          # the back edge is a silhouette only side-on

    def to_metric(self) -> Metric:
        roi, rel = self.roi, self.relative

        def fn(ctx: Context) -> np.ndarray:
            x = ctx.lumbar_curve(roi)
            return ctx.relative_to_baseline(x) if rel else x
        return Metric(self.key, self.label, fn, "°", self.good, self.warn, self.phases,
                      self.segments, "{:+.0f}", True, self.label_ja, self.views)


Feature = Union[str, Callable]


@dataclass
class Rule:
    """One scoring item: no deduction inside ``good``; the deduction grows
    linearly to ``max_deduction`` at ``tolerance`` beyond the threshold.

    feature: "metric@agg[/PHASE]" (agg: min max mean range start turn end
             absmax std delta_max delta_min) or a built-in rep feature
             (ecc_time con_time turn_time rep_time con_v_mean con_v_peak
             ecc_v_mean rom_cm) or a callable (ctx, rep_or_window) -> float.
    Messages are str.format'ed with value, lo, hi, unit.
    """
    key: str
    label: str
    feature: Feature
    good: Range
    tolerance: float
    max_deduction: float
    unit: str = "°"
    fmt: str = "{:.0f}"
    good_msg: str = ""
    low_msg: str = ""
    high_msg: str = ""
    advice_low: str = ""
    advice_high: str = ""
    variants: Optional[tuple] = None
    views: Optional[tuple] = None

    def evaluate(self, value: float) -> tuple[float, str]:
        """-> (deduction, side) where side in {'', 'low', 'high'}"""
        if value is None or not np.isfinite(value) or self.good is None:
            return 0.0, ""
        lo, hi = self.good
        if lo is not None and value < lo:
            frac = 1.0 if self.tolerance <= 0 else min(1.0, (lo - value) / self.tolerance)
            return frac * self.max_deduction, "low"
        if hi is not None and value > hi:
            frac = 1.0 if self.tolerance <= 0 else min(1.0, (value - hi) / self.tolerance)
            return frac * self.max_deduction, "high"
        return 0.0, ""

    def fmt_value(self, v: float) -> str:
        return "--" if v is None or not np.isfinite(v) else self.fmt.format(v)

    def message(self, kind: str, value: float) -> str:
        lo, hi = self.good if self.good else (None, None)
        tpl = {"good": self.good_msg, "low": self.low_msg, "high": self.high_msg}[kind]
        return tpl.format(value=self.fmt_value(value), lo=lo, hi=hi, unit=self.unit)


@dataclass
class Variant:
    key: str
    label: str              # HUD (English)
    label_ja: str
    when: Optional[Callable[[Context], bool]] = None   # None = default


@dataclass
class RepTag:
    key: str
    label_ja: str
    classify: Callable      # (ctx, rep) -> str


_SIMPLE = ("name", "name_ja", "body_part", "order", "mode", "description_ja", "first_phase",
           "min_rom_frac", "min_rep_s", "min_rom", "velocity_point", "velocity_axis", "window_s",
           "excursion_unit")


def apply_spec(cls, spec: dict) -> None:
    """Build the declarations of ``cls`` from its specs/exercises.json entry."""
    R = specs.as_range
    tup = lambda v: None if v is None else tuple(v)
    for k in _SIMPLE:
        if k in spec:
            setattr(cls, k, spec[k])
    if "camera_angle" in spec:
        cls.camera_angle = tuple(spec["camera_angle"])
    cls.rep_angle = dict(spec["rep_angle"]) if spec.get("rep_angle") else None
    cls.primary_muscles = tuple(spec.get("primary_muscles", ()))
    cls.how_to = spec.get("how_to")
    inline_m = {m.key: m for m in cls.tracked_metrics}
    inline_r = {r.key: r for r in cls.scoring_rules}
    inline_v = {v.key: v for v in cls.variants}
    inline_t = {t.key: t for t in cls.rep_tags}
    cls._inline = {"metrics": inline_m, "rules": inline_r, "variants": inline_v,
                   "contour": {c.key: c for c in cls.contour_checks},
                   "ghost_keyframes": list(cls.ghost_keyframes)}

    def need(table, inline, key, what):
        fn = table.get(key)
        if fn is None and key in inline:
            fn = inline[key]
        if fn is None:
            raise TypeError(f"exercise {cls.key!r}: no {what} function for {key!r} "
                            f"(declared in specs/exercises.json)")
        return fn

    metrics = []
    for m in spec.get("metrics", []):
        fn = need(cls.metric_fns, {k: v.fn for k, v in inline_m.items()}, m["key"], "metric")
        metrics.append(Metric(m["key"], m["label"], fn, m.get("unit", "°"), R(m.get("good")),
                              R(m.get("warn")), tup(m.get("phases")), tuple(m.get("segments", ())),
                              m.get("fmt", "{:.0f}"), m.get("hud", True), m.get("label_ja", ""),
                              tup(m.get("views"))))
    cls.tracked_metrics = metrics
    contours = []
    for c in spec.get("contour_checks", []):
        roi = c.get("roi") or {}
        contours.append(ContourCheck(
            c.get("key", "low_back"), c.get("label", "LOW BACK"), c.get("label_ja", "腰部の丸まり/反り"),
            LumbarROI(tuple(roi.get("s_range", (0.12, 0.55))), roi.get("depth", 0.45), roi.get("n_rays", 12)),
            c.get("relative", True), R(c.get("good", [-8, 8])), R(c.get("warn", [-15, 15])),
            tup(c.get("phases")), tuple(c.get("segments", ("trunk",))),
            tup(c.get("views", ("side",)))))
    cls.contour_checks = contours
    rules = []
    for r in spec.get("rules", []):
        feat = r["feature"]
        if feat == "fn":      # measured by code: feature_fns[rule key]
            feat = need(cls.feature_fns, {k: v.feature for k, v in inline_r.items() if callable(v.feature)},
                        r["key"], "rule feature")
        rules.append(Rule(r["key"], r["label"], feat, R(r["good"]), r["tolerance"], r["max_deduction"],
                          r.get("unit", "°"), r.get("fmt", "{:.0f}"), r.get("good_msg", ""),
                          r.get("low_msg", ""), r.get("high_msg", ""), r.get("advice_low", ""),
                          r.get("advice_high", ""), tup(r.get("variants")), tup(r.get("views"))))
    cls.scoring_rules = rules
    variants = []
    for v in spec.get("variants", []):
        when = None
        if not v.get("default", False):
            when = need(cls.variant_fns, {k: x.when for k, x in inline_v.items() if x.when}, v["key"],
                        "variant")
        variants.append(Variant(v["key"], v["label"], v["label_ja"], when))
    cls.variants = variants
    cls.rep_tags = [RepTag(t["key"], t["label_ja"],
                           need(cls.tag_fns, {k: x.classify for k, x in inline_t.items()}, t["key"], "rep tag"))
                    for t in spec.get("rep_tags", [])]
    g = spec.get("ghost") or {}
    if "root" in g:
        cls.ghost_root = g["root"]
    if "views" in g:
        cls.ghost_views = tuple(g["views"])
    if "both_sides" in g:
        cls.ghost_both_sides = bool(g["both_sides"])
    cls.ghost_keyframes = [(float(p), dict(a)) for p, a in g.get("keyframes", [])]


class BaseExercise:
    # ---- identity ---------------------------------------------------
    key: ClassVar[str] = ""
    name: ClassVar[str] = ""
    name_ja: ClassVar[str] = ""
    body_part: ClassVar[str] = ""
    mode: ClassVar[str] = "rep_based"           # or "isometric"
    camera_angle: ClassVar[tuple] = ("side",)   # recommended views, best first
    description_ja: ClassVar[str] = ""
    # form guide (exercise list / detail sheet): target muscles and how-to text
    primary_muscles: ClassVar[tuple] = ()       # keys of the spec's "muscles" table
    how_to: ClassVar[Optional[dict]] = None     # {"points": [...], "breathing": "...", "ng": [...]}

    # ---- declarations ----------------------------------------------
    variants: ClassVar[list] = []
    rep_tags: ClassVar[list] = []
    tracked_metrics: ClassVar[list] = []
    contour_checks: ClassVar[list] = []
    scoring_rules: ClassVar[list] = []

    # ---- rep segmentation / velocity ------------------------------
    first_phase: ClassVar[str] = "eccentric"    # movement away from start
    min_rom_frac: ClassVar[float] = 0.35
    min_rep_s: ClassVar[float] = 0.7
    min_rom: ClassVar[float] = 0.0              # minimum excursion in signal units (cm / deg)
    velocity_point: ClassVar[str] = "wrist"     # joint name, "mid_<joint>", or method name
    velocity_axis: ClassVar[str] = "vertical"   # "vertical" | "path"
    window_s: ClassVar[float] = 5.0             # isometric scoring window

    # ---- ghost -----------------------------------------------------
    ghost_root: ClassVar[str] = "ankle"
    ghost_keyframes: ClassVar[list] = []        # [(progress, {segment: deg})]
    ghost_views: ClassVar[tuple] = ("side", "oblique")  # views of the 2D-only FK ghost
    ghost_both_sides: ClassVar[bool] = True     # False: asymmetric lifts (split stance) keep one chain

    # ---- measuring functions for spec-driven exercises ---------------
    # When specs/exercises.json has an entry for ``key`` it supplies every
    # declarative value; code only provides the functions, either here by key
    # or inline (the fn of an inline Metric / Rule / Variant with that key).
    metric_fns: ClassVar[dict] = {}             # metric key  -> fn(ctx) -> (T,) array
    feature_fns: ClassVar[dict] = {}            # rule key    -> fn(ctx, rep_or_window) -> float
    variant_fns: ClassVar[dict] = {}            # variant key -> fn(ctx) -> bool
    tag_fns: ClassVar[dict] = {}                # rep-tag key -> fn(ctx, rep) -> str
    excursion_unit: ClassVar[str] = "cm"        # "cm" | "deg" (fallback minimum ROM on mobile)
    # 3D joint angle that witnesses a rep next to the primary excursion:
    # {"joints": [a, b, c], "min_rom": deg, "ready": deg (optional), "sides": "both" (optional)}
    rep_angle: ClassVar[Optional[dict]] = None

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if cls.key:
            spec = specs.exercise(cls.key)
            if spec is not None:
                apply_spec(cls, spec)
            if cls.key in REGISTRY and REGISTRY[cls.key] is not cls:
                raise ValueError(f"duplicate exercise key {cls.key!r}")
            REGISTRY[cls.key] = cls

    # ---- hooks (override as needed) --------------------------------
    def select_side(self, ctx: Context) -> Optional[str]:
        """Return 'left'/'right' to override the auto-selected near side."""
        return None

    def excursion(self, ctx: Context) -> np.ndarray:
        raise NotImplementedError

    def holding(self, ctx: Context) -> np.ndarray:
        raise NotImplementedError

    def rep_angle_series(self, ctx: Context) -> Optional[np.ndarray]:
        """3D joint angle (deg) per frame that must change by ``rep_angle.min_rom``
        within a rep (spec ``rep_angle``), or None when the exercise declares none."""
        ra = self.rep_angle
        if not ra:
            return None
        a, b, c = ra["joints"]
        if ra.get("sides") == "both":
            return 0.5 * (ctx.angle(a, b, c, "left") + ctx.angle(a, b, c, "right"))
        return ctx.angle(a, b, c)

    def detect(self, f) -> float:
        """Plausibility 0..1 for automatic exercise recognition."""
        return 0.0

    def velocity_track(self, ctx: Context) -> np.ndarray:
        vp = self.velocity_point
        if hasattr(self, vp) and callable(getattr(self, vp)):
            return getattr(self, vp)(ctx)
        if ctx.view in ("front", "back") and not vp.startswith("mid_"):
            return ctx.mid(vp)
        return ctx.P(vp)

    def strobe_tracks(self, ctx: Context) -> list:
        """Point tracks drawn as orange strobe trails on the HUD."""
        return [self.velocity_track(ctx)]

    def ghost_angles(self, ctx: Context, t: int, progress: float) -> dict:
        return interp_keyframes(self.ghost_keyframes, progress)

    def ghost_lines(self, ctx: Context, ghost: GhostModel, t: int, progress: float):
        """List of ((x,y),(x,y)) lines for the ghost at frame t (or None)."""
        return self.fk_ghost_lines(ctx, ghost, t, progress)

    def fk_ghost_lines(self, ctx: Context, ghost: GhostModel, t: int, progress: float):
        """The keyframe ghost. With 3D landmarks the sagittal model is projected
        for the current camera yaw (both sides away from the pure side view), so
        it is valid from any direction; in 2D only from ``ghost_views``."""
        if not ghost.has3d and ctx.view not in self.ghost_views:
            return None
        if not self.ghost_keyframes and type(self).ghost_angles is BaseExercise.ghost_angles:
            return None
        ideal = self.ghost_angles(ctx, t, progress)
        if not ideal:
            return None
        return ghost.figure(t, ideal, ghost.both_sides and self.ghost_both_sides)

    def ghost_root_for(self, ctx: Context) -> str:
        return self.ghost_root

    def advice(self, ctx: Context, summary: dict) -> list[str]:
        """Exercise-specific advice lines appended to the report."""
        return []

    # ---- helpers ---------------------------------------------------
    def all_metrics(self, ctx: Context) -> list[Metric]:
        ms = list(self.tracked_metrics) + [c.to_metric() for c in self.contour_checks]
        return [m for m in ms if m.views is None or ctx.view in m.views]

    def metric_views(self) -> dict:
        """metric key -> views it can be measured from (None = any)."""
        out = {m.key: m.views for m in self.tracked_metrics}
        out.update({c.key: c.views for c in self.contour_checks})
        return out

    def rule_views(self, r: Rule) -> Optional[tuple]:
        """Views a rule can be scored from: its own ``views`` narrowed by the
        views of the metric it reads (None = any view)."""
        mv = None
        if isinstance(r.feature, str) and "@" in r.feature:
            mv = self.metric_views().get(r.feature.split("@")[0])
        if r.views is None or mv is None:
            return r.views if mv is None else mv
        return tuple(v for v in r.views if v in mv)

    def rule_measurable(self, r: Rule, view: str) -> bool:
        rv = self.rule_views(r)
        return rv is None or view in rv

    def rules_for(self, ctx: Context, variant_key: str) -> list[Rule]:
        """Rules scored in this clip. A rule that cannot physically be measured
        from the current camera position is left out: not measured, no deduction."""
        return [r for r in self.scoring_rules
                if (r.variants is None or variant_key in r.variants)
                and self.rule_measurable(r, ctx.view)]

    def skipped_for(self, ctx: Context, variant_key: str) -> list[dict]:
        """Items that the recommended camera angle would measure but this view
        cannot (``計測対象外``): [{key, label, kind}] - rules first, then HUD metrics."""
        ref = self.camera_angle[0] if self.camera_angle else "side"
        if ctx.view == ref:
            return []
        out, seen = [], set()
        for r in self.scoring_rules:
            if r.variants is not None and variant_key not in r.variants:
                continue
            if self.rule_measurable(r, ref) and not self.rule_measurable(r, ctx.view) and r.label not in seen:
                seen.add(r.label)
                out.append({"key": r.key, "label": r.label, "kind": "rule"})
        for m in list(self.tracked_metrics) + [c.to_metric() for c in self.contour_checks]:
            if m.views is not None and ref in m.views and ctx.view not in m.views:
                lab = m.label_ja or m.label
                if lab not in seen:
                    seen.add(lab)
                    out.append({"key": m.key, "label": lab, "kind": "metric"})
        return out

    def classify_variant(self, ctx: Context) -> Variant:
        default = None
        for v in self.variants:
            if v.when is None:
                default = default or v
                continue
            try:
                if v.when(ctx):
                    return v
            except Exception:
                continue
        return default or Variant(self.key, self.name, self.name_ja)

    @classmethod
    def info(cls) -> dict:
        return {"key": cls.key, "name": cls.name, "name_ja": cls.name_ja,
                "body_part": cls.body_part, "body_part_ja": BODY_PARTS.get(cls.body_part, ""),
                "mode": cls.mode, "camera_angle": list(cls.camera_angle),
                "camera_ja": "/".join(CAMERA_LABELS.get(c, c) for c in cls.camera_angle),
                "variants": [v.label_ja for v in cls.variants],
                "description": cls.description_ja,
                "first_phase": cls.first_phase,
                "primary_muscles": list(cls.primary_muscles),
                "muscles_ja": [MUSCLES.get(m, m) for m in cls.primary_muscles],
                "how_to": cls.how_to}
