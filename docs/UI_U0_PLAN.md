# moum player UI 作業 U0 報告（差分・実装方針・player.db 設計）

状態: **承認待ち**（U0。コードの変更はしていない）。基準は `mock\Moum deck UI mockups\design_handoff_moum_player\`（以下「モック」「モック README」）。
凡例: 【確認】=コード・画面で確認 / 【推測】=判断 / 【未確認】=実機・実データが必要

---

## 0. U0 でやったこと

| 項目 | 結果 |
|---|---|
| 読んだもの | 依頼文、`docs/P0_PROPOSAL.md`、`README.md`、モック README、モック HTML 2 本（テンプレートとロジック）、`src/moum_player/` 全体、`tests/`（conftest / synth / test_ui / test_perf_20k）、参考に deck の `library/sources.py`（`_norm`）・`library/artwork.py`・`ui/artwork_cache.py`（読み取りのみ） |
| モックの撮影 | **撮れた（166 枚）**。ただしモックの `support.js` は React と Babel を unpkg から読むため、外部アクセスなしでは動かない。代わりに、テンプレート（`{{ }}` / `sc-if` / `sc-for`）を直接描く小さな代替ランタイム（`dcmini.js`、スクラッチ領域）を書き、モックのロジック（`class Component`）はそのまま動かして、ヘッドレス Chrome で撮った。フォントは Google Fonts の代わりにリポジトリ同梱の Inter Tight を使用。ネットワークは `--host-resolver-rules` で遮断。**ホバー・押下の見た目は撮っていない**（`style-hover` は CSS として再現したが、ホバー状態での撮影はしていない） |
| 現状の撮影 | **撮れた（52 枚）**。offscreen、`MOUM_PLAYER_APP_DATA_DIR` / `MOUM_DECK_APP_DATA_DIR` はスクラッチ領域内の一時フォルダ（終了時に削除）、DB は `tests/synth.py` の合成 DB、出力は NullOutput。実データには触れていない |
| 既存テスト | `pytest` **139 passed**（依頼文の「121 件」より増えている。現行リポジトリの実数） |
| git | `docs/screenshots/` と本書が未追跡で増えただけ。コミットはしていない |

### スクリーンショットの保存先

- `docs/screenshots/mock/`（モック）
  - `ui_{light|dark}_{en|ja}_state-{normal|empty|noDb|locked|unplayable}.png`
  - `ui_{theme}_{lang}_` + `albums-grid` `albums-list` `artists` `playlists` `album-detail` `album-detail-menu` `playlist-songs` `source-filter` `artist-filter` `search-hit` `search-noresults` `columns-popover` `context-menu` `queue-hidden` `queue-empty` `edit-track` `edit-album` `export-setup` `export-running` `export-done` `mini` `zoom80` `zoom125` `menubar-{File|Edit|View|Controls|Help}` `settings-{general|library|deck|playback|export|keys|about}`
  - `splash_{light|dark}_{12|55|100}.png`（進捗 12% / 55% / 100%）
- `docs/screenshots/current/`（現状 P1）
  - `cur_{light|dark}_{en|ja}_` + `songs` `songs-playing` `albums` `artists` `playlists` `queue` `search-noresults` `state-{noDb|empty|locked|unplayable}`
  - `*_x1.5.png`: `QT_SCALE_FACTOR=1.5` での参考（light / en のみ。実機の 150% DPI の代わりにはならない）

撮影スクリプト（リポジトリには入れていない）:
`C:\Users\marim\AppData\Local\Temp\claude\f--02-claude-moum-player\036068d6-9b3e-46fe-8c81-5674210038fd\scratchpad\mock\shoot_mock.py`（＋同フォルダの `dcmini.js`）、
`C:\Users\marim\AppData\Local\Temp\claude\f--02-claude-moum-player\036068d6-9b3e-46fe-8c81-5674210038fd\scratchpad\current\shoot_current.py`。
U1 以降の比較撮影にも使うので、`tools/` に入れるかは決めてください（§9 D17）。

### 撮影で分かったこと

- **offscreen では Windows のシステムフォントが見えず、日本語が豆腐になる**【確認】。`QFontDatabase.addApplicationFont("C:/Windows/Fonts/YuGothM.ttc")` 等で明示登録すると出る。U1 以降の撮影・テストのフィクスチャで同じ登録をする（アプリ本体の通常起動では問題ない）。
- モック自体の不具合が 2 つ見つかった（§6 の M1・M2）。

---

## 1. モックと現状の差分一覧

現状（P1）は「標準 QMainWindow ＋ QSS」で、モックとは**構成から違う**。ほぼ全部品の作り直しになる。

### 1.1 全体・ウィンドウ

| 部品 | モック | 現状 | 差 |
|---|---|---|---|
| ウィンドウ枠 | 枠なし、角丸 20、影、自前のメニューバー（高 32）に最小化 / 最大化 / 閉じる（40×28、閉じるのホバー --warn） | OS 標準の枠＋ QMenuBar | 作り直し（§2.1） |
| 配置 | padding 16 / gap 16。左サイドバー 232、中央一覧、右キュー 320、下に再生バー（高 104） | 上に検索行、左ナビ 170（QListWidget）、中央スタック、下に再生バー、最下段にステータスバー | 作り直し |
| 既定サイズ | 1440×900 | 1180×720、最小 900×560 | 最小サイズ要決定（D14） |
| 配色 | README のトークン（ライト / ダーク） | ライトは面・文字が一致、**アクセントが違う**（#0f8f7e → 正 #0b7f78）。**ダークは大半が違う**（ground #171410 → #161514、paper #2d2823 → #1b1a18、well #12100e → #3b3733 など）。accInk / accSoft / warn / locked が無い | トークンを README 値に置き換え |
| フォント | Inter Tight 400–800、2 段見出し、小ラベル 11px/700/0.06em 大文字、tabular-nums | Inter Tight 同梱済み、13px/500 基本。2 段見出し・小ラベル・tabular-nums なし | 追加 |
| スクロールバー | 幅 6、つまみ --groove 角丸 3、矢印なし | 幅 10、角丸 5 | QSS 調整 |
| ステータスバー | なし（エラーはトースト、状態はピル・バナー） | あり（読み込み件数・エラー文） | 廃止し、トースト／バナー／ピルへ |
| 表示サイズ 80–125% | メニューバー右上「− % +」、View メニュー、Ctrl + − 0 | なし | 新規（§2.9） |

### 1.2 メニューバー

| | モック | 現状 |
|---|---|---|
| メニュー | File / Edit / View / Controls / Help（13px/600、高 28、ホバー --raised。開いた状態で隣にホバーで切替、外側クリック / Esc で閉じる） | File / Playback / View（Language サブメニュー） |
| 項目 | 左 18px に ✓、右にショートカット 11px、区切り 1px --raised、角丸 14 のポップアップ、影 | QMenu 標準（角なし枠線） |
| File | Add folder… / Import from moum deck… / Export library… / Export again to MOUM_USB / Show in folder / Settings… / Exit | Reload library (Ctrl R) / Choose library file... / Quit (Ctrl Q) |
| Edit | Edit properties… / Find / Select all / Copy / Remove from library | なし |
| View | Songs–Playlists (Ctrl 1–4) / Show queue (Ctrl Q) / Dark mode (Ctrl D) / Zoom / Mini player | Find (Ctrl F) / Toggle dark mode (Ctrl T) / Language |
| Controls | Play/Pause / Next / Previous / Shuffle (Ctrl S) / Repeat off·all·one / Volume up·down | Playback: Play/Pause (Space) / Next / Previous |
| Help | Keyboard shortcuts (F1) / Third-party notices / About | なし |
| 右側 | 表示サイズピル、「moum player」、ミニプレイヤー切替、ウィンドウ操作 3 つ | なし |

ショートカットの衝突: 現状 **Ctrl Q = 終了**、モックは **Ctrl Q = キュー表示切替**。現状 Ctrl T = ダーク切替、モックは Ctrl D。現状の Ctrl R（再読み込み）・Choose library file はモックのメニューに無い（設定の moum deck › Locate… / Refresh now に相当）。→ D8。

### 1.3 サイドバー

| | モック | 現状 |
|---|---|---|
| 形 | --tile、角丸 24、幅 232 | QListWidget、幅 170、角丸 10 |
| ロゴ | 30px ティール丸＋2 段 20px「moum / player」 | なし |
| LIBRARY | Songs / Albums / Artists / Playlists＋件数右寄せ。選択 = --paper＋700 | Songs / Albums / Artists / Playlists / **Queue**（件数なし、選択 = アクセント塗り） |
| PLAYLISTS · FROM DECK | deck のプレイリスト名＋件数（クリックで曲一覧） | なし（Playlists ビューの左表で選ぶ） |
| SOURCES | Bandcamp / Beatport / iTunes Store / CD / Other＋件数（クリックで絞り込み） | なし（player.db が必要） |
| DB ピル | 最下部、7px ドット＋11px/700「deck DB · connected / not found / locked」、説明はツールチップ | なし（バナー文のみ） |

### 1.4 一覧エリア

| 部品 | モック | 現状 |
|---|---|---|
| ヘッダー行 | （アルバム詳細時 ‹ 戻る 40px 丸）→ 2 段見出し 30px「Songs / 48 songs · 4 h」→ アーティストフィルタチップ（--accSoft、×）→ 検索欄（ピル、高 40、最大 340、フォーカスで 2px --acc 枠、空なら「Ctrl F」バッジ、入力ありなら ×）→ Songs 系は「Columns」、グリッド系は Grid / List セグメント | 検索欄（全幅、角丸 8）＋並べ替えコンボ＋A-Z / Z-A ボタン。見出しなし |
| 検索対象 | 曲名・アーティスト・アルバム・**キー** | 曲名・アーティスト・アルバム（キーは対象外）。`library/cache.py` の `hay` にキーを足す |
| バナー | noDb / locked 時、--tile、ドット＋14px 文＋ボタン（Locate… / Retry） | QLabel のバナー（ボタンなし）。表示条件は近い |
| 曲一覧の列 | `# / TITLE / ARTIST / ALBUM / TIME / BPM / KEY / SOURCE`（Album・BPM・Key・Source は Columns で切替、Source 既定オフ）。見出し 11px/700 大文字、クリックでソート、↑↓ | `# / Title / Artist / Album / Time / Year / BPM / Added`。**Key なし、Year・Added あり**。並べ替えはコンボと見出しの両方 → D7 |
| 行 | 高 40、角丸 12、14px/500、ジャケット 28px 角丸 7、選択 = --raised＋2px --acc 内枠、再生中 = --accSoft＋タイトル --acc/700＋番号の代わりにイコライザ（3 本） | 高 28、角なし、ジャケットなし、再生中は文字色のみアクセント、選択は --raised |
| # 列 | Songs ビューは**一覧の通し番号**、アルバム詳細はトラック番号 | タグのトラック番号（プレイリストのみ通し番号） |
| BPM / Key 表示 | noDb・未解析は「—」（--soft） | BPM は空欄。Key なし |
| 再生不可の曲 | （トーストで告知） | 文字色 --soft＋ツールチップ |
| 操作 | シングルクリック選択、ダブルクリック再生、右クリックでコンテキストメニュー | 同じ（複数選択可） |
| グリッド（Albums / Artists / Playlists） | `auto-fill minmax(168px, 1fr)`、gap 22/18。アルバム角丸 18、アーティストは円形・中央寄せ、ホバー 4px --acc リング。List モード（44px サムネ＋名前＋メタ＋合計時間） | **表（QTableView）＋右に曲一覧の 2 ペイン**。ジャケットなし |
| アルバム詳細 | グリッドのアルバムをクリックで開く。ジャケット 232（角丸 20、影）、キッカー「ALBUM · BANDCAMP · FLAC」、2 段 48px、メタ、Play / Shuffle / … ボタン、下に曲一覧（Album 列なし、トラック番号順固定） | なし（2 ペインの右表が近い役） |
| 空・0 件 | No music yet（Add folder… / Import from moum deck）、No results「“query”」（Clear search） | 空の表＋バナー文 |

