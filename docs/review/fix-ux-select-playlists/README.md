# fix/ux-select-playlists（U-20・U-16・U-21 と、プレイリストの再レビュー指摘）

土台: `fix/remove-itunes-import`。この `docs/review/` と `docs/screenshots/` は main に入れません。

## 再レビュー指摘（fix/ux-props）
1. 同じ曲が2回あるプレイリストで外すとき、選んだ行の位置で消す（[0,1,0] の3番目 → [0,1]）。
2. 「上へ／下へ」は、見えている曲どうしで入れ替える（ライブラリに無い曲はまたぐ）。
3. 削除を取り消したプレイリストは、元の位置に戻る。
4. プレイリスト画面の Del（編集メニューの項目名）は「このプレイリストから外す」。曲メニューの「ライブラリから外す」は本当にライブラリから外し、Del の表示は付けない。
5. 「自作のプレイリストを moum deck に送る」がオフの間に消したものは、オンに戻したとき `playlist_delete` を送る（送ったことのある id を設定 `deck_sent_playlist_ids` に覚える）。
6. 設定 › moum deck の最後の説明を、渡すものの箇条書きに（プレイリストを追加。U-24 のうちこの段落）。
7. `docs/screenshots/fix-ux-props/` を push（`.gitignore` で除外されていたため `git add -f`）。

## UX
- U-20: 選んだ行は薄い塗り＋枠線、キーボードのフォーカスだけの行は枠線のみ。
- U-16: アルバムの中の画面は、上の見出しを出さず戻るボタンだけ。長さが1分未満なら「0:24」形式。
- U-21 / M3: アルバムの並べ替えメニューに「アーティスト順」「年（新しい順）」「年（古い順）」を追加（年なしは最後）。

## 確認
テスト: `tests/test_ux_playlists.py`（4件追加）、`tests/test_ux_columns.py`（並べ替えと 0:24）。スクリーンショット（ダーク・日本語）: `docs/screenshots/fix-ux-select-playlists/`（before / after の選択行と並べ替えメニュー）。
