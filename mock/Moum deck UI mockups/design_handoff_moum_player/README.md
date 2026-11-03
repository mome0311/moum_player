# Handoff: moum player — デスクトップ / ミニプレイヤー / スプラッシュ

## Overview
moum player は moum deck の兄弟アプリの音楽プレイヤー。moum deck のデータベースを**読み取り専用**で参照し、BPM・キー・プレイリストを表示する。本パッケージはその UI リファレンス。

- **デスクトップ**（Windows 想定、1440×900）：メニューバー、サイドバー、一覧、キュー、再生バー、アルバム詳細、プロパティ編集、ミニプレイヤー、**ライブラリ書き出し**、**設定**、表示サイズ変更
- **スプラッシュ**：デスクトップ 560×340
- Android 版は今回の依頼範囲外

## About the Design Files
同梱の HTML は **HTML で作ったデザインリファレンス**であり、プロダクションコードではない。対象コードベースの既存環境（なければ最適なフレームワークを選定）で**このデザインを再実装すること**。

- `moum player UI.dc.html`、`moum player Splash.dc.html` をブラウザで開く（`support.js` を同じフォルダに置く）。
- 構成：テンプレート（`{{ }}` 穴、`<sc-for>` / `<sc-if>`）+ 末尾の `class Component`。モックデータ（`ALB` アルバム、`TRACKS` / `TR` 曲、`PLAYLISTS`）と全挙動はロジック内。
- デスクトップは Tweaks（props）で `theme`（light / dark）、`lang`（en / ja）、`state`（normal / empty / noDb / locked / unplayable）、`uiScale`（80–125）を切替可能。

## Fidelity
**High-fidelity**。色・寸法・タイポは最終値。デスクトップは大部分がインタラクティブ。

## Design Tokens
moum deck v4 と同じ地とタイポ。アクセントは**ティール 1 色**（deck のオレンジ / ブルーは使わない）。Broadsheet デザインシステムは使わない。

### Colors
| Token | Light | Dark | 用途 |
|---|---|---|---|
| --ground | #d4ccc3 | #161514 | ウィンドウ背景 |
| --tile | #c9c0b6 | #22201e | サイドバー、キュー、再生バー、ミニプレイヤー |
| --raised | #e3ddd5 | #2f2c29 | ホバー、選択行、オフのピル |
| --paper | #f8f6f2 | #1b1a18 | 一覧パネル、検索欄、メニュー、ダイアログ |
| --well | #b9afa4 | #3b3733 | スライダー溝、セグメント溝 |
| --groove | #a3998e | #57514b | 点線、チェックボックス枠、スクロールバー |
| --ink | #141312 | #f1ede8 | 文字、スライダー塗り |
| --mute | #5d564e | #ada59c | 補助テキスト |
| --soft | #857c72 | #7f786f | 2 段見出しの 2 行目 |
| --acc | #0b7f78 | #3cc4b8 | 再生ボタン、再生中の曲、オン状態、フォーカス |
| --accInk | #ffffff | #0b1413 | アクセント上の文字 |
| --accSoft | #cfe3df | #1d3734 | 再生中の行、Now playing カード、フィルタチップ |
| --warn | #e8453c | #ff6b5e | DB 未検出、再生エラー、閉じるボタンのホバー |
| locked | #e0a400 | 同 | DB ロック中のドット |

仮アート色：#e9b949 #9aa7b0 #d9764a #6f7f73 #b9a38c #3d4a5c #a8645a #7c8fa6（単色 + アルバム名のイニシャル）

### Typography
- **Inter Tight** 400–800。
- **2 段見出し**：同サイズ・800、1 行目 --ink / 2 行目 --soft。line-height 1–1.05、letter-spacing −0.02〜−0.035em。例：ビュー見出し 30px「Songs / 48 songs · 4 h」、アルバム詳細 48px、ロゴ 20px「moum / player」
- 小ラベル 11px / 700 / 0.06em / 大文字 / --mute。数値は tabular-nums。

### Radius / Shadow
- タイル 24px、ウィンドウ 20px、ダイアログ 28px、メニュー 14–16px、行 12px、ジャケット 7–28px（サイズ比例）、ボタン / チップ 999px
- ウィンドウ `0 30px 80px rgba(60,50,40,0.18)`、メニュー `0 14px 36px rgba(30,20,10,0.25)`、ミニプレイヤー `0 24px 60px rgba(40,30,20,0.28)`
- スクロールバー：幅 6px、つまみ --groove 角丸 3、矢印ボタンなし、横スクロールなし