### 1.5 キュー

| | モック | 現状 |
|---|---|---|
| 置き場所 | 右側の常設パネル（幅 320、--tile）。Ctrl Q で開閉 | 左ナビの「Queue」ビュー（QListWidget のテキスト行） |
| 中身 | 2 段 22px「Up next / 5 songs · 21:40」＋Clear → Now playing カード（--accSoft）→ 行（ドラッグハンドル / 36px アート / タイトル＋アーティスト · 時間 / × 削除） | 「> 曲名 - アーティスト」の文字列 |
| 操作 | **ドラッグで並べ替え**、ダブルクリックで再生、× で削除、空のときは説明文 | ダブルクリックで再生のみ |
| 意味 | 「Up next」= **明示的に足した曲だけ**（再生終了で queue 先頭 → なければ一覧の次）【確認: モックのロジック `next()`】 | エンジンのキュー = **再生を始めた一覧全体**（`set_queue(全曲, start)`） | → D4 |

### 1.6 再生バー

| | モック | 現状 |
|---|---|---|
| 形 | 高 104、--tile、grid `340px | 1fr | 340px` | 1 行の横並び、角丸 10 |
| 左 | アート 68px 角丸 14＋2 段 18px（曲名 / アーティスト）＋メタ 12px（アルバム · BPM · Key） | 曲名＋「アーティスト - アルバム」 |
| 中 | Shuffle 38 / Prev 42 / Play 54（--acc）/ Next 42 / Repeat 38（オン = --acc＋下ドット、one は「1」）。下にシーク（溝 5px、塗り --ink、つまみ 13px＋3px --tile の縁、左右に経過 / −残り） | 同じ並びだが、ボタンは --raised の角四角、オン = アクセント塗り。シークは横に並ぶ（塗りはアクセント） |
| 右 | 音量アイコン＋スライダー 96 / 歯車（設定）/ 出力デバイスピル / ミニプレイヤー / キュー切替（オン = ink 塗り） | 音量＋スライダー＋**出力デバイスのコンボボックス** |
| 何も再生していない | 「Nothing playing」、グレーのアート | 「Nothing is playing」 |

