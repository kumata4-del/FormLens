# 新しい種目を追加する（1 ファイル追加だけ）

FormLens の種目はすべて **宣言的プラグイン** です。
`formlens/exercises/` に `.py` ファイルを 1 つ置き、`BaseExercise` のサブクラスを書くだけで

- Web UI / CLI の種目リスト（部位別）に自動で表示され
- 自動種目判定の候補に加わり
- レップ分割・HUD（メトリクス・骨格色・ゴースト・ストロボ）・採点・レポートまで

すべてのパイプラインに乗ります。他のファイル（レジストリ、UI、レポート）を編集する必要はありません。

> 仕組み: `BaseExercise.__init_subclass__` がクラス定義時に `REGISTRY[key]` へ登録し、
> `formlens/exercises/__init__.py` が起動時に同パッケージ内の `_` で始まらない全モジュールを
> `pkgutil` で import します。`_common.py` / `_press.py` のような `_` 始まりは共有ヘルパー用です。

## 2 つの書き方

| 書き方 | 向いている場面 | 置き場所 |
|---|---|---|
| **A. 共通仕様 + 計測関数（推奨）** | PC 版とスマホ PWA 版の両方に載せる種目。標準の 36 種目はすべてこの形です | `specs/exercises.json` に宣言、`formlens/exercises/*.py` と `mobile/js/exercises/*.js` に計測関数 |
| **B. Python 1 ファイルにインライン宣言** | PC 版だけで試す・手早く試作する | `formlens/exercises/*.py` だけ |