## Screens / Views — Desktop（1440×900、padding 16、gap 16）

### メニューバー（高 32）
ロゴドット 16px → **File / Edit / View / Controls / Help**（13px/600、高 28、ホバー --raised）→ スペーサー → 表示サイズ「− 100% +」（--tile のピル）→「moum player」12px → ミニプレイヤー切替 → 最小化 / 最大化 / 閉じる（各 40×28、閉じるのホバー = --warn）
- クリックで開く、開いた状態で隣にホバーすると切替、外側クリック / Esc で閉じる
- 項目：左 18px にチェック（--acc ✓）、ラベル 13px/600、右にショートカット 11px（nowrap）、区切り 1px --raised

| メニュー | 項目 |
|---|---|
| File | Add folder… (Ctrl O) / Import from moum deck… / **Export library… (Ctrl E)** / **Export again to MOUM_USB** / Show in folder / **Settings… (Ctrl ,)** / Exit (Alt F4) |
| Edit | Edit properties… (Ctrl I) / Find (Ctrl F) / Select all (Ctrl A) / Copy (Ctrl C) / Remove from library (Del) |
| View | Songs / Albums / Artists / Playlists (Ctrl 1–4、現在に ✓) / Show queue (Ctrl Q) / Dark mode (Ctrl D) / Zoom in (Ctrl +) / Zoom out (Ctrl −) / Actual size (Ctrl 0) / Mini player (Ctrl M) |
| Controls | Play/Pause (Space) / Next (Ctrl →) / Previous (Ctrl ←) / Shuffle (Ctrl S) / Repeat off·all·one / Volume up·down (Ctrl ↑↓) |
| Help | Keyboard shortcuts (F1) / Third-party notices / About moum player |

### サイドバー（幅 232、--tile、radius 24）
- ロゴ：30px ティール丸 + 2 段 20px「moum / player」
- **LIBRARY**：Songs / Albums / Artists / Playlists（件数右寄せ）。選択中 = --paper + 700
- **PLAYLISTS · FROM DECK**：deck のプレイリスト（読み取り専用）
- **SOURCES**（購入元）：Bandcamp / Beatport / iTunes Store / CD / Other（件数）。クリックで曲を絞り込み
- 最下部：deck DB 状態の小さなピル（高 28、7px ドット + 11px/700）。connected = --acc / not found = --warn / locked = #e0a400。説明文は title（ツールチップ）
- 内容があふれる場合は overflow hidden（DB ピルは flex:none）

### 一覧エリア
**ヘッダー行**：（アルバム詳細時のみ ‹ 戻る 40px 丸）→ 2 段見出し 30px（はみ出しは省略記号）→ アーティストフィルタチップ（--accSoft、×付き）→ 検索欄（flex 0 1 340px、min 200、高 40、--paper、フォーカスで 2px --acc 枠、空なら「Ctrl F」バッジ、入力ありなら × ）→ Songs 系のみ「Columns」（Album / BPM / Key / Source の表示切替、Source は既定オフ）/ グリッド系のみ Grid・List セグメント

**バナー**（noDb / locked 時）：--tile、ドット + 文 14px + ボタン（Locate… / Retry）

**曲一覧**（--paper、radius 24）
- 列 grid：`36px | 2.2fr | 1.4fr | 1.4fr(Album) | 52px(Time) | 48px(BPM) | 40px(Key) | 96px(Source)`、gap 14。見出し 11px/700、クリックでソート（↑↓、もう一度で反転）
- 行 高 40、radius 12、14px/500。ジャケット 28px radius 7。選択 = --raised + 2px --acc 内枠。再生中 = --accSoft、タイトル --acc/700、番号の代わりにイコライザ（3 本の --acc バー）
- noDb 時 BPM / Key は「—」（--soft）。未解析曲も「—」
- シングルクリック選択、ダブルクリック再生、右クリックでコンテキストメニュー

**グリッド**（Albums / Artists / Playlists）：`repeat(auto-fill, minmax(168px,1fr))`、gap 22/18。アルバム radius 18、アーティストは円形で中央寄せ。ホバー 4px --acc リング。List モード：44px サムネ + 名前 + メタ + 合計時間