### 1.7 コンテキストメニュー・ダイアログ・その他

| 部品 | モック | 現状 |
|---|---|---|
| 曲のコンテキストメニュー | 幅 210、Play (Enter) / Play next / Add to queue / Go to album / Go to artist / Edit properties… (Ctrl I) / Show in folder | Play / Play next / Add to queue（QMenu 標準） |
| アルバムの「…」メニュー | Play / Play next / Add to queue / Edit album info… / Change artwork… / Show in folder | なし |
| Columns ポップオーバー | Album / BPM / Key / Source のチェック | なし |
| プロパティ編集（曲・アルバム） | 幅 640、角丸 28、背景暗転。88px アート＋2 段 26px、フィールド 2 列、Source チップ 5 つ、FILE / BPM · KEY（deck 値、編集不可）、Also write tags to file、Cancel / Save、注記 | なし（player.db から新規） |
| 設定 | 1040×720、左ナビ 7 節、行 = ラベル＋説明＋コントロール（セグメント・トグル・ボタン・チップ・スライダー） | なし（言語・テーマはメニュー、デバイスはコンボ） |
| Export library | 設定・実行中・完了の 3 画面（今回は殻） | なし |
| エラートースト | 画面下中央、--ink のピル、--warn ドット＋文＋How to install / Skip | ステータスバーの文 |
| ミニプレイヤー | 幅 440、角丸 20、ピン（最前面）、⤢ 戻る、×。112px ジャケット＋2 段＋シーク＋操作＋音量 64 | なし |
| スプラッシュ | 560×340、76px ロゴ丸＋2 段 52px、進捗 5px、ステップ名＋%、deck DB 状態、版番号 | なし |
| アイコン | 簡易 SVG（線幅 2.2–2.4、角丸線端） | QPainter で描く仮アイコン（塗りの図形） |
| 日本語 | 説明文のみ。検索欄のプレースホルダ、バナー、トースト、注記、設定の説明、**設定の見出し 2 行目**（例「キーボード」） | 説明文のみ（`i18n.is_descriptive`）。見出しの扱いが違う → D9 |
| キーボード | Space / ← → 5 秒シーク / ↑ ↓ 選択 / Enter / Ctrl F（Esc でクリア）/ Ctrl I / Ctrl E / Ctrl , / Ctrl M / Ctrl 1–4 / Ctrl Q / Ctrl D / Ctrl + − 0。テキスト入力中は Space・矢印を奪わない | Space（QAction のショートカットなので**検索欄に入力中も Space を奪う恐れ**【未確認】）/ Ctrl ← → / Ctrl F / Ctrl R / Ctrl Q / Ctrl T |

---

## 2. Qt での実装方針

### 2.1 ウィンドウ枠: フレームレス＋自前メニューバー か、標準枠か

モックはタイトルバーが無く、メニューバーの右端にウィンドウ操作ボタンがある。Qt では 3 通り考えられる。

| | A. 標準枠 | B. 「枠を残したフレームレス」（推奨） | C. 完全フレームレス（透過＋自前の影） |
|---|---|---|---|
| 作り | OS のタイトルバー＋その下にモックのメニューバー | Win32 の枠スタイル（WS_THICKFRAME / WS_CAPTION）は**残したまま**、`nativeEvent` で `WM_NCCALCSIZE` を処理して非クライアント領域を消し、`WM_NCHITTEST` で「端 = リサイズ」「メニューバーの空き = HTCAPTION」「最大化ボタン = HTMAXBUTTON」を返す。`DwmExtendFrameIntoClientArea` で OS の影を付ける | `FramelessWindowHint` ＋ `WA_TranslucentBackground`、角丸 20 と影を自分で描く。移動・リサイズは `startSystemMove()` / `startSystemResize()` |
| モックとの一致 | 低（OS のタイトルバーが 1 本増える。Win10 はタイトルバーの色をテーマに合わせられない。角は Win10 四角 / Win11 8px） | 高（タイトルバーなし、メニューバー＝ドラッグ領域）。角丸は **Win11 で OS の 8px**、Win10 は四角【確認: Win11 の DWMWA_WINDOW_CORNER_PREFERENCE は丸め量を選べない】 | 最も高い（角丸 20、モックどおりの影） |
| スナップ（Win+矢印、端へドラッグ） | ○ | ○（HTCAPTION なので OS が処理） | △ `startSystemMove` 経由のドラッグで効く【未確認】。Win+矢印は効くが、最大化時に影の余白分ずれる |
| Win11 スナップレイアウト（最大化ボタンのホバー） | ○ | ○（HTMAXBUTTON を返せば出る）【未確認: 実機】 | × |
| リサイズ | ○ | ○（OS の境界判定） | ○（自前で境界判定） |
| 影 | ○（OS） | ○（OS） | 自前で描く（ウィンドウを影の分だけ大きくする。最大化時に余白を消す処理が要る） |
| 高 DPI / モニタ間移動 | ○ | ○（`WM_DPICHANGED` は Qt が処理）。ただし非クライアント計算を DPI ごとに正しく行う必要あり【未確認: 125%↔150% のモニタ間移動】 | △ 透過ウィンドウはモニタ間移動で再描画のちらつき・影のぼけが出やすい |
| 描画性能 | ○ | ○ | × 透過（レイヤード）ウィンドウは 1440×900 全面の合成になり、一覧のスクロールが重くなりやすい【推測】 |
| 実装量 | 小 | 中（`platform/win_frame.py` に ctypes で 200〜300 行。OS 依存は `platform/` の方針どおり） | 中〜大 |
| Windows 以外 | 同じ | 標準枠（A）に自動で落とす | 動くが同じ問題 |

**推奨: B**。メインウィンドウは B（角丸は OS 任せ。Win11 は 8px、Win10 は四角）、**ミニプレイヤーとスプラッシュは C**（小さく固定サイズでリサイズ不要なので、透過の弱点が出ない。角丸 20 / 24 と影をモックどおり描ける）。
さらに設定に「Use system title bar」（隠し or General の末尾）を置き、B で問題が出た環境では A に切り替えられるようにする案も付けられる。→ D1・D2

