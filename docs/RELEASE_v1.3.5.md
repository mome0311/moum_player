# moum player v1.3.5

OGG の曲を再生・取り込みできるようにした更新です(v1.3.4 からの変更です。v1.3.4 の内容は RELEASE_v1.3.4.md にあります)。

## 新機能
- OGG(Ogg Vorbis・Opus)の曲を再生・取り込みできるようになりました。拡張子 .ogg / .oga / .opus のファイルを取り込みます。ffmpeg は要りません。
- 取り込む種類は 設定 › ライブラリ › ファイル形式 で選べます。新しく使い始めたときは OGG もオンです。前の版から更新したときは、それまでのファイル形式の選び方を残すため、OGG がオフのことがあります。その場合は、使うときにオンにしてください。

## 書き出し
- moum deck と rekordbox は OGG を再生できないため、「moum deck USB」(用途が DJ 用 USB のとき)・「この PC の moum deck」・「rekordbox XML」には OGG の曲を含めません。
- Traktor は Ogg Vorbis を再生できるので、「Traktor NML」では Opus の曲だけを含めません。拡張子が .ogg でも、中身が Opus なら含めません。
- 含めなかった曲の数は、書き出しの画面の「曲」の下に出ます。
- 「moum deck USB」でも、用途が バックアップ・別の PC のときは、OGG の曲もコピーします。
