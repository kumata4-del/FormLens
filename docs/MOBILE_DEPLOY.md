# FormLens Mobile を無料で公開してスマホから使う

`mobile/` フォルダは **ビルド不要の静的ファイルだけ** で動く PWA です。
姿勢推定（MediaPipe tasks-vision）も解析エンジンもすべてブラウザ内で動くため、サーバー側の処理はありません。
映像やランドマークが端末の外に送られることもありません。

| 必要なもの | 理由 |
|---|---|
| **HTTPS** | スマホのブラウザは HTTPS でないとカメラ（`getUserMedia`）、Service Worker、Wake Lock を使わせてくれません。Vercel と GitHub Pages は自動で HTTPS になります |
| インターネット接続（初回のみ） | 初回起動時に MediaPipe のランタイム（jsDelivr）とモデル（Lite 約 5.5MB / Full 約 9MB、Google Storage）を取得します。2 回目以降は Service Worker のキャッシュから読み込むので、電波の弱いジムでも動きます |

---

## 方法 A: Vercel（いちばん簡単）

### A-1. GitHub 連携（おすすめ：push するたびに自動更新）

1. このリポジトリを GitHub に push します（private リポジトリでも構いません）。
2. <https://vercel.com> に GitHub アカウントでサインアップします（Hobby プランは無料）。
3. **Add New… → Project** から、このリポジトリを **Import** します。
4. 設定画面で次のように指定します。
   - **Framework Preset**: `Other`
   - **Root Directory**: `mobile` ← 重要
   - **Build Command** / **Output Directory**: 空欄のまま（ビルドは不要です）
5. **Deploy** を押します。1 分ほどで `https://<プロジェクト名>.vercel.app` が発行されます。

`mobile/vercel.json` には次の設定が入っており、Vercel が自動で読み込みます。
- Service Worker を常に最新に保つキャッシュ設定
- カメラ権限ヘッダ

### A-2. CLI で直接デプロイ

```bash
npm i -g vercel
cd mobile
vercel            # 初回はログインとプロジェクト作成の質問に答える（プレビュー URL が出る）
vercel --prod     # 本番 URL に公開
```

---

## 方法 B: GitHub Pages

GitHub Pages はリポジトリのサブパス（`https://<ユーザー名>.github.io/<リポジトリ名>/`）で公開されます。
アプリ内のパスはすべて相対パスなので、そのまま動きます。

> 無料プランの GitHub Pages を使うには **public リポジトリ** が必要です。private のままにしたい場合は Vercel を使ってください。

### B-1. GitHub Actions で `mobile/` だけを公開（おすすめ）

1. リポジトリの **Settings → Pages → Build and deployment → Source** を **GitHub Actions** にします。
2. 次のファイルを `.github/workflows/mobile-pages.yml` として追加し、push します。

```yaml
name: Deploy FormLens Mobile to GitHub Pages
on:
  push:
    branches: [main]
    paths: ["mobile/**"]
  workflow_dispatch:
permissions:
  contents: read
  pages: write
  id-token: write
concurrency:
  group: pages
  cancel-in-progress: true
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/configure-pages@v5
      - uses: actions/upload-pages-artifact@v3
        with:
          path: mobile
      - id: deployment
        uses: actions/deploy-pages@v4
```

3. **Actions** タブでワークフローが緑になれば、`https://<ユーザー名>.github.io/<リポジトリ名>/` で開けます。

### B-2. Actions を使わない方法

**Settings → Pages → Source: Deploy from a branch** では `/`（ルート）か `/docs` しか選べず、`mobile/` を直接は指定できません。
`gh-pages` ブランチに `mobile/` の中身だけを置く方法が手軽です。

```bash
git subtree push --prefix mobile origin gh-pages
```

その後、Source を `gh-pages` ブランチの `/ (root)` に設定します。

---

## スマホでの使い方

1. 発行された **https://〜** の URL をスマホのブラウザで開きます。
   - iPhone: Safari
   - Android: Chrome
2. **ホーム画面に追加** すると、アドレスバーのない全画面アプリとして起動できます。
   - **iPhone / iPad（Safari）**: 共有ボタン → **ホーム画面に追加**
   - **Android（Chrome）**: メニュー（⋮）→ **アプリをインストール**（または「ホーム画面に追加」）
3. 初回だけ **カメラの許可** を求められるので「許可」を選びます。
4. 下部タブの **記録・撮影** で部位と種目を選ぶと、その種目のワークアウト画面（セット表・インターバルタイマー・前回の記録）が開きます。重量と回数は手入力でも記録できます。
5. フォームも記録するときは **AIカメラで撮影開始** を押し、スマホを三脚かベンチに立てて、全身が映る位置（推奨: 真横 2〜3 m）に置きます。
   - 真横に置けない場合は斜めや正面でも構いません。カメラの向きは自動で判定され、その向きから測れない項目（腰の輪郭、バーの前後ズレなど）だけが減点なしで省略されます。このとき画面左上に「正面モード（一部項目省略）」のように小さく表示されます。