補足: 既製品（Python の「PySide6-Frameless-Window」等）を使う手もあるが、ライセンス・保守状況が【未確認】で、必要なのは上記の小さな処理だけなので自作を推奨。

### 2.2 角丸と影（ウィンドウ内）

- タイル（サイドバー 24、一覧パネル 24、キュー、再生バー）: QSS の `border-radius` ＋ `background` で足りる（子ウィジェットではない面の描画）。一覧の中身（QListView のビューポート）は角からはみ出ないよう、パネル側で内側 padding を取る。
- 影: `QGraphicsDropShadowEffect` は対象ウィジェットを毎回オフスクリーンに描くので、**大きい面・スクロールする面には使わない**。使うのはアルバム詳細のジャケット（232px）程度。ダイアログ・メニュー・トーストの影は、ぼかした影を一度だけ QPixmap に描いてキャッシュし、9 分割で貼る（`ShadowFrame` 部品）。
- ポップアップ（メニューバーのメニュー、コンテキストメニュー、Columns、アルバムの「…」）: `QMenu` を継承し、`FramelessWindowHint | NoDropShadowWindowHint` ＋ `WA_TranslucentBackground` で角丸 14 と自前の影を描く。QMenu を使うのはキーボード操作（矢印・Enter・Esc・ニーモニック）とアクセシビリティを捨てないため。項目の描画（左 18px の ✓、右のショートカット 11px、区切り 1px --raised）は `QProxyStyle` かサブクラスの `paintEvent` で行う。
- メニューバー: QMenuBar ではなく自前の横並びボタン（「開いた状態で隣にホバーすると切替」は自前で実装。Alt / F10 でのキーボード操作も実装する）。

### 2.3 2 段見出し

`TwoLineHeading` 部品（QWidget の `paintEvent` で描く）。QLabel は line-height を指定できないため。
- 同サイズ・800、1 行目 --ink / 2 行目 --soft、行送り = px × 1.02〜1.05、`QFont.setLetterSpacing(AbsoluteSpacing, px × −0.025)`。
- はみ出しは `QFontMetrics.elidedText` で省略記号。`sizeHint` は 2 行分。アクセシブル名は「1 行目, 2 行目」。
- 用途: ビュー見出し 30、アルバム詳細 48、ロゴ 20、キュー 22、ダイアログ 26、設定 22 / 30、ミニプレイヤー 18、スプラッシュ 52。

### 2.4 曲一覧（2 万曲）

**QListView（1 列）＋行全体を描くデリゲート＋自前の列見出し**を推奨（QTableView ではなく）。

- 理由: モックの行は「角丸 12 の背景、2px の内枠、行全体のホバー」で、セル単位に描く QTableView だと角丸の背景が列ごとに切れる。1 列の QListView なら 1 行 = 1 回の描画で、列の位置はデリゲートが共通の「列レイアウト」（`36 | 2.2fr | 1.4fr | 1.4fr | 52 | 48 | 40 | 96`、gap 14 を幅から計算）で決める。見出しも同じ列レイアウトを使う自前ウィジェット（クリックでソート、↑↓）。
- 性能: `setUniformItemSizes(True)`（全行同じ高さ → 2 万行でもレイアウト計算なし）、モデルは `Track` を参照するだけ（今と同じ遅延読み）。再生中の印の更新は**変わった 2 行だけ** `dataChanged`（現状は全範囲を通知している）。イコライザのアニメーションは再生中の行の矩形だけ再描画。ジャケット 28px は表示中の行だけ要求（§2.6）。
- 列の表示切替（Columns）は列レイアウトを変えて `viewport().update()` するだけ。
- 計測: `tests/test_perf_20k.py` は維持し、UI 側の計測を足す（2 万曲のモデル設定、`scrollTo` を 50 回 ＋ 毎回 `viewport().repaint()` の時間、ビュー切替、検索入力→表示の時間。offscreen で数値を出し、緩い上限で判定）。
- 選択: モックは単一選択。現状は複数選択可。→ D16

### 2.5 グリッド（アルバム / アーティスト / プレイリスト）

- `QListView`（`IconMode`、`setMovement(Static)`、`setResizeMode(Adjust)`、`setUniformItemSizes(True)`、`setLayoutMode(Batched)`）＋デリゲート。
- `minmax(168px, 1fr)` は `resizeEvent` で列数 n = ⌊(幅＋gap)/(168＋gap)⌋、セル幅 =（幅 − gap×(n−1)）/ n を計算して `setGridSize` する。
- デリゲート: ジャケット（アルバム角丸 18、アーティスト円形・中央寄せ、プレイリスト角丸）、名前 15/700、メタ 13 --mute、ホバー 4px --acc リング（`State_MouseOver`）。
- List モード: 同じモデルを `ListMode` で、44px サムネ＋名前＋メタ＋合計時間。
- 2 万曲のライブラリでアルバムは数千件程度を想定。表示中のセルだけジャケットを読む。
- アルバム詳細はグリッドのページの上に積む別ページ（`QStackedWidget`）。上部（ジャケット 232＋見出し＋ボタン）は固定、下の曲一覧（§2.4 と同じ部品、Album 列なし・トラック番号順固定）がスクロール。→ 全体を 1 枚でスクロールさせるかは D18

### 2.6 ジャケットの非同期読み込みとキャッシュ

deck の `ui/artwork_cache.py` と `library/artwork.py` と同じ設計を移植する（同じ作者・GPL なので流用可）。
- 取得順: ① player.db の差し替え画像 → ② ファイル埋め込み（mutagen: ID3 APIC / MP4 covr / FLAC pictures、表紙優先）→ ③ 同じフォルダの `cover.jpg` / `folder.jpg` / `front.jpg` 等 → ④ 仮アート（README の 8 色から曲名ハッシュで 1 色＋アルバム名のイニシャル）。
- スレッド: `ThreadPoolExecutor(2)` でデコード・縮小（QImage はスレッド外で作ってよい。QPixmap 化は GUI スレッド）。完了は Signal で GUI へ、表示中の行・セルだけ再描画。
- キャッシュ: メモリは 256px の QImage を LRU（600 枚程度）、角丸・円に切り抜いた QPixmap を（サイズ, 形, devicePixelRatio）ごとに LRU。ディスクは `<MOUM_PLAYER_APP_DATA_DIR>/artwork_cache/<hash>.jpg`（パス＋mtime＋サイズのハッシュ、カバーなしは `.none`）。
- アルバム単位: アルバムのジャケット = 差し替えがあればそれ、なければ最初の曲のもの。
- 起動時に全件は読まない。スプラッシュの「Loading artwork」は最初の画面に出る分（数十件）だけ待つ（上限時間付き）。
- 依存追加: **mutagen**（GPL-2.0+。P0 の D3 で GPL 採用済み）を `requirements.txt` に足し、`THIRD_PARTY_NOTICE.md` に書く（U1）。

