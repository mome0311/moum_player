# fix/ux-genre（M2: ジャンルの一覧で絞り込む）

土台: main（1.3.22, 31337f7）。この `docs/review/` と `docs/screenshots/` は main に入れません。

- 曲の画面の右上に「ジャンル」ボタンを追加。押すと、ライブラリにあるジャンルが曲数つき（多い順）で並び、選ぶとそのジャンルの曲だけを表示します。
  - 大文字・小文字・前後の空白が違う同じジャンルは1つにまとめます（いちばん多い書き方で表示）。ジャンルのない曲は一覧に出ません。
  - 絞り込み中は「ジャンル: House ×」のチップが出て、× か「すべてのジャンル」で戻せます。ボタンにも選んだジャンル名が出ます。
- テスト: `tests/test_ux_columns.py::test_the_genre_pill_lists_genres_and_filters_the_songs`
- スクリーンショット（ダーク・日本語）: `docs/screenshots/fix-ux-genre/`（before: ボタンなし、after: メニューと絞り込み後）