6. **カメラを起動 → 開始（赤ボタン）** で解析と録画が始まります。セット後に **停止** を押すと、レップ数（プランク系は保持秒数）・スコア・改善点がセット表に自動で入り、インターバルタイマーが始まって、その場でレポートが開きます。
7. レポート画面の下部には、片手で押せる固定バーがあります。
   - **動画を保存**: iOS は mp4、Android は webm（録画「しない」のときは押せません）
   - **PDF / 印刷**: 共有メニューから PDF に保存。画面はダーク表示ですが、印刷時は白背景に切り替わります
   - **次のセットへ**: レポートを閉じてセット表に戻ります（次のセットの行が選ばれています）
   - **HTML を保存** と **データ (JSON)** はレポートの末尾にあります
   - レップが検出されなかった場合は採点せず、撮影のコツと **再撮影する** ボタンを表示します（セット番号はそのまま）

記録はこの端末のブラウザ内（IndexedDB）にだけ保存されます。機種変更やブラウザのデータ削除に備えて、**設定 → JSON エクスポート** で定期的にバックアップしてください（**JSON インポート** で復元、**CSV 書き出し** で表計算ソフトへ）。
iPhone では、ホーム画面に追加したアプリと Safari とでデータが別々に保存されます。ふだん使う方で記録してください。

> 録画モードを **「元映像」** にすると、HUD を合成していない素の映像が保存されます。帰宅後に PC 版で `formlens analyze <動画>` を実行すれば、Heavy モデルで精密に解析できます。

### 動作確認だけしたいとき

種目を選んで **AIカメラで撮影開始 → デモで試す** を押すか、URL の末尾に `?demo=<種目キー>`（例: `?demo=squat`、`?demo=deadlift`、`?demo=side_plank`）を付けて開きます。全 36 種目のデモがあります。
カメラを使わずに合成ランドマークで HUD・レポート・セット表への自動記録を確認できます。デモのセットは「デモ」と表示され、カレンダーや総負荷量などの統計には含めません（不要なら行のゴミ箱ボタンで削除できます）。

スクワット、デッドリフト、カール、ショルダープレス、腕立て伏せは、`&view=oblique`（斜め 45°）または `&view=front`（正面寄り）を足すと、同じセットを別の位置から撮った場合のデモになります（例: `?demo=squat&view=front`）。
正面では HUD に「正面モード（一部項目省略）」と表示され、ゴーストが正面向きになり、レポートに「計測対象外の項目（減点なし）」が出ることを確認できます。

---

## ローカルで試す（PC）

`localhost` は HTTPS と同じ扱いになるので、PC のブラウザならそのままカメラも使えます。

```bash
cd mobile
python -m http.server 8000
# → http://localhost:8000 を Chrome / Edge で開く
```

同じ Wi-Fi のスマホから `http://<PC の IP>:8000` で開いても、HTTPS ではないのでカメラは使えません。
スマホで試すときは上の Vercel / GitHub Pages を使うか、`npx localtunnel --port 8000` などの HTTPS トンネルを使ってください。

---

## 困ったとき

| 症状 | 対処 |
|---|---|
| カメラが起動しない | HTTPS で開いているか確認してください。iOS は **設定 → Safari → カメラ** が「許可」か確認します。ホーム画面アプリの場合は一度削除して追加し直します |
| 「モデルを読み込めませんでした」 | 初回はネット接続が必要です。社内ネットワークなどで `cdn.jsdelivr.net` / `storage.googleapis.com` がブロックされていないか確認してください |
| 重い・カクつく | 設定で **Lite** モデルを選び、**腰の輪郭解析** をオフにします。古い端末では GPU が使えず CPU 推論になることがあります |
| 更新が反映されない | Service Worker は前回のキャッシュで起動し、裏で更新を取得します。アプリを **2 回開き直す** と最新版になります。大きな変更のときは `mobile/sw.js` の `VERSION` を上げてからデプロイしてください |
| 録画が保存できない | iOS は共有シートの **「ビデオを保存」** を選びます。共有に対応していないブラウザでは自動でダウンロードに切り替わります |
| 画面が暗くなる | 撮影中は Wake Lock でスリープを防いでいます。iOS 16.3 以前や低電力モードでは効かないことがあるので、自動ロックを一時的に「なし」にしてください |
| インターバル終了の音が鳴らない | 画面をロックしたり別のアプリに切り替えたりすると、ブラウザはタイマーの音とバイブを鳴らせません（残り時間は正しく進み、戻ったときに通知します）。休憩中は画面を点けたままにしてください。iPhone はバイブ非対応で、消音スイッチが入っていると音も鳴りません |
| 記録が消えた・引き継ぎたい | 記録は端末のブラウザ内にだけあります。**設定 → JSON エクスポート** のファイルを、新しい端末の **JSON インポート** で読み込んでください。Safari の「履歴とWebサイトデータを消去」やプライベートブラウズでは保存されません |
