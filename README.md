# moum player

moum deck のライブラリ（`local_library.db`）を**読み取り専用**で開いて、曲・アルバム・アーティスト・プレイリストを
一覧し、再生する音楽プレイヤーです（Python 3.11+、PySide6）。

> **English:** moum player is a music player (PySide6, sounddevice + soundfile) that opens the moum deck library
> read-only and plays it with gapless playback, a play queue, shuffle / repeat, seek, volume and output-device
> selection. This is phase P1 (library view and playback). Design: `docs/P0_PROPOSAL.md`.

## 状態（P1）

- ライブラリ表示（曲 / アルバム / アーティスト / プレイリスト / キュー）、検索、並べ替え。
- 再生: ギャップレス（次曲を先読みして同じ出力ストリームに連結）、シャッフル、リピート（なし / 全曲 / 1曲）、
  シーク、音量、出力デバイス選択（名前＋ホスト API の組で保存）。出力デバイスのサンプルレートに合わせて再サンプリング。
  排他モード（WASAPI exclusive。開けないときは共有モードへ）、クロスフェード（同じアルバムの続きの曲は除く。等電力カーブ）、
  音量の均一化（ReplayGain → iTunNORM → deck の auto gain。audio/levelling.py）。
- 形式: aiff / wav / flac / mp3（libsndfile）。m4a / alac は ffmpeg で再生。ffmpeg は「player の専用コピー →
  moum deck の専用コピー（読むだけ）→ PATH」の順に探し、無ければ「再生不可」のお知らせから **Install ffmpeg**
  （または Settings › Library › ffmpeg › Install…）でアプリ内に入れられます（Windows）。
  ffmpeg は moum player に**同梱・再配布していません**。ユーザーの操作でのみ、gyan.dev が公開している GPL ビルドを
  HTTPS で取得し、別 URL の SHA-256 と照合し、`ffmpeg.exe` だけを `%APPDATA%\moum_player\ffmpeg\` に置きます
  （詳細は `THIRD_PARTY_NOTICE.md`）。
- ダーク / ライト、English / 日本語（説明文のみ日本語。moum deck と同じ方針）。
- メディアキー: SMTC（任意の winrt があれば）、だめなら RegisterHotKey。**実機では未確認**（下記）。
- 取り込み・CD・メタデータ編集は P2 以降。

## 起動

```
run_moum_player.bat
```

初回は `venv` を作って `requirements.txt` を入れます。手動なら:

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
set PYTHONPATH=src
venv\Scripts\python -m moum_player.main
```

## データの場所と安全性

| 何 | どこ |
|---|---|
| player の設定 | `%APPDATA%\moum_player\settings.json`（`MOUM_PLAYER_APP_DATA_DIR` で変更） |
| player のライブラリ（購入元・編集・再生位置） | `%APPDATA%\moum_player\player.db` |
| player が入れた ffmpeg | `%APPDATA%\moum_player\ffmpeg\ffmpeg.exe` |
| deck のライブラリ | `%APPDATA%\moum_deck\local_library.db`（`MOUM_DECK_APP_DATA_DIR` で変更。File > Choose library file... でも指定可） |

- deck の DB は `file:...?mode=ro` + `PRAGMA query_only=ON` で開き、短時間で読み切って閉じます。deck の `LibraryStore` は使いません
  （開くだけで `executescript` / `ALTER` が走るため）。書き込み、列追加、スキーマ変更はしません。deck の `settings.json` にも触れません。
- DB が無い、ロック中、壊れている場合でも落ちず、空の一覧とメッセージを出します。表示中にロックされた場合は前の一覧を保ちます。
- deck が DB を更新すると、数秒以内に player の一覧も更新されます（ファイルの更新時刻を見ます。deck 側の変更は不要）。

## テスト

```
venv\Scripts\python -m pytest
```

テストは `tmp_path` の合成 DB だけを使い、autouse フィクスチャで `MOUM_PLAYER_APP_DATA_DIR` と `MOUM_DECK_APP_DATA_DIR` を tmp に向け、
実際の `%APPDATA%\moum_deck` / `moum_player` を開こうとすると失敗させ、実オーディオデバイスを開こうとしても失敗させます。
2 万曲の速度は `pytest tests/test_perf_20k.py -s` で表示されます。

## 構成

```
src/moum_player/
  library/   deck_reader.py（読み取り専用リーダー） cache.py（メモリキャッシュ・検索・並べ替え） models.py
  audio/     engine.py（キュー＋ギャップレス） stream.py（デコード＋リサンプル） sources.py（soundfile / ffmpeg）
             resample.py queue.py output.py（出力の抽象化。SoundDeviceOutput / NullOutput） devices.py
  platform/  mediakeys.py（SMTC / RegisterHotKey） appid.py（Windows の AppUserModelID）  ← OS 依存はここだけ
  ui/        main_window.py models.py widgets.py theme.py i18n.py i18n_ja.py icons.py fonts/
tests/
```

## ライセンス

GPL-3.0-or-later（`LICENSE`）。第三者ソフトウェアは `THIRD_PARTY_NOTICE.md`（Inter Tight は SIL OFL 1.1）。

## 検証用サンドボックス(実際のライブラリを使わずに動作確認)

```
run_sandbox.bat          サンドボックスで起動(初回は自動で作成)
run_sandbox.bat reset    サンドボックスを作り直してから起動
```

`_dev/make_sandbox.py` が `_dev/sandbox/` に検証用の音源とデータ一式を作ります(Git 管理外)。設定・player.db・moum deck の DB・ライブラリフォルダーはすべてこの中を使い、`%APPDATA%` や実際の音楽フォルダーには触れません。

- `library/Music/` ライブラリフォルダー(複数ディスク `Disc 1/Disc 2`、コンピレーション、日本語タグ)
- `deck_data/` moum deck の DB(このフォルダーを読み込み元に登録。解析済み/未解析の曲、プレイリスト)
- `incoming/` 取り込み用(文字化けタグ、BPM/キーのタグ、重複、アーティスト名の表記揺れ、タグなし、MP3)
- `old_music/` 以前「その場のまま」追加された曲(ライブラリフォルダーの外)と、場所が変わったファイル
- `itunes/` iTunes の Library.xml
