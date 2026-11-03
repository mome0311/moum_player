# moum player P0 提案書（調査と方式の提案）

状態: **承認待ち（実装は未着手）**。出典の詳細は調査報告（deck コード調査／CD・ライセンス調査）による。
凡例: 【確認】=コードまたは出典で確認 / 【推測】=判断 / 【未確認】

## 1. 決定済み
- 取り込みの既定形式: **AIFF**（FLAC / WAV / MP3 / AAC は選択可）。

## 2. moum deck 調査で分かった、依頼書の前提とのずれ
1. **WAL は使われていない**【確認】。`sqlite3.connect(timeout=5.0)` のみ、journal は既定の DELETE モード（db.py:228）。
2. **「新しい版を見つけた側が書き込みを控える」仕組みは弱い**【確認】。`newer_schema` を立てて UI 警告を出すだけで、書き込み・ALTER は止まらない（db.py:241、tests/test_robust_library_open.py:138）。
3. **deck は外部の変更を検知しない**【確認】。曲一覧のメモリキャッシュ（db.py:387）は自分の書き込みでしか更新されず、ファイル監視もない。player が曲を足しても、動いている deck には現れない。
4. **ロック中は deck がメモリ DB に落ちる**【確認】。保存されない状態になる。player が長い読み取りや排他ロックを持つと誘発する。
5. **ソースの削除で曲が CASCADE 削除される**【確認】（sources.py:117）。`library_sources` に登録しない player の曲は、deck の整理操作で巻き込まれる恐れがある。
6. `settings.json` は deck が既知キーだけを全上書きする【推測。config.py:344 付近は未精読】。player は自前の設定ファイルを持つ。
7. `LibraryStore` は開くだけで `executescript(SCHEMA)` や ALTER を実行する。読み取り専用で使うには専用のリーダーが要る。
8. pyproject.toml がなく、`audio.decode` と `library` が相互依存している。方式 B（共有パッケージ）は deck の大改修になる。
9. deck の再生エンジンは DJ 用（デッキ＋ミキサー）で、ギャップレス機能がない。デコードは **44.1kHz 固定**にリサンプルする。

## 3. 連携方式の比較

| | A. 共有 SQLite | B. 共有パッケージ | C. フォルダのみ共有 |
|---|---|---|---|
| 優先1 自動で現れる | deck 改修後に可 | 同左（A 併用） | 手動スキャンのみ |
| 優先2〜3 プレイリスト・履歴 | 可 | 同左 | 不可 |
| 優先5 BPM/キー/cue 読み取り | 可（ro 接続） | 同左 | 不可 |
| deck への変更 | 必要（下記） | 非常に大きい | なし |
| 既存データを壊す危険 | 管理すれば低い | 大きな改修リスク | ほぼなし |

### 推奨: 段階的な A（C から開始）
- **P1**: DB を `mode=ro` ＋ `PRAGMA query_only=ON` で開く薄い読み取り専用リーダー。deck に変更なし。短時間で fetchall して閉じる。
- **P2**: 当面は取り込み先フォルダを deck の `library_sources` に出す（deck を変えずに済む形は C。deck がスキャンすれば現れる）。
- **P2〜P4 で書き込み連携に進む前に、deck 側の最小改修を承認してもらう**:
  1. `local_library.db` のみ WAL ＋ `busy_timeout`（USB ストアは対象外）。
  2. 外部変更の検知（`PRAGMA data_version` のポーリング）→ キャッシュ破棄・UI 更新。
  3. `newer_schema` 時は書き込まない（または ro で開く）。
  4. `play_history.source`、`playlists.updated_at` の追加。
  5. player が取り込んだ曲を `library_sources` に必ず登録する取り決め（削除の巻き込み防止）。
- player は列追加をしない。パスは `str(Path(p))` で deck と同じ表記に揃える。
- B は、player が成熟した後に deck の pyproject 化と同時に再検討する。

## 4. 作りの構成（案）
- **別リポジトリ**（moum_player、本フォルダ）。deck の `i18n.py`・`theme.py`・`artwork.py`・`itunes_import.py`・`decode.py` の一部はコピーして始め、共通化は B の時点で行う。
- OS 依存コードは `platform/` に分離。
- 環境変数 `MOUM_PLAYER_APP_DATA_DIR` を新設。deck の DB の場所は別設定（`MOUM_DECK_APP_DATA_DIR` と同名の考え方）。テストは autouse で両方を tmp に向ける。
- player のアクセント色は deck の S2 オレンジ／DDJ 青と変える。面・文字の配色トークン、Inter Tight、CJK フォールバックは共通。アイコン・AppUserModelID は別にする。

