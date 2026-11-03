# moum player UI 実装・詰め込み依頼

## 1. 依頼の概要

moum player（`F:\02_claude\moum_player`）の UI を、**デザイナーが作ったモックのとおりに実装し、突き詰めて**ください。P1（ライブラリ表示と再生）は動いていますが、画面は「動く」段階です。

- **見た目と操作の正（唯一の基準）**: `mock\Moum deck UI mockups\design_handoff_moum_player\`
  - `README.md`（仕様全文。色・寸法・タイポ・全画面・状態・キーボード）
  - `moum player UI.dc.html`、`moum player Splash.dc.html`（`support.js` を同じフォルダに置いてブラウザで開く。Tweaks で theme / lang / state / uiScale を切り替えられる）
- モックは HTML のリファレンスで、プロダクションコードではありません。**PySide6 で再実装**します。README の値（トークン、寸法、radius、フォントサイズ）は最終値です。
- 今回は **UI 層と、それを動かすための player 独自 DB（§4）** が範囲です。再生エンジン（`audio/`）と deck DB のリーダー（`library/deck_reader.py`）の振る舞いは変えません。

## 2. 最初にやること

1. `docs/P0_PROPOSAL.md`、`README.md`、モックの `README.md` を読む。
2. モックの HTML を開き、全画面・全状態を確認する。`src/moum_player/ui/` の現状を把握する。
3. 現状とモックの**差分一覧**と、**実装方針**（Qt でモックをどう作るか。例: 角丸・影・2 段見出し・ドラッグ並べ替え・表示サイズの拡縮・フレームレスのウィンドウとメニューバー）を短くまとめて提示する。大きな選択肢（フレームレスにするか、標準のウィンドウ枠を使うか等）は、作り込む前に私に確認する。

## 3. 実装する範囲

モックの次の画面をすべて実装します（README の節名で示します）。

- メニューバー、サイドバー（LIBRARY / PLAYLISTS · FROM DECK / SOURCES / DB 状態ピル）
- 一覧エリア（ヘッダー、検索、Columns、Grid / List、曲一覧、アルバム／アーティスト／プレイリストのグリッド、アルバム詳細、空・0 件）
- キュー、再生バー、コンテキストメニュー
- **プロパティ編集ダイアログ**（曲・アルバム）
- **設定**（Settings。General / Library / moum deck / Playback / Export / Shortcuts / About）
- **エラートースト**、DB のバナー（noDb / locked）
- **ミニプレイヤー**（ピン＝最前面を含む）
- **スプラッシュ**（デスクトップ 560×340。ステップ表示は実際の起動処理に連動）
- **表示サイズ**（80〜125%、ウィンドウは変えず中身だけ拡縮。OS の DPI と掛け合わせる）
- 日英切り替え（英語が基準、**日本語は説明文のみ翻訳**。ボタン・メニュー・列名は英語のまま）、ダーク／ライト、キーボード操作

### 実際に動かすもの／殻だけのもの

| 機能 | 今回の扱い |
|---|---|
| 一覧、検索、並べ替え、再生、キュー、プレイリスト表示（deck 由来、読み取り専用） | **動かす** |
| deck の BPM・キーを表示（読み取り専用）、DB 状態（connected / not found / locked）、Refresh | **動かす** |
| 購入元（Sources）の表示・絞り込み・編集、プロパティ編集の保存 | **動かす**（player 独自 DB。§4） |
| 設定の保存と即時適用（Language / Theme / Display size / Output device / Gapless など、すでにエンジンにあるもの） | **動かす** |
| **Export library**（書き出しの設定・進捗・完了の画面） | **画面の殻だけ**。Export ボタンは無効にし、「Coming soon」相当の表示。仕様は別途設計して承認を取る |
| Crossfade、Volume levelling、Exclusive mode、Watch folders、Open at sign-in、Close to tray、Check for updates、Add folder / Import from moum deck | **画面は作り、動かない項目は無効表示**（理由をツールチップに）。P2 以降で実装 |
| Remove from library、Show in folder | Show in folder は動かす。Remove は player 独自 DB から外す動作（ファイルと deck DB は触らない） |

## 4. player 独自 DB（購入元・編集内容）

購入元は deck の DB に無い情報なので、**player 独自の SQLite（`<MOUM_PLAYER_APP_DATA_DIR>/player.db`）に持ちます**（決定済み）。

- **deck DB は読み取り専用のまま。書き込まない。**
- 曲の識別は、deck の `tracks.id` ではなく**正規化したファイルパス**（`os.path.normcase(os.path.normpath(...))`。deck の `sources._norm` と同じ流儀）で行う。deck の DB が無い・入れ替わっても、player の情報が残るようにする。
- 持つ情報: 購入元（Bandcamp / Beatport / iTunes Store / CD / Other）、モックのプロパティ編集で上書きしたタグ値（Title / Artist / Album artist / Album / Genre / Track # / Year）、アルバム単位の編集（収録曲全てに反映）、ジャケットの差し替え、player の再生位置など。
- **表示は「player の上書き値 > deck DB の値」の順**。上書きが無ければ deck の値をそのまま出す。BPM / Key は deck の値を編集不可で表示（モックの注記どおり）。
- 「Also write tags to file」（既定オフ）: チェック時だけ、mutagen でファイルのタグを書き換える。AIFF は ID3 チャンク。**実ファイルを書き換える操作なので、テストでは必ず一時フォルダのコピーを使い、書く前に確認ダイアログ相当の注意書きを出す**。
- player.db は自前なので WAL を使ってよい。マイグレーションは `user_version` で管理し、古い／新しい版でも落ちないこと。
- **「データの行き来」の方針**: 最終的に、player↔deck でライブラリ・プレイリスト・履歴・解析結果を相互に見られるようにするのが目標です。ただし deck 側の改修（P0 提案書 §3、承認前）が必要なので、**今回の UI では deck→player の読み取りだけ**を動かし、player→deck の書き込みは実装しません。書き込みを前提にした画面（Import from moum deck など）は殻にとどめます。player の上書き値は deck には反映されない旨を、モックの注記（「Saved to the moum player library. moum deck is not changed.」）どおりに表示します。

## 5. 守ること

- 返事は**日本語**で。
- **コミット、タグ付け、プッシュはしない**（私が頼んだときだけ）。
- 私の実データ（`%APPDATA%\moum_deck`、`%APPDATA%\moum_player`）に、テストや試作で**触らない**。実行・撮影は必ず `MOUM_PLAYER_APP_DATA_DIR` と `MOUM_DECK_APP_DATA_DIR` を一時フォルダに向け、合成 DB（`tests/synth.py`）を使う。
- `F:\02_claude\moum_deck` は**読み取り専用**。変更しない。deck の DB への書き込みもしない。
- 再生エンジン（`audio/`）、DB リーダー（`library/deck_reader.py`）の**振る舞いは変えない**。UI のために必要な口（シグナル、プロパティ等）を足す場合は最小限にし、理由を報告する。
- 2 万曲の合成 DB で、一覧のスクロール・検索・ビュー切り替えが引っかからないこと（`tests/test_perf_20k.py` を維持し、UI 側の計測も足す）。
- 既存の pytest（121 件）をすべて通し、新規のテスト（pytest-qt、offscreen。player.db のテストを含む）を足す。実機・実マウス・実音声・高 DPI 実機が要る確認は「**未確認**」と明記する。
- ライセンス（GPL-3.0）と、同梱フォント（Inter Tight、OFL）の表記を壊さない。新しい素材（アイコンセット等）を足すなら出典とライセンスを `THIRD_PARTY_NOTICE.md` に書く。
- モックの README に「要確認」とある点（プロパティの保存仕様など）や、モックと現実装が食い違う点は、勝手に決めず報告にまとめる。
- 疑問は最初にまとめて聞いてよいが、調べて分かることは聞かずに調べる。

## 6. 進め方

| 段階 | 内容 | 終わりの条件 |
|---|---|---|
| U0 | モックと現状の差分一覧、実装方針、player.db の設計の提示 | 私が方針を承認する |
| U1 | 全体レイアウト（メニューバー、サイドバー、再生バー）、一覧、グリッド、アルバム詳細、ジャケット、表示サイズ | 日英・ダーク／ライトのスクリーンショットをモックと見比べて確認 |
| U2 | 検索、キュー（ドラッグ並べ替え）、コンテキストメニュー、プロパティ編集、player.db、状態（empty / noDb / locked / unplayable）、キーボード操作 | 同上 |
| U3 | 設定、Export library の殻、ミニプレイヤー、スプラッシュ、細部（ホバー・押下・無効状態、アイコン、高 DPI）、アクセシビリティ | 同上 ＋ 全テスト成功 |

各段階の終わりに、**スクリーンショット（ライト／ダーク × 日／英。モックの同じ画面と並べて比較）の保存先**、動作確認の方法、テスト結果（件数・失敗があれば原文）、未確認の点を報告してください。スクリーンショットは `docs/screenshots/` に保存してください（リポジトリに含めるかは私が決めます）。

## 7. 受け入れ基準

- [ ] モックの全画面（メニューバー、サイドバー、各ビュー、アルバム詳細、キュー、再生バー、プロパティ編集、設定、Export の殻、ミニプレイヤー、スプラッシュ、トースト、バナー）が、モックと見分けがつかない水準で再現されている。
- [ ] 全画面が、ライト／ダーク × 日／英の 4 通りで崩れない。
- [ ] 購入元とプロパティの編集内容が player.db に保存され、再起動後も残る。deck の DB・ファイルは変更されない（テストで検証）。
- [ ] 2 万曲の合成 DB で、スクロール・検索・ビュー切り替えが引っかからない。
- [ ] 再生、シーク、キュー、検索、ビュー切り替えがキーボードだけで操作できる。
- [ ] 表示サイズ（80〜125%）、ウィンドウのリサイズ、高 DPI（125%・150%）で破綻しない。
- [ ] 既存の 121 件を含む pytest がすべて通る。
- [ ] deck の実データ・deck のコードを一切変更していない。
