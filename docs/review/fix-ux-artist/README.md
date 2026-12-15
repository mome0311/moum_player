# U-17 アーティストの中の画面（fix/ux-select-playlists に同梱）

土台と同じブランチです。この `docs/review/` と `docs/screenshots/` は main に入れません。

- アーティストの中の画面は、曲をアルバムごとに並べ、各アルバムの上に帯（ジャケット・アルバム名・年）を出す。
  - アルバムの順: 年の古い順（年なしは後ろ）、同じ年は名前順。アルバムの中はディスク・トラック番号順。アルバムのない曲は最後。
  - この画面では列見出しの並べ替えは使えない（アルバム順が崩れるため）。検索しても同じ並び。
- テスト: `tests/test_ux_columns.py::test_an_artist_page_lists_the_songs_album_by_album_with_a_band_above_each`
- スクリーンショット（ダーク・日本語）: `docs/screenshots/fix-ux-artist/{before,after}-artist.png`