**アルバム詳細**（iTunes 風、アルバムをクリックで開く）
- 上部 grid `232px | 1fr`、gap 32、padding 28：ジャケット 232px（radius 20、影 `0 18px 40px rgba(30,20,10,0.25)`）
- 右：キッカー「ALBUM · BANDCAMP · FLAC」12px → 2 段 48px（アルバム名 / アーティスト）→ メタ 14px「2021 · House · 6 songs, 31 min」→ **Play**（--acc ピル 44px）/ **Shuffle**（--tile）/ **…**（44px 丸）
- 下に曲一覧（Album 列なし、番号 = トラック番号、トラック番号順固定）
- 「…」メニュー：Play / Play next / Add to queue / **Edit album info…** / **Change artwork…** / Show in folder

**空・0 件**：No music yet（Add folder… / Import from moum deck）、No results「“query”」（Clear search）

### キュー（幅 320、--tile）
2 段 22px「Up next / 5 songs · 21:40」+ Clear → Now playing カード（--accSoft）→ 行（ドラッグハンドル 3 本線 / 36px アート / タイトル + アーティスト · 時間 / × 削除）。**ドラッグで並べ替え**、ダブルクリックで再生。空のときは説明文

### 再生バー（高 104、--tile、grid `340px | 1fr | 340px`）
- 左：アート 68px radius 14 + 2 段 18px + メタ 12px（アルバム · BPM · Key）
- 中：Shuffle 38 / Prev 42 / **Play 54（--acc）** / Next 42 / Repeat 38（オン = --acc + 下ドット、one は「1」）。シーク：溝 5px --well、塗り --ink、つまみ 13px（3px --tile の縁）、左右に経過 / −残り
- 右：音量アイコン + スライダー 96px / 設定（歯車 38px）/ 出力デバイスピル / ミニプレイヤー / キュー切替（オン = ink 塗り）

### コンテキストメニュー（右クリック、幅 210）
Play (Enter) / Play next / Add to queue / Go to album / Go to artist / **Edit properties… (Ctrl I)** / Show in folder

### プロパティ編集ダイアログ（幅 640、--paper、radius 28、背景 rgba(20,19,18,0.38)）
- ヘッダー：88px アート + 2 段 26px（「Edit properties / 曲名」or「Edit album / アルバム名」）。アルバム時は Change artwork… / Remove
- フィールド（2 列 grid、ラベル 11px、入力 高 40 --raised radius 12、フォーカス 2px --acc）
  - 曲：Title（2 列）/ Artist / Album artist / Album / Genre / Track # / Year
  - アルバム：Album（2 列）/ Album artist（2 列）/ Year / Genre — **保存で収録曲全てに反映**
- Source：5 つのチップ（選択 = ink）
- 情報欄（--ground）：FILE パス、BPM · KEY（deck の値、編集不可、注記「From moum deck analysis. Change it in moum deck.」）
- 「Also write tags to file」チェック（既定オフ）+ Cancel / Save（--acc）
- 注記：「Saved to the moum player library. moum deck is not changed.」
- **保存仕様（要確認）**：既定は player 側ライブラリのみ。チェック時のみファイルのタグも書き換え。deck DB には書かない。Esc でキャンセル


### ライブラリ書き出し（Export library、幅 1080、--ground、radius 28）
**目的**：別の USB / HDD / フォルダに同じライブラリを構築する。DJ 用 USB、バックアップ、別 PC とライブラリ状態を揃える用途。開き方：File › Export library…（Ctrl E）、File › Export again to MOUM_USB（前回設定で再書き出し）、設定 › Export › Export now…

**設定画面**：見出し 2 段 30px「Export library / to MOUM_USB」。grid `1fr | 340px`、gap 18
- **DESTINATION**（3 列カード、radius 18、選択 = --paper + 2px --acc 内枠）：名前 15px/800、種別 · FS · 容量、使用量バー 5px、前回書き出し日 + 空き容量
  - MOUM_USB（USB / exFAT / 64 GB）、Backup HDD（外付け HDD / NTFS / 2 TB）、Choose folder…（任意フォルダ・ネットワークドライブ）