### 2.7 キューのドラッグ並べ替え

- `QListView`（`InternalMove`）＋キュー用モデル。`moveRows` でエンジンに移動を伝える。
- **エンジンに移動の API が無い**【確認: `PlayQueue` は append / play_next / remove / jump のみ】。最小限の追加が必要:
  - `PlayQueue.move(from_pos, to_pos)`（再生順の位置で動かす。シャッフル中は `_order` 上で動かす）
  - `PlayerEngine.move_in_queue(...)`（ロックを取り、次曲の先読みが変わるなら `_drop_next()`）
  - 「Up next」の表示用に、現在位置より後の再生順を返す読み取り口（`upcoming()` 等）
  既存の振る舞いは変えず、追加のみ。テストを足す。→ 報告の対象（依頼文 §5）。
- 表示の意味（明示キューか、再生中の一覧の残り全部か）は D4。

### 2.8 ダイアログ・トースト・バナー

- **プロパティ編集・設定・Export はウィンドウ内のオーバーレイ**として作る（推奨）。中央ウィジェットの上に全面の半透明幕（rgba(20,19,18,0.38)）を置き、その上に角丸 28 のパネル。トップレベルの別ウィンドウにしないので、角丸・影が透過なしで描け、モックと同じ見た目になる。
  - モーダルの扱い: 幕が下の入力を止め、Tab をパネル内で循環、Esc / Done / 背景クリックで閉じる（Export の実行中は除く）。開いたら最初の入力へフォーカス、閉じたら元の場所へ戻す。アクセシビリティ上は `QAccessible::Dialog` 相当の名前を付ける。
  - 代案はトップレベル QDialog（OS の枠なし＋透過）。モニタ外に出せる利点はあるが、見た目の再現と高 DPI での安定性で劣る。→ D3
- トースト: 同じオーバーレイ層に、画面下中央の --ink のピル（--warn ドット＋文＋ボタン）。1 件ずつ、再生不可は「Skip」が押されるか次の曲に移るまで、それ以外は 6〜8 秒で消える。スクリーンリーダー向けに `QAccessible` の通知を出す【未確認: PySide6 での announcement API の可否】。
- バナー（noDb / locked）: 一覧の上に差し込む普通のウィジェット（--tile、ドット＋文＋Locate… / Retry）。

### 2.9 表示サイズ 80–125%（OS の DPI と掛け合わせ）

- **OS の DPI は Qt6 の高 DPI 対応にそのまま任せる**（論理ピクセル × devicePixelRatio。125% / 150% も `PassThrough` 丸めで正しく出る）。
- **表示サイズはアプリ内で掛ける**: すべての寸法・フォントを `px(n) = round(n × zoom)` で決める中央の `metrics` を作り、QSS（色と寸法）を zoom ごとに生成し直す。描画部品（デリゲート・見出し・スライダー等）は `zoom` を読み、変更通知で `updateGeometry()` / `doItemsLayout()` する。結果として実寸 = 設計 px × zoom × OS の倍率。
- **ウィンドウの大きさは変えない**（中身だけ拡縮）。最小サイズは zoom に応じて計算し直す。
- `QT_SCALE_FACTOR` は使わない（起動時にしか変えられず、ウィンドウの大きさも変わるため）。
- アイコンは SVG を `QSvgRenderer` で（サイズ × dpr）に描いてキャッシュ（ぼけ防止）。
- ミニプレイヤーにも同じ zoom を適用。設定 `display_scale`（80 / 90 / 100 / 110 / 125）として保存。

### 2.10 ミニプレイヤー

- 別のトップレベルウィンドウ（方式 C: 枠なし透過、角丸 20、影は自前、幅 440）。ドラッグで移動（`startSystemMove`）、位置は設定に保存（画面外なら戻す）。
- 切替（Ctrl M、再生バー、メニューバー右上、View › Mini player）でメインを隠してミニを出す。⤢ で戻る、× は「メインに戻る」か「終了」か → D15 と合わせて決める。
- ピン（最前面）: Windows では `SetWindowPos(HWND_TOPMOST)` を `platform/` に置いて切り替える（`setWindowFlag(WindowStaysOnTopHint)` は再表示が伴いちらつくため）。他 OS はフラグ方式。
- タスクバーには出す（隠れても戻せるように）。
- メインと同じエンジン・状態を共有（ウィジェットを 2 組持つだけ）。

### 2.11 スプラッシュ（起動処理と連動）

- 方式 C の 560×340 ウィンドウを `QApplication` 生成直後・メインより先に出し、実際の処理の完了ごとに進める。重い処理（deck DB の読み取り）は作業スレッドで行い、スプラッシュは動かし続ける。
  1. Opening library … settings.json と player.db を開く（マイグレーション含む）
  2. Reading moum deck database … `read_library()`（DB 状態ドットもここで確定）
  3. Checking N files … **何をするか要決定**（D11）。推奨: 曲の上書き値の適用とキャッシュ構築（`LibraryCache.load`）をこの段に当て、ファイルの存在確認は起動後に裏で少しずつ行う（2 万件の stat を起動で待たない）
  4. Loading artwork … 最初の画面に出るジャケットだけ（上限 1 秒程度）
  5. Ready → メインを出してスプラッシュを閉じる
- 進捗 % は段ごとの重みで計算。設定「Show splash screen」がオフなら出さない。版番号は `moum_player.__version__`。

### 2.12 テーマ切替の全反映

- `theme` に README のトークン（accInk / accSoft / warn / locked を追加）を持ち、変更時に ① アプリ全体の QSS を作り直し ② `ThemeBus.changed` シグナルで、描画部品・アイコン（色ごとにキャッシュ）・デリゲートを更新 ③ ミニプレイヤー・スプラッシュ・オーバーレイにも同じ通知。
- テストで「テーマ切替後、全ウィジェットの描画に古い色が残らない」ことを、代表画面のピクセル比較（offscreen の grab）で確認する。

### 2.13 i18n（説明文のみ翻訳）

- 現行の `tr()` / `is_descriptive()` / `retranslate` の仕組みを続ける。ボタン・メニュー・列名・見出しは英語。
- モックの日本語訳（TX と設定の `L(en, ja)`）を `i18n_ja.py` に取り込む。
- 食い違い: モックは**設定の見出しの 2 行目**を訳している（「Language, look and startup → 言語・表示・起動」「Keyboard → キーボード」）。現行の規則では短い語（Keyboard）は訳されない。→ D9
- 言語切替は即時反映（設定・メニュー・ツールチップ・トースト・バナーを再翻訳）。

### 2.14 キーボード