## 5. 再生エンジン
- 推奨: **sounddevice ＋ soundfile の自前パイプライン**。次曲を先読みデコードして同一ストリームで連結し、ギャップレスにする。
- AIFF/WAV/FLAC は soundfile で直接読める。m4a・ALAC は ffmpeg 経由（任意）。mp3 のギャップレスは保証しない【未確認: libsndfile のエンコーダ遅延の扱い】。
- 出力サンプルレートはデバイスに合わせる（deck の 44.1k 固定は使わない）。ストリーミング読み（長尺対応）、シークは新規実装。
- 流用候補: `decode.SUPPORTED_EXTENSIONS`、`engine.resolve_device`（名前とホスト API の組）、`auto_buffer.py`。
- メディアキー: SMTC（pywinrt）を試し、だめなら `RegisterHotKey`【未確認: 非パッケージアプリで SMTC が動くか】。

## 6. CD の取り込み
- 推奨: **cyanrip を別プロセスで呼ぶ**（LGPL-2.1。libcdio-paranoia によるエラー回復、AccurateRip 検証、Windows 向けビルドあり）。pycdio・libcdio の直リンクは GPL とメンテ状況から避ける。
- 流れ: cyanrip で WAV として取り込み → soundfile で AIFF に変換 → mutagen で ID3 タグとジャケット（APIC）を書き込む。cyanrip が AIFF を直接出力できるか【未確認】。出力ログのパースは実機で検証が必要。
- 【未確認】cyanrip の最新リリースと Windows ビルドの依存 DLL、AccurateRip の利用規約、実 CD での動作。
- AIFF は無圧縮でおよそ 600〜700MB/枚。deck の `tags.py` が AIFF のタグ（ID3）を読めるかは P2 で確認する。

## 7. メタデータ
- 推奨: **MusicBrainz**（Disc ID 検索、複数候補、Cover Art Archive）。User-Agent に名前・版・連絡先、1 リクエスト/秒、結果をキャッシュ。非商用は無料、商用配布は MetaBrainz への確認が必要。
- 候補外: GnuDB（メールアドレス提出方針に変更）。Discogs・iTunes は Disc ID 検索がなく、規約も未確認。

## 8. ライセンスと配布
- **mutagen は GPL-2.0 以降**【知識】。import するとアプリ全体が GPL になる可能性が高い。→ 決定事項 D3。
- ffmpeg: ユーザーが別途取得する方式（deck と同じ。チェックサム検証、HTTPS 限定、サイズ上限、展開の限定）。AIFF が既定なので、ffmpeg は m4a・MP3・AAC・FLAC を使うときだけ必要。なお deck と同様、チェックサムは同じ配布元から取るため破損検知にとどまる。
- cyanrip: 同梱するなら LGPL の義務（ライセンス表示、ソース入手先）。または別途取得。依存する libcdio-paranoia は GPL なのでビルド内容の確認が要る。
- 【未確認】ffmpeg 公式のライセンスページ（取得失敗）。配布前に再確認する。法的助言ではない。

## 9. 性能
2 万曲規模。deck と同様にメモリ上に一覧をキャッシュし、検索は索引（title/artist/album）＋メモリ内フィルタ。P1 で 2 万曲の合成 DB で測定する。

## 10. あなたに決めてもらうこと
- D1. 連携方式: 推奨の「段階的 A」でよいか。deck への最小改修（§3 の 1〜5）を、P2 の前に別途承認してもらう形でよいか。
- D2. リポジトリ: 別リポジトリ（推奨）か、deck 内か。共通部品の切り出しは P4 以降に先送りでよいか。
- D3. ライセンス: アプリを GPL で公開する（mutagen をそのまま使う、推奨）か、非公開・商用にして mutagen を置き換えるか。
- D4. 保存先の既定のフォルダ規則: `アーティスト/アルバム/01 曲名.aiff` でよいか。
- D5. メタデータ: MusicBrainz でよいか。商用配布の予定はあるか。
- D6. 配布: 当面は deck と同じ（venv ＋起動 bat、ffmpeg・cyanrip は別途取得）でよいか。インストーラーは後回しでよいか。