- **PURPOSE**（プリセット。選ぶと INCLUDE / SYNC / FOLDERS をまとめて設定）
  | プリセット | 説明 | INCLUDE | SYNC | FOLDERS |
  |---|---|---|---|---|
  | DJ USB | moum deck が USB を読む並びで書き出す | DB と設定以外すべて | Add and update | moum deck layout |
  | Backup | DB・設定込みの完全コピー | すべて | Mirror | Same as library |
  | Another PC | 相対パスで、別 PC の moum player でそのまま開ける | すべて | Mirror | Same as library |
- **INCLUDE**（2 列チェック）：Music files / Artwork / Playlists / moum deck analysis（BPM・キー・キュー・グリッド）/ Library edits / Library database & settings
- **SONGS**：Whole library / Playlists only（プレイリストのチップを複数選択）
- **SYNC**：Add and update（何も削除しない）/ Mirror（ライブラリから消した曲は書き出し先からも削除）。下に説明文
- **FOLDERS**：moum deck layout / Same as library / Artist › Album
- **SUMMARY**（--tile、radius 22）：2 段 28px「N songs / 容量」、New / Changed / Removed（Mirror 時のみ）/ Unchanged の 2×2、To copy（ファイル数 · 容量）、Time（目安 · 速度）、容量バー 8px（使用 = ink、追加分 = --acc）+ 書き出し後の空き。**空き不足なら --warn の警告を出し Export を無効化**。exFAT + DJ USB 時は互換性の注記
- チェック：Verify files after copying（既定オン）/ Eject when finished（USB・外付けのみ、既定オン）
- フッター：注記「Only new and changed files are copied.」+ Cancel / **Export**（--acc、無効時 --well）

**書き出し中**：フェーズ名（Copying music and artwork → Verifying copied files / Writing playlists and analysis）、進捗バー 10px（--acc）、「N of M files · x of y GB」、残り時間 · 速度、処理中ファイルパス。注記「再生は続けられる / ドライブを抜かない」+ Cancel export
**完了**：64px --acc の ✓ 丸 +「MOUM_USB is up to date」+ 件数（削除数・検証結果）+ 取り出し済みなら「You can unplug it.」/ Show log / Done

**実装メモ**：差分コピー（サイズ + 更新日時 or ハッシュで比較）。Mirror の削除は書き出し先のうち moum が管理するファイルのみ対象にすること。前回の書き出し設定は書き出し先ごとに保存。プロトタイプの容量・件数・速度は仮計算

### 設定（Settings、1040×720、--ground、radius 28）
grid `220px | 1fr`。左ナビ（--tile）：2 段 22px「Settings / moum player」+ General / Library / moum deck / Playback / Export / Shortcuts / About（選択 = --paper + 700）。右：2 段見出し 30px + Done（ink ピル）、本文は --paper パネル（radius 22）に行を並べる。行 = 左にラベル 15px/700 + 説明 13px --mute、右にコントロール、下に 1px --raised の罫線
コントロール：セグメント（--well 溝 / 選択 ink）、トグル（44×26、オン = --acc、ノブ 22px --paper）、ボタン（38px ピル）、チップ、スライダー（200px）
| セクション | 項目 |
|---|---|
| General | Language（English / 日本語、即時反映）/ Theme（Light / Dark）/ Display size（80–125%）/ Open at sign-in / Show splash screen / Close button（Keep playing in tray / Quit） |
| Library | Music folders（一覧 + × 削除 + Add folder…）/ Watch folders / Rescan library（最終スキャン日時 · ファイル数）/ File types（FLAC MP3 M4A WAV AIFF OGG）/ ffmpeg（状態ドット、未導入なら Install… / Locate…） |
| moum deck | DB 状態（Connected / Not found / In use、パス、Locate… / Refresh now）/ Show BPM and key / Show deck playlists / Refresh when moum deck closes / 注記「moum deck の DB には書き込まない」 |
| Playback | Output device / Exclusive mode / Gapless playback / Crossfade（Off–12 s）/ Volume levelling（Off / Track / Album、ReplayGain or deck Auto gain）/ Resume where I left off |
| Export | Default destination / Default purpose / Verify files after copying / Eject when finished / Export now… |
| Shortcuts | キー一覧（2 列、表示のみ） |
| About | バージョン / Check for updates / Check now / Third-party notices |
開き方：File › Settings…、Ctrl ,、再生バーの歯車。Esc / Done / 背景クリックで閉じる。設定は即時適用・自動保存で実装すること（プロトタイプは保存なし）

