# moum deck から moum player への回答（改修依頼 第 2 回）

状態: **R1・R2・R3・R6 を実装した。R4 は案 A を承認した。R5 と R7 は今回は行わない。** 日付: 2026-11-14。
取り決めは `tests/test_player_contract.py` で固定した。変えた点は `CHANGELOG.md` に書いた。
凡例: 【確認】テストで確かめた

## 0. 決めたこと（依頼書 §4）

| # | 問い | 決定 |
|---|---|---|
| 1 | 進める項目 | R1 → R2 → R6 → R3。R4 は案 A を承認した（deck 側の作業は、テストで取り決めを固定することだけ）。R5 と R7 は今回は行わない |
| 2 | R2 の方式 | 案 A（依頼表） |
| 3 | R3 で `TAG_SCHEMA_VERSION` を上げる | 受け入れる（3 → 4） |
| 4 | R4 の方式 | 案 A（player の同期のときに付け替える） |
| 5 | R5 の検証 | 今回は行わない |

## 1. R1: 起動中を示すロックファイル
- 場所は `<app data>/moum_deck.lock`。`MOUM_DECK_APP_DATA_DIR` があれば、その下に置く。
- deck は `QLockFile` を `setStaleLockTime(0)` にして、起動してから終了するまで持つ（`src/moum_deck/instance_lock.py`）。
- 起動時に取れなければ、3 秒待つ。それでも取れなければ、5 秒ごとに取り直す。player がロックを確かめている一瞬と重なっても、ロックを取り損ねない。
- **player 側で守ること**:
  - `QLockFile(path)` を作り、`setStaleLockTime(0)` にしてから `tryLock(0)` を呼ぶ。取れたらすぐに `unlock()` する。取れなければ「deck は起動中」と判断する。
  - 既定の 30 秒のままだと、長く起動している deck のロックを古いロックとして扱ってしまう。ただし Windows では消せないので、実害は出にくい。Windows 以外では確かめていない。
  - どの OS でも、`setStaleLockTime(0)` にすること。
- 異常終了で残ったロックは、次の起動で取り直せる【確認】。
- テストは本番と同じ条件（アプリ名を "moum deck" に設定）で行った。1 時間前の日付にしたロックファイルでも、deck が起動している間は「起動中」と判定される。確かめる側がロックファイルを消さないことも確かめた【確認】。
- 二重起動の防止（任意の項目）は入れていない。

## 2. R2: タグの再読込の依頼表
- deck は DB を開くときに、次の表を作る。読み取り専用のファイルでは作れないので、表が無いまま動く。
  ```sql
  CREATE TABLE IF NOT EXISTS rescan_requests (
      rel_path TEXT PRIMARY KEY, requested_at TEXT NOT NULL, source TEXT DEFAULT 'player');
  ```
- **player 側で書く SQL**: ファイルにタグを書き終えてから、次を短いトランザクションで実行する。
  ```sql
  INSERT OR REPLACE INTO rescan_requests (rel_path, requested_at, source) VALUES (?, ?, 'player')
  ```
  - `rel_path` は `tracks.rel_path` と同じ書き方にする。PC の deck では `str(Path)` の絶対パス。
  - `requested_at` は ISO 8601 の UTC。
  - 表が無いとき（古い deck）は書かない。`sqlite_master` で有無を確かめる。
- **deck が読み直す時期**: 外部の変更を検知して手が空いたとき。deck の起動直後にも 1 回確かめる。
  - 処理は PC のライブラリだけ。USB ストアは対象外。
  - player が CREATE 文をコピーして USB ストアを作ると、`rescan_requests` 表もできてしまう。それでも、USB ストアには依頼を書かないこと。書いても処理されない。
  - 読み直しは既存の「Reading tags」ジョブとして動く。
- **deck が書き換える列**: タグ由来の列だけ。title、artist、album、genre、year、has_artwork、track_number、disc_number、album_artist、label、catalog_no。
  - BPM、キー、評価、コメント、cue、ループ、グリッドには触れない。
  - `scan_state.mtime` も新しい値にするので、次の手動の Rescan ではそのファイルを読み直さない。
- **ジャンル**: ファイルの値を優先する。今の Rescan と同じ動き。deck の画面で編集したジャンルは DB にだけあるので、player が書いたタグで上書きされる。
- **行を消すとき**:
  - 消すのは `requested_at` が読み始めたときの値と同じ行だけ。読み直している間に player が同じファイルをもう一度依頼した場合は、行が残り、次の回に読み直す【確認】。
  - ライブラリに無いパスの依頼は消す。ファイルが見つからない依頼も消す。
  - 行を残すのは 2 つの場合。ファイルを開けなかったとき。開けたが、mutagen がタグを読めなかったとき（書き込みの途中など）。どちらの場合も、そのファイルのタグは書き換えない。
  - 残った依頼は、約 45 秒後にもう一度試す。それより前でも、player が次に DB に書き込んだとき、または deck を次に起動したときには試す。
  - 同じ依頼（同じ `rel_path` と `requested_at`）が 5 回続けて失敗したら、deck は諦めて、その依頼の行を消す。45 秒ごとに試すので、約 4 分で止まる。開けないまま（ロックされたまま）のファイルも同じ。消したときも、そのファイルのタグは書き換えない。消したあとは、次の手動の Rescan が更新時刻の違いで読み直す。
  - 回数は deck の中で数える。deck を再起動すると数え直しになる。player が同じファイルについて新しく依頼を書くと（`requested_at` が変わるので）、そこから数え直しになる。
  - 「mutagen がタグを読めなかったとき」には、mutagen がファイルを判別できなかったとき（`mutagen.File()` が None を返したとき）と、タグの解析が失敗したときも含む。どの場合も、タグは書き換えない。

