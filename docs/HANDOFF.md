# 引き継ぎメモ（2026-12-15 時点）

moum player の実装担当を引き継ぐ人向けのメモです。ここに書いたことは書いた時点の状態なので、作業の前に `git log` と各ブランチの中身で確かめてください。

## 1. 今の状態

### main
- `main` = `a218e5b`、版 **1.3.21**（GitHub に push 済み）。
- タグ・GitHub Releases は v1.3.4 以降まだ作っていません。**タグとリリースはユーザーの了承なしに作らないでください**（公開になるため）。

### ブランチ（どれも GitHub に push 済み。上から順に積み重なっています）
| ブランチ | commit | 土台 | 中身 | レビュー |
|---|---|---|---|---|
| `fix/ux-settings` | `14057b9` | main 1.3.21 | UX 3本目：設定のタブを分け直し（ライブラリ／取り込み／変換など）、設定の検索欄（U-7・U-28） | 通過。ただし「中」1つ：前に設定を開いた人は覚えた大きさ 720×540 で開く → 覚えた大きさが新しい既定より小さいときは1回だけ既定 900×680 に広げる。低2つ（ffmpeg の検索で別のタブに移る、最小幅約860px）と見た目1つ（一致なしでも選択タブの色が残る）。次のブランチのついでに直す。 |
| `fix/deck-inbox` | `3f5edc8` | fix/ux-settings | D-4：moum deck 5 の受け取り表 `player_changes` へ渡す（deck_capabilities に `('player_changes', 1)` があるとき。無い古い deck には今までの「deck が閉じたら直接書く」経路） | 通過 |
| `fix/ux-props` | `461a731` | fix/deck-inbox | U-9：プロパティを編集に評価の星・作曲者・コメント。player.db を schema **version 11**（tracks / library に composer・comment）。タグの読み書き（ID3 TCOM/COMM、MP4 ©wrt/©cmt、Vorbis composer/comment）。deck の曲は deck の tracks.comment / composer を読む（player が付けた「[moum player] …」の印は外す） | 未提出。関係するテストは通過、全体テストはまだ |

- 通過したブランチも、main へ入れるのは調整役から「レビュー済み、main へ」と言われてから。入れるときは順に早送り（履歴は一直線）し、版を上げる（次は 1.3.22）。
- `fix/ux-props` の後片づけとしてやること：前後のスクショ1組（前 = `ux-audit/20-edit-properties.png`、後 = `ux-4-props/after-edit-properties.png`、どちらも撮影済み）、レビュー資料作成。レビューの回数を減らすため、④自作プレイリストを同じブランチに積んで一緒に出してもよい。
- レビューで判断を書いておくべき点（U-9）：schema v11 は v10 と同じく更新前に丸ごとバックアップ、v10 までのアプリは v11 のファイルを読み取り専用で開く。星は見出しの下だがタブ順は欄の後ろ。コメントは2行で Enter は改行・Ctrl+Enter で保存。注記の文言は「タグは moum player に保存します（チェックを入れるとファイルにも）。moum deck のタグは変えません。」。

### 版を上げるとき（main に入れるたび）
1. `src/moum_player/__init__.py` の `__version__`
2. `tests/test_win_taskbar.py` 14行目の版
3. `docs/RELEASE_vX.Y.Z.md` を日本語で新しく作る（CHANGELOG ファイルはありません）

## 2. 残りの作業の順番
1. **U-9 の残り**（上の後片づけ）
2. **④ 自作プレイリスト**（U-18、U-3 ③）。D-4 の `player_changes` 前提で作る。
   - player_db に playlists / playlist_items の CRUD はすでにある（create/rename/move/delete/set_playlist_paths/add_to_playlist/playlist_counts）。UI がまだ。
   - 「＋ 新しいプレイリスト」（サイドバーとプレイリスト画面）と Ctrl+N。
   - サイドバーは「プレイリスト」1つにまとめ、deck のものには小さな印。
   - 曲の右クリックに「次に再生／キューに追加／プレイリストに追加 ▸」。アルバムの右クリックにも「プレイリストに追加」。
   - deck へは kind `playlist` / `playlist_delete` で送る。deck の再スキャン後に送り直す（deck に無い曲は deck 側で飛ばされるため）。
3. **⑤ iTunes 取り込み**：評価・再生回数・プレイリストを Library.xml から取り込む。
4. **ux-audit の中・低**（`U-8` 列の追加：ジャンル・年・アルバムアーティスト・作曲者・コメント・ファイル形式、ほか U-16〜U-28）。UX に合わせて見た目（配置・余白・色・アイコン）も直してよい（ユーザー了承済み）。
5. **中優先**（音楽管理を先に）：スマートプレイリスト、ジャンル・年の表示と検索、情報の一括編集、アートワーク管理、並べ替え・絞り込みの強化、D-5・D-10。EQ など再生寄りはその後。
- 触らないもの：D-6・D-7・D-8・D-9（moum deck 側の変更）。対象外：iPhone 同期、Apple Music、ポッドキャスト、AirPlay。
- 後回し：アップデート確認（他が片づいたらユーザーに聞く）。

