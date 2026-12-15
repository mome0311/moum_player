# fix/ux-props（レビュー資料）

土台: `fix/deck-inbox`（3f5edc8）。このフォルダーとスクショは main に入れません（入れる前に外します）。

## 入っているもの
1. **U-9 プロパティに評価・作曲者・コメント**（461a731、レビュー済み。player.db は schema 11）。
2. **設定の窓**（e94b311）: 以前に覚えた古い大きさ（720×540）は、1回だけ新しい既定 900×680 に広げる。その後は利用者の大きさを保つ（`settings_window_size_v2`）。
3. **レビュー対応**（bdb3651）: 購入元を消しても作曲者・コメントを持つ行は消さない／タグ書き込みを元に戻すと作曲者・コメントも player 側に戻る。どちらも修正前に落ちるテストを追加。
4. **④ 自作プレイリスト**（c8014c1、e7a21a3）。

## ④ の中身
- サイドバーは「プレイリスト」1つ。自作が先、deck のものは deck のアイコン（読み取り専用のまま）。
- 作る: サイドバーの「新しいプレイリスト」、プレイリスト画面のボタン、ファイル › 新しいプレイリスト…（Ctrl+N）。名前だけ入れる小さな窓。
- 曲・アルバム・アーティストの右クリックに「プレイリストに追加 ▸」（先頭に「新しいプレイリスト…」）。
- プレイリスト画面: 曲を外す（右クリック／Del、元に戻せる）、上へ・下へ、右クリックで名前変更・削除（削除は元に戻せる。曲はライブラリに残る）。
- 同じ曲を2回入れられる（iTunes と同じ）。ライブラリに無い曲はリストに残るが表示しない。
- **deck への送信**（player_changes。設計 改訂3 の書式どおり）:
  - `playlist`: value は `{"key": "player-<id>", "name", "tracks": [deck の rel_path]}`、rel_path 欄は空。同じ曲は最初の1回、deck に無い曲は除く。1 MB・10,000 曲を超えないよう切る。
  - `playlist_delete`: 削除したとき。value は `{"key"}`。
  - 作る・名前変更・曲の増減・並べ替えのたびに、そのプレイリストの最新だけを queue。名前を変えても key は変わらない。
  - ('player_changes', 1) が無い古い deck には送らず player.db に残す。deck の曲数が変わったら（再スキャン後）全部送り直す。
  - 設定 › moum deck › 「自作のプレイリストを moum deck に送る」（既定: オン）。
- この版では未実装: フォルダー、スマートプレイリスト、ドラッグでの並べ替え。送るのは「プレイリストの一覧にある list 種別」だけ。

## 判断したこと
- 削除・外すは確認窓ではなく、このアプリの他の操作と同じ「元に戻す」付きの通知にした。
- 削除の「元に戻す」は同じ名前・同じ曲で作り直す（id と deck 側の key は新しくなる。古い key には playlist_delete が送られる）。
- schema v11 は v10 と同じく更新前にバックアップ。v10 までのアプリは v11 のファイルを読み取り専用で開く（U-9 のレビュー済みの判断）。

## 確かめ方
- 画面: `docs/screenshots/fix-ux-props/`（ダークテーマ・日本語。前 = 3f5edc8、後 = このブランチ）。
  `before-playlists` / `after-playlists`、`after-song-menu`、`before-edit-properties` / `after-edit-properties`。
  オフスクリーン描画のため、右クリックのサブメニューは親メニューに少し重なって写っています（実機では右に開きます）。日本語の文字はこの環境の代替フォントです。
- テスト: `QT_QPA_PLATFORM=offscreen python -m pytest -q -p no:cacheprovider`。追加: `tests/test_ux_playlists.py`（10件）、`tests/test_ux_props.py`（2件追加）。
- 古い画面・メニューの並びを前提にしていた6件のテストを新しい並びに直した（test_ui_u1 ×2、test_ui_u2、test_ui_u3、test_ux_mainwin、test_brushup_a）。

## 既知の失敗（クラウド環境のフォントによる。main でも同じ）
test_custom_sources（日本語の表示幅の1件）、test_deck_auto_relink::test_settings_in_japanese、test_deck_watch::test_unusable_wal_side_file_does_not_raise[-shm]、test_japanese_ui ×2、test_layout_overlap::test_overlaps[ja]、test_page_header_width ×3（[ja]）、test_ui_u1::test_japanese_translates_descriptions_and_labels。環境により 8〜10 件。

## Windows 実機で確かめてほしいこと
- Ctrl+N とサイドバーから作る／右クリックのサブメニューの位置。
- moum deck 5 を開いたまま・閉じたままで、作ったプレイリストが deck に出る（読み取り専用）／削除が反映される。