- アプリ全体のショートカットは `QShortcut`（`WindowShortcut`）で持ち、**テキスト入力にフォーカスがあるときは Space・矢印・Enter を奪わない**（イベントフィルタで判定）。Ctrl 系は入力中でも有効。
- ← → は 5 秒シーク、↑ ↓ は一覧の選択、Enter は再生、Esc は「メニュー → オーバーレイ → 検索のクリア」の順で閉じる。
- フォーカス順（Tab）: メニューバー → サイドバー → 検索 → 一覧 → キュー → 再生バー。フォーカス枠は 2px --acc。

---

## 3. モジュール構成案

```
src/moum_player/
  platform/
    win_frame.py       # 枠を残したフレームレス（WM_NCCALCSIZE / NCHITTEST / DWM の影）、最前面切替   [新規・OS 依存]
  library/
    player_db.py       # player.db（開く・マイグレーション・読み書き）                                 [新規]
    overrides.py       # deck の値 + player の上書き → 表示用の値（正規化パスで突き合わせ）              [新規]
    artwork.py         # mutagen でのジャケット取り出し、フォルダ画像                                    [新規・deck から移植]
    tag_writer.py      # 「Also write tags to file」時だけ mutagen で書く（AIFF は ID3 チャンク）        [新規]
    models.py / cache.py   # Track に album_artist・source・path_key 等を追加、検索にキーを追加          [変更]
    deck_reader.py     # 変更しない
  audio/               # PlayQueue.move / engine.move_in_queue / upcoming の追加のみ（§2.7）
  ui/
    app.py             # 起動の流れ（スプラッシュ → メイン）、main.py から呼ぶ
    state.py           # 画面の状態（view / filter / q / sort / cols / gridMode / queueOpen / zoom）とシグナル
    tokens.py          # 色トークン（ライト / ダーク）、寸法、radius、影
    metrics.py         # 表示サイズ（zoom）と px()、変更通知
    style.py           # QSS の生成（tokens × metrics）
    icons.py           # SVG アイコン（色・サイズ・dpr ごとにキャッシュ）
    artwork_cache.py   # 非同期読み込み・LRU・ディスクキャッシュ・角丸 pixmap
    i18n.py / i18n_ja.py
    shell/
      main_window.py   # 枠・全体配置・オーバーレイ層・ショートカット
      menubar.py       # 自前メニューバー＋ウィンドウ操作＋表示サイズピル
      sidebar.py
      transport.py     # 再生バー
      queue_panel.py
    library/
      page.py          # ヘッダー行（2 段見出し・チップ・検索・Columns / Grid-List）＋ページ切替
      song_list.py     # モデル・デリゲート・列レイアウト・列見出し
      grid.py          # グリッド / List モード
      album_detail.py
      empty.py         # No music yet / No results
    widgets/
      heading.py  buttons.py（IconButton / PillButton / Segmented / Toggle / Chip / Checkbox）
      slider.py（シーク・音量）  search_box.py  popup_menu.py  overlay.py（幕・パネル基底）
      toast.py  banner.py  db_pill.py  shadow.py
    dialogs/
      edit_properties.py  settings.py  export.py（殻）
    mini_player.py
    splash.py
```

- 今の `ui/main_window.py` `models.py` `widgets.py` `theme.py` は U1〜U2 で上記に置き換える（テストは新構成に合わせて書き直し、件数は減らさない）。
- `settings.py` に足すキー: `display_scale`、`columns`、`grid_mode`、`queue_open`、`mini`（位置・ピン）、`show_splash`、`gapless`、`close_action`、`window_geometry` 等。既存キーはそのまま読む。

---

## 4. player.db の設計案

### 4.1 方針

- 場所 `<MOUM_PLAYER_APP_DATA_DIR>/player.db`。`journal_mode=WAL`、`synchronous=NORMAL`、`foreign_keys=ON`、`busy_timeout=2000`。
- 曲のキー = `os.path.normcase(os.path.normpath(abs_path))`（deck の `sources._norm` と同じ）。deck の `tracks.id` は保存しない。
- **表示 = player の上書き値（NULL でない列）> deck の値**。BPM / Key は持たない（deck の値を編集不可で表示）。
- 書き込みは GUI スレッドの 1 接続で、保存操作ごとに 1 トランザクション（件数が少ないので十分）。
- マイグレーション: `PRAGMA user_version`。
  - 0 → 最新まで順に適用（各段は 1 トランザクション）。
  - **ファイルの版がアプリより新しい**: 読み取り専用（`query_only`）で開き、書き込む操作は無効化してトーストで知らせる（deck の `newer_schema` の弱点を踏まない）。未知の列・表は無視する。
  - 壊れている: `player.db.broken-<日時>` に改名して新規作成し、トーストで知らせる【推測: 推奨案。D13 で確認】。
- deck の DB にもファイルにも、既定では書かない。「Also write tags to file」がオンのときだけ `tag_writer` がファイルに書く（書く前に確認の注意書き。テストは一時フォルダのコピーのみ）。

### 4.2 テーブル定義案（version 1）

```sql
PRAGMA user_version = 1;

CREATE TABLE meta (
    key   TEXT PRIMARY KEY,          -- 'created_by', 'last_written_by'（アプリ版）など
    value TEXT
);

CREATE TABLE tracks (
    path_key      TEXT PRIMARY KEY,  -- normcase(normpath(絶対パス))
    path          TEXT NOT NULL,     -- 最後に見た元の綴り（Show in folder・タグ書き込み用）
    source        TEXT CHECK (source IN ('bandcamp','beatport','itunes','cd','other')),  -- NULL = 未設定
    -- タグの上書き。NULL = 上書きなし（deck の値を出す）、'' = 空にする上書き
    title         TEXT,
    artist        TEXT,
    album_artist  TEXT,
    album         TEXT,
    genre         TEXT,
    track_no      INTEGER,
    year          INTEGER,
    artwork_id    INTEGER REFERENCES artwork(id) ON DELETE SET NULL,
    removed       INTEGER NOT NULL DEFAULT 0,  -- Remove from library（一覧から隠す。ファイル・deck は触らない）
    updated_at    TEXT NOT NULL
);
CREATE INDEX idx_tracks_source ON tracks(source) WHERE source IS NOT NULL;

CREATE TABLE artwork (               -- 差し替えジャケット。画像は DB の外に置く
    id          INTEGER PRIMARY KEY,
    sha256      TEXT UNIQUE NOT NULL,
    file        TEXT NOT NULL,       -- '<app data>/artwork/<sha256>.jpg' の相対名
    width       INTEGER, height INTEGER,
    created_at  TEXT NOT NULL
);

CREATE TABLE play_state (            -- 再生位置・統計（曲ごと）
    path_key        TEXT PRIMARY KEY,
    resume_pos      REAL,            -- 長い曲の途中再開用（使う条件は U3 で決める）
    play_count      INTEGER NOT NULL DEFAULT 0,
    last_played_at  TEXT
);

CREATE TABLE session (               -- Resume where I left off: 前回のキュー・曲・位置
    key   TEXT PRIMARY KEY,          -- 'queue'（path_key の JSON 配列）, 'current', 'position', 'shuffle_order' ...
    value TEXT
);
```

