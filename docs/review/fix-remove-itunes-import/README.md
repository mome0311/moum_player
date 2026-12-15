# fix/remove-itunes-import（iTunes 取り込み機能の撤去）

土台: `fix/ux-list`。main へは入れません（この `docs/review/` と `docs/screenshots/` は main に入れない）。

## 変更点
- 取り込みの入口をすべて撤去: ファイルメニュー「iTunes ライブラリを取り込む…」、設定 › 取り込みの iTunes 行、空ライブラリ画面のボタン、`import_itunes`、ドロップした Library.xml の受け付け。
- 取り込みパネル・取り込み処理から iTunes 専用の部分（XML 解析、ネットワーク上の曲を含める、見つからない曲の数）を削除。`library/itunes_xml.py` は削除。
- 空ライブラリ画面: 「フォルダーを追加…」（主ボタン）・「ファイルを追加…」・「CD を取り込む…」の 3 つ。説明文もそれに合わせて変更。
- 表示文言（`i18n_ja.py`）と README_ja.md・docs/basics.md・docs/library.md の記述を整理。
- 残したもの: 購入元の「iTunes Store」、ジャケット・曲名の iTunes Search API、タグ書き込みの iTunes 用アトム、player.db の `mode='itunes'` と `imported_*` 列（データには触れません）。

## 確認
- 既に取り込み済みのライブラリ（`mode='itunes'` の行・`imported_*` の再生回数）が、そのまま開けて数値も変わらないこと: `tests/test_p2_import.py::test_a_library_that_was_imported_from_itunes_still_opens`。
- スクリーンショット（ダーク・日本語）: `docs/screenshots/fix-remove-itunes-import/before-empty-library.png` / `after-empty-library.png`。

## テスト
関係するテストだけ実行（結果はコミットメッセージ・報告に記載）。クラウド環境では、フォント・WAL に依存する既知の失敗が数件あります（この変更とは無関係）。