### エラートースト（unplayable）
画面下中央、--ink のピル：--warn ドット + 文（例「“Tram Line 4.m4a” can’t be played. ffmpeg is needed for m4a files.」）+ How to install / Skip

### ミニプレイヤー（幅 440、--tile、radius 20）
- タイトル行 24px：ロゴドット + 「moum player」12px / **ピン（最前面、オン = --acc）** / フルプレイヤーへ戻る ⤢ / ×
- grid `112px | 1fr`：ジャケット 112px radius 16 / 2 段 18px + シーク 4px + 経過・残り 11px + Shuffle 32 / Prev 36 / Play 44（--acc）/ Next 36 / Repeat 32 + 音量 64px
- 切替：Ctrl M、再生バーのボタン、メニューバー右上、View › Mini player

### 表示サイズ
80 / 90 / 100 / 110 / 125%。**ウィンドウサイズは変えず中身だけ拡縮**（プロトタイプは CSS `zoom` + フレームを 1440/z × 900/z に）。メニューバーの「− % +」（% クリックで 100%）、View メニュー、Ctrl + / − / 0。ミニプレイヤーにも適用。実装では OS の DPI スケールと掛け合わせる設定値として保存すること

### キーボード
Space 再生/停止、← → 5 秒シーク、↑ ↓ 選択、Enter 再生、Ctrl F 検索（Esc でクリア）、Ctrl I 編集、Ctrl E 書き出し、Ctrl , 設定、Ctrl M ミニ、Ctrl 1–4 ビュー、Ctrl Q キュー、Ctrl D ダーク、Ctrl + − 0 表示サイズ。テキスト入力中は Space / 矢印を奪わない

### 状態（Tweaks `state`）
| state | 表示 |
|---|---|
| normal | 通常 |
| empty | No music yet、件数 0、再生バーは「Nothing playing」 |
| noDb | バナー + DB ピル not found、BPM / Key は「—」 |
| locked | バナー（Retry）+ DB ピル locked、前回値を表示 |
| unplayable | エラートースト |

`lang=ja` は説明文のみ日本語（ラベル・ボタンは英語のまま）。

## Splash
**S1 デスクトップ（560×340、--ground、radius 24、padding 36/40/32）**
- 76px ティール丸（中に 26px --ground の丸）+ 2 段 52px「moum / player」
- 下部：進捗バー 5px（--well / --ink）、現在のステップ 13px/600 + 右に %、最下段に deck DB 状態（7px ドット + 11px/700 大文字）と「v0.1.0」（仮）
- ステップ：Opening library → Reading moum deck database → Checking 2,418 files → Loading artwork → Ready。完了したらメインウィンドウへ

## State Management（デスクトップ）
view（songs / albums / artists / playlists）、exp（書き出しダイアログ：step setup/running/done, dest, preset, incl, mode, layout, scope, pls, verify, eject, prog）、set（設定のセクション）、cfg（設定値）、filter（album / artist / pl / src）、q、sort {k, dir}、sel、cur、playing、pos、shuffle、repeat（off / all / one）、vol、queue[]、queueOpen、cols {album, bpm, key, src}、colsOpen、menu（コンテキスト / アルバム）、mb（メニューバー）、edit {kind, key, f, tags}、mini、pin、zoom、themeOv、gridMode
- 曲データ：id, title, artist, albumArtist, album, year, genre, no, dur, src（購入元）, bpm / key（deck 由来、null 可）, file
- 再生終了で queue 先頭 → なければ一覧の次。Prev は 3 秒以上再生済みなら頭出し

## Assets
- ジャケットは仮（単色 + イニシャル）。実装ではファイル埋め込み / フォルダ画像を使用
- アイコンは簡易 SVG（検索、再生系、シャッフル、リピート、音量、キュー、ミニプレイヤー、ピン）。実装では統一したアイコンセットに置き換えて可
- 曲・アーティスト名、ファイルパス、件数、バージョンは全て仮

## Files
- `moum player UI.dc.html` — デスクトップ一式（メニューバー、全ビュー、編集 / 書き出し / 設定ダイアログ、ミニプレイヤー、表示サイズ、状態 Tweaks）
- `moum player Splash.dc.html` — スプラッシュ（デスクトップ、クリックで再生し直し）
- `support.js` — `.dc.html` 表示用ランタイム（実装には不要）