- **アルバム単位の編集**: アルバムの「Edit album info…」の保存は、その時点の収録曲**全部の `tracks` 行に**同じ上書き値（album / album_artist / year / genre / source）を 1 トランザクションで書く。アルバムに「キー」を持たせない（名前を変えるとキーが変わり、deck 側の変化にも弱いため）。差し替えジャケットも各曲の `artwork_id` に同じ id を入れる。
  欠点: 後から deck に同じアルバムの曲が増えても、その曲には上書きが付かない。→ D6
- **アルバムの束ね方**: 表示用の値（上書き適用後）の（album_artist または artist, album）で束ねる【推測。現行 `cache.albums()` の規則を確認のうえ合わせる】。
- **Album artist**: deck の DB に列が無い【確認: deck の tracks に album_artist 列なし】。既定は artist を出し、上書きがあればそれ。ファイルのタグから読むかは D6。
- **件数（SOURCES の数字）**: 起動時に `tracks` を全件読んで（数万行でも数十 ms）メモリで集計。
- **再読み込み**: deck の DB が更新されたら deck 側だけ読み直し、player の上書きは手元の辞書から当て直す。

### 4.3 テスト（U2）

- 新規作成・再オープンで値が残る、WAL になっている、`user_version` 0→1、新しすぎる版は書き込まない・落ちない、壊れたファイルの退避。
- 上書きの優先順、空文字の上書き、アルバム一括、Remove の非表示と復元。
- deck の DB のハッシュが変わらない、曲ファイルのハッシュが変わらない（「Also write tags to file」オフ時）。オン時は一時フォルダのコピーにだけ書かれる。

---

## 5. 依頼文とモックの範囲の整理（殻・無効にするもの）

| 画面 | 今回の扱い（依頼文 §3） |
|---|---|
| Export library（設定・実行中・完了） | 画面の殻。**Export は無効＋「Coming soon」**。File › Export again… も無効 |
| Crossfade / Volume levelling / Exclusive mode / Watch folders / Open at sign-in / Close to tray / Check for updates / Add folder / Import from moum deck / Rescan / File types / ffmpeg Install… | 画面は作り、無効表示＋ツールチップで理由 |
| Gapless / Output device / Language / Theme / Display size / Show splash / Resume / deck の Locate…・Refresh now / Show BPM and key / Show deck playlists | 動かす（Gapless のオフはエンジンに口が無ければ無効表示【未確認】） |

---

## 6. 「要確認」と食い違い

### 6.1 モック README の「要確認」

- **プロパティの保存仕様**: 既定は player 側のみ、チェック時のみファイルのタグも書く、deck には書かない、Esc でキャンセル。→ 依頼文 §4 で方針は決まっている。残る確認は D12（書き込み前の確認の出し方、複数ファイル・アルバム時の扱い、失敗時）。

### 6.2 モック自体の不具合・あいまいな点

- **M1 アルバム詳細の列ずれ**【確認: 撮影 `ui_*_album-detail.png`】: 見出しからは Album 列を外すが、行は `cols.album` で Album 列を出すため、行の列が 1 つずれる（Key が # 列に重なる）。実装では行からも Album 列を外す。
- **M2 アルバム詳細の並び表示**: 「トラック番号順固定」なのに見出しに「ARTIST ↑」が出る。実装では矢印を出さない。
- **M3 empty 状態でもキューに 5 曲・「Up next 5 songs」が出る**。実装では空。PLAYLISTS / SOURCES の見出しだけが残る点は、見出しごと隠すか残すか（推奨: 残して件数 0 は出さない）。
- **M4 noDb / locked の一覧**: モックは deck の DB が無くても曲一覧が出ている（player 独自のライブラリがある前提）。今の player のライブラリ = deck の DB なので、**起動時に deck の DB が無い / ロック中だと一覧は空**になる（実行中のロックは前回の一覧を保持済み）。→ D5
- **M5 「Checking 2,418 files」**: player は今フォルダを走査しない。→ D11
- **M6 Close button の既定「Keep playing in tray」**: トレイは P2。今回の既定は Quit にすべき。→ D15
- **M7 「Up next」の意味**（§1.5）。→ D4
- **M8 # 列**: Songs ビューは通し番号、アルバム詳細はトラック番号（現状と違う。モックに合わせる）。
- **M9 アルバム詳細のキッカー「ALBUM · BANDCAMP · FLAC」**: 曲ごとに購入元・形式が違うアルバムの表記が未定義。推奨: 混在なら「MIXED」、未設定なら省く。
- **M10 Edit properties（Ctrl I）は単一の曲**: 複数選択時の扱いが未定義。→ D16
- **M11 Remove from library**: 確認・取り消し・戻し方が未定義。→ D13
- **M12 ショートカット**: 現状と衝突（Ctrl Q / Ctrl T / Ctrl R）。モックでは Ctrl S = Shuffle（保存ではない）、Ctrl ← → = 次・前、← → = 5 秒シーク。→ D8
- **M13 日本語の見出し 2 行目**。→ D9
- **M14 最小ウィンドウサイズ・狭いときの振る舞い**が未定義（232＋320＋一覧＋余白で 100% 時に約 1,140px 必要）。→ D14
- **M15 出力デバイスピル**: 押したときの一覧の見た目が未定義。推奨: ポップアップメニュー（§2.2 の部品）でデバイス一覧、現在に ✓。
- **M16 版番号・件数・パス**は仮。版は `__version__`、件数・パスは実データ。

### 6.3 依頼文・現行実装との食い違い

- 依頼文の既存テスト件数 121 → 現在 **139**。
- エンジンにキュー移動の口が無い（§2.7）。最小限の追加が要る。
- 検索がキーを対象にしていない（`library/cache.py` を変更。deck_reader は変えない）。
- `deck_reader` は `has_artwork` を読まない。ジャケットはファイルから直接読むので、deck_reader の変更は不要。
- 現行のダーク配色・アクセントは README と違う（README を正とする）。

---

## 7. U1〜U3 の進め方と見積もり

見積もりは「私（Claude）の作業量」の目安。日数は 1 日 = 集中した作業の 1 区切り程度。実機確認（実マウス・高 DPI 実機・実音声）は含まない。