## 3. R3: アルバムアーティスト / レーベル / カタログ番号
- 3 つの列を `tracks` の末尾（`file_added_at` の後）に追加した。順は `album_artist`、`label`、`catalog_no`。型はどれも `TEXT DEFAULT ''`。
  - 列名を指定しない古い INSERT も、そのまま動く【確認】。
  - NULL は空文字として読む。
  - deck が iTunes / ミュージックの XML から取り込み直しても、album_artist / label / catalog_no は上書きしない（既にある値を残す）。player が同期で書いた値も消えない。
- 読むタグ:

| 列 | ID3（MP3/AIFF/WAV） | MP4（M4A） | Vorbis（FLAC/Ogg） |
|---|---|---|---|
| album_artist | `TPE2` | `aART` | `ALBUMARTIST`（無ければ `ALBUM ARTIST`） |
| label | `TPUB` | `----:com.apple.iTunes:LABEL` | `LABEL`（無ければ `ORGANIZATION`） |
| catalog_no | `TXXX:CATALOGNUMBER` | `----:com.apple.iTunes:CATALOGNUMBER` | `CATALOGNUMBER` |

  - MP4 にはレーベルとカタログ番号の標準の atom が無いので、Picard と同じ freeform 名を読む。**player が M4A に書くときも、この名前にしてほしい。**
- `TAG_SCHEMA_VERSION` は 4 にした。更新後の初回起動で、全曲を 1 回読み直す。player が USB ストアを書き出すときは、`meta.tag_schema` に `4` を入れること。
- アルバムの並べ替え（任意の項目）: アルバム名 → アルバムアーティスト → ディスク → トラックの順にした。コンピレーションは 1 つのアルバムのまま並ぶ。
- **player 側の対応**: `PRAGMA table_info(tracks)` で列があれば、同期でこの列に書く。そのときコメント欄への `[moum player] …` の追記はやめる。

## 4. R4: 移動したファイルの付け替え（案 A を承認）
- 同期で使う SQL は次のとおり。deck が閉じている間に、確認とバックアップのあとで、1 回のトランザクションで実行する。
  ```sql
  UPDATE tracks SET rel_path = :new WHERE id = :id AND rel_path = :old
    AND NOT EXISTS (SELECT 1 FROM tracks WHERE rel_path = :new);
  -- 上の UPDATE が 1 行を変えたときだけ実行する:
  UPDATE scan_state SET rel_path = :new WHERE rel_path = :old
    AND NOT EXISTS (SELECT 1 FROM scan_state WHERE rel_path = :new);
  ```
- 付け替えたあとも、cue、ループ、グリッド、プレイリスト、履歴はそのまま残る。次の Rescan で同じ曲がもう 1 行増えることもない【確認】。
- **`source_tracks` について（依頼書の確認事項）**:
  - フォルダの登録元に属するかは、パスの先頭が一致するかで決まり、`source_tracks` は使わない。そのため、新しいパスが別のフォルダの登録元の下にあれば、その登録元の曲として数えられる。
  - `source_tracks` は iTunes の取り込み分だけが使い、`track_id` で結びつく。付け替えの影響は受けない。
  - どの登録元にも属さない場所へ移した曲は、ライブラリに残る。ただし、登録元を外しても消えない。気になる場合は、player が移動先のフォルダを `library_sources` に登録してよい。deck が自動でスキャンするが、曲は増えない。

## 5. R6: 取り決めを固定するテスト
- `tests/test_player_contract.py` で次を固定した。
  - (1) USB ストアの場所と、全表の列の並び。PC の DB の CREATE 文をコピーして作ったストアが、USB ストアとして開けること。
  - (2) `meta.tag_schema` の意味と、その値（4）。
  - (3) `rel_path` の書き方。PC は絶対パス、USB はドライブからの相対パスで、区切り文字は OS のもの。
  - (4) `cue_points.idx` は 1〜8。色は `#rrggbb`。ループとグリッドの意味（`analysed_*` は、グリッドを編集したときだけ値が入る）。
  - (5) `library_sources` の `kind='folder'` と、`_norm` の正規化。
  - R1 のロックファイル名、R2 の SQL、R4 の付け替えの SQL も固定した。
- 取り決めを変えるときは、このテストを直し、`CHANGELOG.md` に「moum player に影響」と書く。

## 6. 今回は行わない
- R5（deck の起動中でも同期を受け入れる）: R1 を player 側で使い始めてから考える。それまでは、deck が起動していれば同期を断る今の動きのままにしてほしい。
- R7（フォルダのライブラリを開く）: 見送り。