## 3. 決まっている方針
- **画面の文字・報告は日本語（丁寧語）。**
- **スクショ**：いつもダークテーマ・日本語の画面で撮る。UX の直しは前後1組。変わった画面だけ、撮り直しは必要なときだけ。
- **節約の進め方**（ユーザー「出来るだけ節約をした開発にしてほしい」）：
  - 全体テストは main に入れる前と版上げのときだけ。途中は関係するテストだけ。
  - 文言・注記・翻訳の小直しは単独のブランチにせず、次の機能ブランチにまとめる。
  - 大きいファイルの読み直しや同じ調べ直しを避ける。報告は短く。
  - ブランチは意味のある単位（ux-audit なら数項目ずつ）にまとめ、レビューに出す回数を減らす。
- **push**：ユーザーに確かめてから。今回の push（main 1.3.21 とブランチ3本）はユーザー了承済み。
- **player.db の後始末**はファイルの削除だけ（履歴は書き換えない）。
- **moum deck への送り方**：
  - 評価・再生・プレイリストは deck と共有する形。deck_capabilities に `('player_changes', 1)` があれば `player_changes` 表へ短いトランザクション（BEGIN IMMEDIATE、busy_timeout あり）で INSERT。無ければ deck が閉じているときに直接書く。
  - rel_path は deck の tracks.rel_path をそのまま（区切りは /）。同じ曲は1回だけ送る。
  - 評価は最後に変えた側が優先。deck に無い曲は player.db にだけ置き、送らない。
  - プレイリストは重複を1つにまとめ（件数は表示）、フォルダーは平らに、スマートはその時点の中身で固めて送る。player が作ったものだけ更新し、deck 側で変えたものは上書きしない（「deck 側で変更あり」と出す）。
  - deck の受け取り側の決まりの写し：共有フォルダー `moum-player-review/from-moumdeck/d4-player-changes.md`。
- **テスト**：`QT_QPA_PLATFORM=offscreen python -m pytest -q -p no:cacheprovider`（全体で約7〜8分）。このクラウド環境では環境のせいでいつも次の **8件** が落ちる（日本語の表示幅・WAL 関係）。これ以外が落ちたら直す：
  - test_custom_sources::test_japanese_labels_for_the_new_ui
  - test_deck_auto_relink::test_settings_in_japanese
  - test_deck_watch::test_unusable_wal_side_file_does_not_raise[-shm]
  - test_japanese_ui::test_every_page_and_panel_in_japanese_has_every_text
  - test_japanese_ui::test_no_japanese_label_is_cut_off
  - test_layout_overlap::test_overlaps[ja]
  - test_page_header_width::test_search_placeholder_is_short_when_narrow_and_full_when_wide[ja]
  - test_ui_u1::test_japanese_translates_descriptions_and_labels
  - レビュー担当の環境では8〜10件。スクショのテストは全体テストと同時に走らせない。
- コミットのメッセージは日本語。

## 4. レビュー資料の置き方
- このプロジェクトの共有フォルダー（`/mnt/project-files/`）を使います。別のセッションから見えないときは、調整役に渡し方を確かめてください。
- 提出物：`moum-player-review-input/<ブランチ名の / を - にしたもの>/` に
  - 差分の patch と git bundle（土台からブランチまで。土台の main の bundle も一緒に）
  - 日本語の README（何を直したか、判断したこと、試したこと）
  - known-failures.txt（全体テストの失敗一覧）
  - shots/（前後のスクショ）
- スクショの置き場：`moum-player-screenshots/<区切り>/`（ux-audit/ に UX 点検用の全画面57枚と README）。
- レビュー結果：`moum-player-review/review-<ブランチ名>.md`。UX の一覧は `moum-player-review/ux-audit.md`、iTunes との差は `itunes-migration.md`、deck 連携案は `moumdeck-integration.md`。

## 5. Windows 実機で確かめてもらうこと（ユーザーの手元で）
- 再生中の曲にタグを書き込んだ後、同じ位置から鳴るか
- ffmpeg の自動インストール
- アンインストール後に %LOCALAPPDATA%\Programs\moum_player が残らないか
- ドライブ文字のフォルダーと共有フォルダー（\\server\share）の曲の再生・変換、UNC パス上の DB が開けない既存の問題
- 言語の切り替え中に落ちないか、Alt+テンキーで評価できるか