| 段階 | 内容 | 主な作業 | 目安 |
|---|---|---|---|
| U1 | 全体レイアウト・一覧・グリッド・アルバム詳細・ジャケット・表示サイズ | tokens / metrics / style / icons、枠（platform/win_frame）、メニューバー（見た目と開閉）、サイドバー、再生バー、ヘッダー行、曲一覧（モデル・デリゲート・列見出し）、グリッド / List、アルバム詳細、artwork_cache＋mutagen、表示サイズ、UI 性能計測テスト、比較撮影 | 4〜6 日 |
| U2 | 検索・キュー・コンテキストメニュー・プロパティ編集・player.db・状態・キーボード | player_db＋overrides＋テスト、Sources の表示と絞り込み、検索（キー含む）・フィルタチップ、キューパネル＋ドラッグ（エンジンの口追加＋テスト）、ポップアップメニュー各種、オーバーレイ基盤、プロパティ編集（曲・アルバム・タグ書き込み）、バナー・トースト・empty / noDb / locked / unplayable、ショートカット一式 | 4〜6 日 |
| U3 | 設定・Export の殻・ミニプレイヤー・スプラッシュ・細部・アクセシビリティ | 設定 7 節（即時適用・自動保存）、Export 3 画面の殻、ミニプレイヤー（ピン・位置）、スプラッシュ（起動処理と連動）、ホバー・押下・無効状態、フォーカス表示、アクセシブル名、高 DPI の確認（QT_SCALE_FACTOR での代替確認＋実機は未確認として報告）、全画面の 4 通り撮影と比較 | 4〜5 日 |

進め方:
1. 各段階の最初に「骨組み → 撮影 → モックと並べて差を潰す」を繰り返す。撮影は U0 の 2 本のスクリプトを使い、同じ状態名でモックと現状を並べる（例 `docs/screenshots/u1/…` と `docs/screenshots/mock/…`）。
2. 新しい部品ごとに pytest-qt（offscreen）のテストを足す。既存テストは新構成に合わせて移し、件数を減らさない。
3. エンジン・deck_reader の変更は「追加のみ」に限り、段階の報告で理由を書く。
4. 各段階の終わりに、撮影の保存先、動作確認の方法、テスト結果（件数・失敗の原文）、未確認の点を報告する。

---

## 8. リスク

- 枠の方式 B は Windows の非クライアント処理を自前で持つため、Windows のバージョン差（Win10 / Win11）、モニタ間の DPI 変更、最大化時の余白で不具合が出やすい【未確認: 実機】。A への切替手段を残すことで逃げ道を作る。
- オーバーレイ式のダイアログは、スクリーンリーダーにとって「ダイアログ」として認識されにくい【未確認】。名前とフォーカス管理で補う。
- 2 万曲＋ジャケットの初回読み込みは HDD だと遅い。表示中だけ・ディスクキャッシュで逃げるが、初回の体感は【未確認: 実データ】。
- mutagen のタグ書き込みは実ファイルを変える。既定オフ・確認・テストは一時コピーのみ、を守る。

---

## 9. 決めてほしいこと（推奨付き）

| # | 決めること | 推奨 |
|---|---|---|
| D1 | ウィンドウ枠: A 標準枠 / **B 枠を残したフレームレス** / C 完全フレームレス | **B**（メイン）。ミニプレイヤーとスプラッシュは C。設定に「Use system title bar」を置いて A に戻せるようにする |
| D2 | メインウィンドウの角丸 20 | OS 任せ（Win11 8px、Win10 四角）で可とする。どうしても 20 が要るなら C（性能・スナップを犠牲） |
| D3 | プロパティ編集・設定・Export の出し方 | ウィンドウ内オーバーレイ（モックどおり）。別ウィンドウにはしない |
| D4 | 「Up next」の意味: (a) 再生中の一覧の残り全部（今のエンジンのまま。件数が数千になりうる）/ (b) モックどおり明示的に足した曲だけ（再生終了で Up next 先頭 → なければ一覧の次） | **(b)**。エンジンは今のまま 1 本のキューで持ち、UI 側で「一覧の文脈」と「Up next」を分けて表示・操作する（エンジンへの追加は §2.7 の口のみ）。シャッフル時の Up next の見せ方も (b) に従う |
| D5 | 起動時に deck の DB が無い / ロック中のとき | U2 では空一覧＋バナー（Locate… / Retry）。前回のスナップショットを player.db に持って出すのは、player 独自のフォルダ走査（P2）と一緒に検討 |
| D6 | アルバム単位の編集の保存方法と Album artist の既定 | 収録曲全部に曲単位の上書きを書く（アルバムのキーは持たない）。Album artist の既定は artist（ファイルのタグは読まない。読むなら起動が重くなる） |
| D7 | 現状の Year・Added 列と並べ替えコンボ | モックどおり列は `# / Title / Artist / Album / Time / BPM / Key / Source` にし、Year・Added 列とコンボは廃止（並べ替えは見出しクリック）。Added 順が欲しければ Columns に追加を検討 |
| D8 | ショートカット | モックに合わせる（Ctrl Q = キュー、Ctrl D = ダーク、終了は Alt F4。Ctrl R は Refresh として残す） |
| D9 | 日本語: 設定の見出し 2 行目（「言語・表示・起動」「キーボード」等） | モックどおり訳す（見出しの補足文は説明文扱い）。1 行目・ボタン・メニュー・列名は英語のまま |
| D10 | アイコン | モックの SVG パスをそのまま使う（デザインの一部なので新たな第三者ライセンスなし）。足りない分は同じ線幅で自作 |
| D11 | スプラッシュの「Checking N files」 | 段の名前は残し、中身は「上書き値の適用とキャッシュ構築」に充てる。ファイルの存在確認は起動後に裏で行う |
| D12 | 「Also write tags to file」 | 保存時に確認（対象ファイル数・形式・取り消せない旨）を出す。失敗した曲は player.db には保存しトーストで件数を出す。mutagen を依存に追加（GPL、D3 決定済み） |
| D13 | Remove from library と player.db の破損時 | Remove は確認なし＋トーストで「Undo」。元に戻す一覧は設定 › Library に置く（U3）。破損時は退避して新規作成 |
| D14 | 最小ウィンドウサイズ | 100% で 1100×700 程度。幅が足りないときはキューを自動で閉じる |
| D15 | ミニプレイヤーの × と Close button の既定 | × = メインに戻る。Close button の既定は Quit（トレイは P2 まで無効） |
| D16 | 曲の複数選択 | 複数選択は残す（Play next / Add to queue / Source の一括設定に使う）。Edit properties は 1 曲のときだけ有効 |
| D17 | 撮影スクリプトの扱い | `tools/screenshots/` に入れる（mock 用の代替ランタイム `dcmini.js` を含む。モックの描画にネットワーク不要になる） |
| D18 | アルバム詳細のスクロール | 上部固定・曲一覧だけスクロール（大きなアルバムでも操作ボタンが隠れない） |