A では、名前・推奨アングル・メトリクスの良否バンド・採点ルール（しきい値・許容幅・減点・文言）・バリエーション名・ゴーストのキーフレームを
**`specs/exercises.json` に 1 回だけ** 書きます。Python と JS のコードは「どう測るか」の関数だけを持ち、数値や文言は持ちません。
このため、PC 版とスマホ版で判定基準がずれることがありません（`tests/test_specs.py` が三者の一致を検証します）。
手順は本書の末尾「[共通仕様で PC 版とスマホ版の両方に追加する](#共通仕様で-pc-版とスマホ版の両方に追加する)」を参照してください。

以下の「手順」「各宣言の詳細」「テンプレート」は B（インライン宣言）の説明ですが、宣言の意味は A でもまったく同じです
（`Metric(...)` や `Rule(...)` の引数が、そのまま JSON のキーになります）。

---

## 手順

1. **ファイルを作る** — `formlens/exercises/<部位>_<種目>.py`（例: `legs_calf_raise.py`）。
   ファイル名は自由ですが、`_` で始めないこと。
2. **識別情報を宣言** — `key`（一意・英小文字）, `name`（HUD 表示用英語）, `name_ja`,
   `body_part`（`legs` `chest` `back` `shoulders` `arms` `core`）, `mode`（`rep_based` / `isometric`）,
   `camera_angle`（推奨アングル。先頭が最推奨。`side` `front` `back` `oblique`）。
3. **動作信号を 1 つ実装**
   - `rep_based`: `excursion(ctx)` — スタート姿勢で 0、動作で単調に増える 1 次元信号（cm または °）。
     `first_phase = "eccentric"`（離れる動作が下ろし: スクワット等）か `"concentric"`（離れる動作が挙上: カール等）。
   - `isometric`: `holding(ctx)` — 各フレームで姿勢保持中なら `True` の bool 配列。`window_s` 秒ごとに採点。
4. **メトリクスを宣言** — `tracked_metrics = [Metric(...)]`。HUD 左パネルと骨格の色分けに使われ、ルールから参照できます。
   腰の丸まり等シルエット判定は `contour_checks = [ContourCheck(...)]`。
5. **採点ルールを宣言** — `scoring_rules = [Rule(...)]`。100 点からの減点・Good/Lost Points の文言・アドバイス。
6. **（任意）バリエーション / ゴースト / 自動判定** — `variants`, `ghost_keyframes`, `detect(f)`。
7. **確認** — `formlens list` に出ること、合成データか実動画で `formlens analyze video.mp4 -e <key>`。
   テストを追加するなら `tests/test_outputs.py::test_add_exercise_template_from_docs` を参考に。

---

## 各宣言の詳細

### `Metric` — フレームごとのメトリクス

```python
Metric(key, label, fn, unit="°", good=(lo, hi), warn=(lo, hi),
       phases=None, segments=(), fmt="{:.0f}", hud=True, label_ja="", views=None)
```

| 引数 | 意味 |
|---|---|
| `fn(ctx) -> np.ndarray(T)` | 全フレームの値。`ctx` の API は下表 |
| `good` / `warn` | 範囲内=teal、warn 内=amber、外=magenta。`None` で片側オープン |
| `phases` | この局面だけステータス判定（例 `("BTM",)`）。それ以外は色を付けない |
| `segments` | 色付けする骨格セグメント（`shank` `thigh` `trunk` `neck` `upper_arm` `forearm` `foot`） |
| `views` | このカメラ方向でのみ計測できる（例 `("side", "oblique")`）。それ以外の向きでは「計測対象外（減点なし）」になる。下記「カメラの向きと `views`」 |

### `Context` の主な API（`formlens/core/context.py`）

| API | 返り値 |
|---|---|
| `ctx.P("knee")` / `ctx.P("knee", "left")` | (T,2) 画像 px 座標。side 省略で自動選択された手前側。`"midfoot"`, `"mid_hip"`（左右中点）も可 |
| `ctx.angle(a, b, c)` | b を頂点とする関節角（°）。**3D ベクトルの内積** |
| `ctx.incline(a, b)` | a→b の鉛直上向きからの矢状面内の傾き（°、+ = 被験者の向いている方向）。3D |
| `ctx.from_down(a, b)` | a→b の真下からの矢状面内の振れ（°、+ = 前方。上腕の振りなど）。3D |
| `ctx.off_vertical(a, b)` | a→b の鉛直からのずれ（°、0〜90、向き不問。前腕の垂直など）。3D |
| `ctx.elevation(a, b)` | a→b の水平からの仰角（°、+ = b が上。大腿のパラレルなど）。3D |
| `ctx.angle_between(a, b, c, d)` | セグメント a→b と c→d のなす角（°）。3D |
| `ctx.line_dev(a, b, c)` | a–c の直線からの b のずれ（°、+ = 体の前側へ落ちる）。3D |
| `ctx.dist_cm(a, b)` | 2 関節間の距離（cm）。3D |
| `ctx.up_cm(a, b)` | a に対する b の高さ（cm）。画像 y（鉛直はどの向きからも等倍で見える） |
| `ctx.ahead_cm(a, b)` | a に対する b の**前後**ズレ（cm、+ = 前方）。`views: ["side", "oblique"]` を付ける |
| `ctx.lateral_cm(a, b, side_a, side_b)` | a に対する b の**左右**ズレ（cm、+ = 被験者の左）。`views: ["front", "back", "oblique"]` を付ける |
| `ctx.W(name, side)`, `ctx.vec3(a, b, side)` | 生の 3D 座標 (T,3)（m、腰中心。x 右 / y 下 / z 奥）とその差分 |
| `ctx.fwd3`, `ctx.lat3`, `ctx.m_to_cm(m)`, `ctx.has3d` | 被験者の前方軸・左右軸（右→左）、m→cm、3D が使えるか |
| `ctx.cm(px)`, `ctx.dx_cm(a, b)`, `ctx.dy_cm(a, b)` | px→cm、画像上の水平差（+ = 前方）、垂直差（+ = b が上）。点 (T,2) を渡す |
| `ctx.baseline(x)`, `ctx.relative_to_baseline(x)` | スタート姿勢の値、スタート姿勢からの変化 |
| `ctx.series[key]` | 他メトリクスの計算済み系列（ルール用 callable で使用） |
| `ctx.facing`, `ctx.view`, `ctx.yaw_deg`, `ctx.side`, `ctx.fps`, `ctx.T` | 向き(+1=右向き)、カメラ方向（`side` / `oblique` / `front` / `back`）、ヨー角（0 = 真横 … 90 = 正面）、手前側、fps、フレーム数 |

3D と書いた API は `worldLandmarks` から計算し、3D が無いクリップでは自動的に 2D の画像角度にフォールバックします。
体幹・頭部の関節（`ear` `eye` `mouth` `shoulder` `hip`）同士を結ぶセグメントは左右の中点で測り、四肢は `ctx.side`（または渡した `side`）の側で測ります。

### カメラの向きと `views`

角度は 3D で測るので、原則としてどのメトリクスも全方向で有効です。`views` を付けるのは **その向きからは物理的に見えない量** だけです。

| 量 | 測り方 | `views` |
|---|---|---|
| 関節角、セグメントの傾き・仰角、直線性、関節間距離 | `angle` / `incline` / `from_down` / `off_vertical` / `elevation` / `angle_between` / `line_dev` / `dist_cm` | なし（全方向） |
| 上下の移動量・高さの差 | `up_cm`, `dy_cm`, `rise_cm`（画像 y） | なし |
| テンポ（`ecc_time` など） | 組み込み | なし |
| 前後のズレ（バーとミッドフット、肘の前後、膝とつま先） | `ahead_cm`, `bar_ahead_cm`, `elbow_drift_cm` | `["side", "oblique"]` |
| 左右のズレ・スタンス幅・膝の内外・左右の高さの差 | `lateral_cm`、左右それぞれの画像 y | `["front", "back", "oblique"]` |
| 腰部の輪郭（`contour_checks`） | マスク | 側面のみ（既定。広げない） |

- ルールは、読んでいるメトリクス（`"metric@agg"`）の `views` を自動的に引き継ぎます。`"feature": "fn"` のルールで関数が向き限定の量を使う場合は、ルール自身に `views` を付けます。
- 推奨アングル（`camera_angle` の先頭）では測れるのに現在の向きでは測れない項目は、`summary["skipped"]` に入り、HUD とレポートに「計測対象外（減点なし）」として出ます。
- 「コードが 2D だから」という理由で `views` を付けてはいけません。3D の API に置き換えてください。
- `excursion` / `holding` はどの向きでも成り立つ量（上下の移動量か 3D 角度）で書きます。水平の画像オフセットは使いません。

### レップ判定の補助角 `rep_angle`

動的種目は、仕様に 3D 関節角の「証人」を宣言します。

```json
"rep_angle": {"joints": ["hip", "knee", "ankle"], "min_rom": 30, "ready": 155}
```

- `joints`: `ctx.angle(a, b, c)` に渡す 3 関節。`"sides": "both"` で左右の平均。
- `min_rom`: 1 レップ中にこの角度が最低これだけ変化しないとレップと認めません（その関節の正当な最小可動域の 40〜50% 程度）。
- `ready`（任意）: 開始姿勢に戻ったとみなす角度。スマホ版はこの角度に達した時点で即 `REP + 1` を出します。開始姿勢が明確なロックアウト / 伸展・屈曲の種目だけに付けます。

スマホ版はレップを戻りの途中で数え、その時点までのフレームで暫定スコアを出します。レップの終わり（ロックアウト、トップの姿勢）を測るルールは、
暫定の段階ではまだ値が無いので、`rep.provisional` のあいだは `NaN`（未計測・減点なし）を返すように書きます（例: `arms_overhead_extension.js` の `lockoutEnd`）。
確定時に減点が 3 点以上増えたルールは「後から判明した崩れ」（`ev.late`）としてアプリが画面と音声で通知します。

`formlens/exercises/_common.py` に `rise_cm`, `trunk_lean`, `body_line_dev`, `shrug_cm`,
`elbow_drift_cm`, `upper_arm_from_down`, `range_in_rep`, `padded`, `band` などの共通ヘルパーがあります。

### `Rule` — 採点ルール

```python
Rule(key, label, feature, good=(lo, hi), tolerance, max_deduction, unit="°", fmt="{:.0f}",
     good_msg="", low_msg="", high_msg="", advice_low="", advice_high="", variants=None, views=None)
```

- **減点**: 値が `good` 内なら 0。外れると `tolerance` だけ外れた時点で `max_deduction` に達する線形減点。
  各レップ（プランクは各ウィンドウ）は 100 点から合計減点を引いた値。
- **`feature`** は次のいずれか:
  - `"metric@agg"` / `"metric@agg/PHASE"` — メトリクスをレップ内（または局面内）で集約。
    `agg`: `min max mean std range absmax start turn end delta_max delta_min p90`（`pNN`）
    `delta_*` はレップ開始値からの変化。`PHASE`: `ECC BTM CON PEAK HOLD`
  - 組み込み: `ecc_time con_time turn_time rep_time con_v_mean con_v_peak ecc_v_mean ecc_v_peak rom_cm`
  - callable `(ctx, rep) -> float`（`rep.start/turn/end`, `rep.phase_frames("CON")` 等が使えます）
- **文言**: `{value}` `{lo}` `{hi}` `{unit}` が埋め込まれます。`good_msg` → Good Points、
  `low_msg`/`high_msg` → Lost Points（数値根拠付き）、`advice_*` → 次セットへのアドバイス。
- `variants=("strict",)` のように特定バリエーションだけに適用できます。

### `Variant` — バリエーション（エラーではなく名称として表示）

```python
variants = [
    Variant("single_leg", "SINGLE-LEG CALF RAISE", "シングルレッグ", when=lambda ctx: ...),
    Variant("standard", "CALF RAISE", "カーフレイズ"),          # when=None がデフォルト
]
```

上から順に `when(ctx)` を評価し最初に True のものを採用します（`ctx.reps` / `ctx.series` が使えます）。

### ゴースト（理想軌道の白骨格）

`ghost_keyframes = [(progress, {segment: angle})]`。`progress` は 0（スタート）→1（折り返し）。
角度は **鉛直上向きを 0°、被験者の向いている方向を + とした絶対角**で、各セグメントは
足首→膝（shank）、膝→股関節（thigh）、股関節→肩（trunk）、肩→頭（neck）、
肩→肘（upper_arm, 真下 = ±180）、肘→手首（forearm）、足首→つま先（foot, 前方 = 90）。
骨格の長さは被験者自身の実測値（3D の体節長）から取られ、`ghost_root`（足首/股関節/肩/手首）に固定されます。
指定しなかったセグメントは被験者の実際の角度に追従します。

キーフレームは矢状面（真横から見た姿勢）で書きますが、描画時には推定したカメラの向きに合わせて回転投影されます。
真横以外では左右両側と肩・腰の横線も描かれます（左右非対称の種目は仕様の `ghost` に `"both_sides": false`）。
`ghost_lines` を独自に実装する場合は、対応しない向きで `self.fk_ghost_lines(ctx, ghost, t, progress)`（JS: `this.fkGhostLines(...)`）に委ねるか、
`ghost.seg_vec(seg, theta, t, side)` / `ghost.pose(t, ideal, side)` / `ghost.figure(t, ideal)` を使って向きに追従させます。

### 自動判定 `detect(f)`

`f` は `formlens/core/classifier.py` の `Features`（`view`, `trunk_incl`, `knee_min`, `knee_rng`,
`hip_motion`, `ankle_motion`, `elbow_rng`, `wrist_over_head` ... 全種目共通の特徴量）。
`band(x, lo, hi, soft)`（範囲内 1、範囲外はソフトに 0 へ）の積で 0〜1 の尤度を返します。
`0` を返す（未実装）なら自動判定の対象外で、手動選択でのみ使われます。

`detect` は **その種目の推奨アングルの映像** を前提に書きます。3D 座標があるクリップでは、推奨アングル以外（±10° を超えるずれ、斜め、別の向き）から撮られた場合、
3D 骨格をその種目の `camera_angle`（`oblique` 以外の各位置）に置いた仮想カメラへ再投影した特徴量が渡されるので（`classifier.virtual_context`）、撮影位置ごとの分岐は要りません。
動作面を区別したいときは 3D 特徴量 `arm_sagittal_frac`（上腕の動きが前後 = 1 / 左右 = 0）、`shoulder_stack`（両肩が水平 = 0 / 縦に重なる = 1）を
`plane(x, lo, hi)`（3D が無いときは 1 を返す `band`）で使います。

### その他のクラス属性

| 属性 | 既定値 | 意味 |
|---|---|---|
| `first_phase` | `"eccentric"` | `excursion` が増える方向の局面 |
| `min_rom` | `0` | レップと認める最小可動域（`excursion` の単位） |
| `min_rom_frac`, `min_rep_s` | `0.35`, `0.7` | セット内最大 ROM 比の下限、最短レップ時間 |
| `velocity_point`, `velocity_axis` | `"wrist"`, `"vertical"` | 速度を測る点（関節名 / `mid_<joint>` / メソッド名）、`"path"` で軌跡速度 |
| `window_s` | `5.0` | isometric の採点ウィンドウ秒 |
| `rep_tags` | `[]` | レップごとの分類（例: スクワットの深さ）`RepTag(key, label_ja, classify)` |
| `order` | — | 同一部位内の並び順 |

フック（必要なときだけオーバーライド）: `select_side`, `velocity_track`, `strobe_tracks`,
`ghost_angles`, `ghost_lines`, `ghost_root_for`, `advice(ctx, summary)`。

---

## テンプレート（カーフレイズ）

以下をそのまま `formlens/exercises/legs_calf_raise.py` として保存すると動作します
（このコードブロックはテスト `test_add_exercise_template_from_docs` で実際に実行・検証されています）。

```python
# formlens/exercises/legs_calf_raise.py
"""Standing calf raise (side view) - template for new exercises."""
from __future__ import annotations

import numpy as np

from formlens.exercises._common import band, padded, rise_cm, trunk_lean
from formlens.exercises.base import BaseExercise, Metric, Rule, Variant


def heel_rise(ctx):
    """Heel height above the start posture (cm)."""
    return rise_cm(ctx, "heel")


def top_rise(ctx, rep):
    """Highest heel position around the rep (includes the top pause)."""
    return padded(ctx, "heel_rise", rep, 0.2, np.max)


class CalfRaise(BaseExercise):
    # ---- identity -----------------------------------------------------
    key = "calf_raise"
    name = "CALF RAISE"
    name_ja = "カーフレイズ"
    body_part = "legs"
    order = 9
    mode = "rep_based"
    camera_angle = ("side",)
    description_ja = "踵の挙上高・トップでの静止・膝の伸展維持・上体の安定を評価"

    # ---- segmentation / velocity -------------------------------------
    first_phase = "concentric"      # moving away from the start = lifting the heels
    min_rom = 2.0                   # cm of heel rise to count as a rep
    velocity_point = "heel"

    variants = [Variant("standard", "CALF RAISE", "スタンディング カーフレイズ")]

    # ---- per-frame metrics (HUD left panel + skeleton colours) -------
    tracked_metrics = [
        Metric("heel_rise", "HEEL", heel_rise, unit="cm", good=(4, None), warn=(2.5, None),
               phases=("PEAK",), segments=("foot", "shank"), fmt="{:.1f}", label_ja="踵の高さ"),
        Metric("knee", "KNEE", lambda c: c.angle("hip", "knee", "ankle"),
               good=(165, None), warn=(155, None), segments=("thigh", "shank"), label_ja="膝角度"),
        Metric("torso", "TORSO", trunk_lean, good=(-8, 8), warn=(-15, 15),
               segments=("trunk",), fmt="{:+.0f}", label_ja="上体の傾き"),
    ]

    # ---- scoring (100-point deductions) ------------------------------
    scoring_rules = [
        Rule("height", "踵の挙上高", top_rise, (4.0, None), 2.5, 25, "cm", "{:.1f}",
             good_msg="踵を十分な高さまで挙上（{value}cm）",
             low_msg="踵の挙上が浅い（{value}cm）",
             advice_low="母趾球で床を押し、踵をできるだけ高く上げ切りましょう。"),
        Rule("pause", "トップでの静止", "turn_time", (0.6, None), 0.4, 15, "s", "{:.1f}",
             good_msg="トップで {value}s 静止できています",
             low_msg="トップでの静止が短い（{value}s）",
             advice_low="トップで 1 秒止めて下腿三頭筋を収縮させましょう。"),
        Rule("knee", "膝の伸展維持", "knee@min", (160, None), 15, 15,
             good_msg="膝を伸ばしたまま実施",
             low_msg="膝が {value}° まで曲がっています（反動）",
             advice_low="膝の曲げ伸ばしで反動を使わず、足首だけを動かしましょう。"),
        Rule("sway", "上体の安定", "torso@range", (None, 8), 8, 10, "°",
             good_msg="上体を安定させたまま動作",
             high_msg="上体が {value}° 前後に揺れています",
             advice_high="壁や手すりに軽く手を添えてバランスを取りましょう。"),
        Rule("ecc", "下ろしのテンポ", "ecc_time", (0.8, None), 0.5, 10, "s", "{:.1f}",
             good_msg="下ろしを {value}s かけて制御",
             low_msg="下ろしが速すぎます（{value}s）",
             advice_low="踵は 2 秒かけてゆっくり下ろしましょう。"),
    ]

    # ---- ideal ghost: straight body; the ghost rises with the heel ----
    ghost_root = "ankle"
    ghost_keyframes = [
        (0.0, {"shank": 0, "thigh": 0, "trunk": 0, "neck": 5}),
        (1.0, {"shank": 0, "thigh": 0, "trunk": 0, "neck": 5}),
    ]

    # ---- the one required signal --------------------------------------
    def excursion(self, ctx):
        return heel_rise(ctx)

    # ---- optional: automatic recognition -----------------------------
    def detect(self, f):
        # upright, straight knees, the whole body moves a little vertically,
        # arms hang still
        return (band(f.trunk_incl, None, 15, 10) * band(f.knee_min, 160, None, 10)
                * band(f.hip_motion, 0.02, 0.12, 0.02) * band(f.elbow_rng, None, 20, 15))
```

### 合成データでの動作確認（任意）

```python
import numpy as np
from formlens import synthetic
from formlens.analysis import analyze_sequence
from formlens.pipeline import run

pose = dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=180, forearm=180)
sc = synthetic.Scenario("calf_raise", pose_a=pose, pose_b=pose, root="toe", anchor=(0.45, 0.92),
                        size=(480, 760), px_per_cm=2.6, reps=4, away_s=0.8, back_s=1.4,
                        concentric_first=True)

def lift(n, p, H, facing):          # toes stay on the floor, the body rises 6 cm
    for k in n:
        if k != "toe":
            n[k] = n[k] - np.array([0, 6 * 2.6 * p])
sc.post = lift
seq, render = synthetic.generate(sc)
run(seq=seq, frames=lambda: (render(i) for i in range(seq.T)),
    out_dir="calf_demo", exercise="calf_raise", height_cm=175)
```

---

## 共通仕様で PC 版とスマホ版の両方に追加する

標準種目と同じ「A. 共通仕様 + 計測関数」の形です。手本は **ハンマーカール** の 4 ファイルです。

| 役割 | ファイル |
|---|---|
| 宣言（しきい値・文言・ゴースト） | `specs/exercises.json` の `"hammer_curl"` |
| Python の計測関数 | `formlens/exercises/arms_hammer_curl.py` |
| JS の計測関数 | `mobile/js/exercises/arms_hammer_curl.js` |
| 合成シナリオとテスト期待値 | `formlens/scenarios/arms.py` |

### 1. `specs/exercises.json` に宣言を書く

`exercises` の下に種目キーで 1 エントリ追加します。キーはインライン宣言の引数名と同じです。

- 識別: `name`, `name_ja`, `body_part`, `order`, `mode`, `camera_angle`, `description_ja`
- 種目ガイド（一覧と詳細シートに表示。必須）:
  - `primary_muscles`: 主働筋のキーを 1〜3 個（先頭が最も主要）。キーは同じファイルの先頭にある `muscles`（キー → 日本語名）から選び、無ければそこに足します
  - `how_to`: `{"points": [フォームのポイント 3 つ], "breathing": "呼吸", "ng": [NG例 3 つ]}`
- 動作: `first_phase`, `min_rom`（`excursion` の単位で）, `excursion_unit`（`cm` / `deg`）, `velocity_point`, `velocity_axis`。アイソメトリックは `window_s`
- `variants`: `{key, label, label_ja}` の配列。既定の 1 つに `"default": true`
- `rep_angle`: レップ判定の補助角（上記「レップ判定の補助角 `rep_angle`」）
- `metrics`: `{key, label, label_ja, unit, good, warn, phases, segments, fmt, hud, views}`。範囲は `[下限, 上限]`、開いた側は `null`
- `contour_checks`: 腰部輪郭（マスク）チェック（側面のみ）
- `rules`: `{key, label, feature, good, tolerance, max_deduction, unit, fmt, good_msg, low_msg, high_msg, advice_low, advice_high, variants, views}`
  - `feature` は `"メトリクスkey@集約[/局面]"`、組み込み特徴量（`ecc_time` など）、またはコードで測る場合は `"fn"`
- `ghost`: `{root, keyframes: [[進行度, {体節: 角度}], ...], both_sides}`

書いたら次を実行します。仕様を検証し、スマホ版が読み込む `mobile/js/exercises/specs.generated.js` を再生成します。

```bash
python tools/sync_specs.py
```

### 2. Python の計測関数を書く

```python
# formlens/exercises/legs_calf_raise.py
from .base import BaseExercise

class CalfRaise(BaseExercise):
    key = "calf_raise"                       # 仕様のキーと同じ。名前・しきい値・文言は書かない
    metric_fns = {"heel_rise": lambda c: ...}        # メトリクス key -> fn(ctx) -> (T,) 配列
    feature_fns = {"pause": lambda c, rep: ...}      # feature が "fn" のルール key -> fn(ctx, rep) -> float
    variant_fns = {"single": lambda c: ...}          # 既定以外のバリエーション key -> fn(ctx) -> bool

    def excursion(self, ctx): ...            # isometric なら holding(ctx)
    def detect(self, f): ...                 # 自動判定（任意）
```

仕様にあるメトリクス・`"fn"` ルール・バリエーションに対応する関数が無いと、import 時にエラーになります。

### 3. JS の計測関数を書く

```js
// mobile/js/exercises/legs_calf_raise.js
import { defineExercise } from "./base.js";

export default defineExercise({
  key: "calf_raise",
  metricFns: { heel_rise: (c) => ... },          // 現在フレーム c.t の値を返す
  featureFns: { pause: (ctx, rep) => ... },
  variantFns: { single: (ctx) => ... },
  excursion(c) { ... },
});
```

そのうえで `mobile/js/exercises/index.js` に `import "./legs_calf_raise.js";` を 1 行足します（ブラウザはフォルダを列挙できないため）。

Python 版との違いは、**メトリクス関数がフレーム単位** になる点だけです。
- 関数は `fn(c)` の形で、`c.t` が現在フレームです。`c.angle(...)`、`c.cm(...)`、`c.P(name, side)` は「今のフレームの値」を返します。
- 3D の API は同じ名前の camelCase です（`c.angle`, `c.incline`, `c.fromDown`, `c.offVertical`, `c.elevation`, `c.angleBetween`, `c.lineDev`, `c.distCm`, `c.upCm`, `c.aheadCm`, `c.lateralCm`、生の `c.W` / `c.vec3` / `c.fwd3` / `c.lat3` / `c.mToCm`、フレーム単位のガード `c.ok3d()`）。両エンジンで同じ式にします。
- 配列全体を扱う処理は次のヘルパで書き換えます。
  - `np.median(...)` → `c.clipMedian(key, v)`
  - ベースライン比 → `c.relativeToBaseline(key, v)`
  - 平滑化 → `c.ema(key, v, 秒)`
- 採点（`rules`）は、レップ確定後に記録済みの履歴へ適用されます。

### 4. 合成シナリオを足してテストする

`formlens/scenarios/<部位>.py` の `register(S)` に `Scenario` を追加し、`expect` に期待値を書きます。

```python
S["calf_raise"] = Scenario("calf_raise", ..., fault=my_fault,
                           expect=dict(variant="standard", faults={"rom": [4, 5]}))
```

- シナリオのキーが種目キーと同じものが、その種目の代表シナリオです（デモにも使われます）。
- バリエーション用の追加シナリオは `Scenario("calf_raise_single", exercise="calf_raise", ...)` のように書きます。
- `expect` の `faults` は「このルールがこのレップで減点される（クリーンなレップでは減点されない）」という宣言です。
- 合成の被験者は 3D の体なので、任意の向きから撮れます（`synthetic.make(key, yaw=45)`）。横から描いた図形で関節が矢状面から外れる場合（肘が開く、膝が外を向く）や、
  正面から描いた図形で前後に出る場合（前傾した体幹、前に伸ばした腕）は、`Scenario(out_of_plane=lambda progress, pose, H: {"elbow": 0.05, ...})`（身長比）で宣言します。

```bash
pytest tests/test_specs.py tests/test_exercises.py tests/test_mobile_parity.py tests/test_views.py tests/test_mobile_views.py -k calf_raise
python tools/yaw_audit.py calf_raise --yaws 45,80     # 向きごとのレップ数・スコア・省略項目を並べて表示
```

- `test_specs.py`: 仕様・Python・JS の宣言が一致し、両エンジンに計測コードがあること
- `test_exercises.py`: レップ分割、バリエーション、注入したフォーム崩れの検出、自動判定
- `test_mobile_parity.py`: 同じランドマーク列を JS のライブ経路に流し、Python と同じ結果になること
- `test_views.py` / `test_mobile_views.py`: 同じセットを斜め（45°）・正面寄り（80°）から撮っても、レップ数・バリエーション・減点が保たれ、測れない項目だけが減点なしで省略されること

JS 側のデバッグには、次の 2 コマンドが便利です。

```bash
python tests/mobile_export.py calf_raise stream.json --masks   # 合成ランドマーク列 + Python の結果（--yaw 45、--no-world も可）
node mobile/tests/run_stream.mjs stream.json                   # 同じ列を JS で解析して並べて表示
```

---

## チェックリスト

- [ ] `key` が他種目と重複していない（重複すると import 時に `ValueError`）
- [ ] `excursion` はスタート姿勢で ≈0、動作で増加する（符号が逆だとレップが検出されない）
- [ ] ルールの `"metric@agg"` の `metric` は `tracked_metrics` / `contour_checks` の `key`
- [ ] `good_msg` / `low_msg` / `high_msg` と `advice_*` を日本語で書いた
- [ ] 角度は 3D の API（`ctx.angle` など）で測っている。画像座標の `arctan2` や x オフセットを角度代わりに使っていない
- [ ] その向きから物理的に測れない量（前後ズレ、左右差）にだけ `views` を付けた。測れない向きでは自動的に「計測対象外（減点なし）」になる
- [ ] 動的種目なら `rep_angle` を宣言した
- [ ] `pytest` が通る
- [ ] （共通仕様で追加した場合）`python tools/sync_specs.py` を実行した
- [ ] （共通仕様で追加した場合）`mobile/js/exercises/` に JS 版を追加し、`index.js` に import を足した
- [ ] （共通仕様で追加した場合）合成シナリオと `expect` を追加し、`test_specs` / `test_exercises` / `test_mobile_parity` / `test_views` / `test_mobile_views` が通る
- [ ] （共通仕様で追加した場合）`primary_muscles` と `how_to` を書いた。解剖フォームガイドの画像も作るなら `scripts/generate_anatomy_nb3.py` の `POSES` に器具・開始姿勢・ボトム / 最大収縮姿勢・カメラの向きを 1 行足し（`mode: "isometric"` の保持種目は動きが無いので開始姿勢を `None` にして保持姿勢の 1 枚だけ。`muscles` にキーを足したときは `MUSCLE_EN` にも）、`python scripts/generate_anatomy_nb3.py --write-prompts` と `--only <key>` を実行する（画像が無くてもピクトグラムで表示されます）
- [ ] （共通仕様で追加した場合）`python tools/make_mobile_demos.py <key>` でスマホ版のデモデータ `mobile/demo/<key>.json` を生成した（`test_mobile_demos` が全種目ぶんの存在と再生を検証）
