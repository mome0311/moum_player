"""Japanese strings, keyed by the exact English text. Everything the user reads is Japanese when the language is
日本語 (menus, buttons, headings, column headers, tab names, option names, messages); only proper nouns and
format names stay as they are (see i18n.SAME). The English UI names that descriptions refer to are the Japanese
names here (「設定 › ライブラリ」, 「フォルダー構成」, 「キャンセル」 ...)."""

JA = {
    "Search title, artist or album": "曲名・アーティスト・アルバムで検索",
    "Reverse the sort order.": "並べ替えの順序を逆にします。",
    "Sort the Songs list by this column.": "曲の一覧をこの列で並べ替えます。",
    "Shuffle: play the queue in random order.": "シャッフル: キューをランダムな順番で再生します。",
    "Repeat: off, all tracks, or the current track.": "リピート: なし、全曲、または現在の曲。",
    "Choose where the sound goes.": "音の出力先を選びます。",
    "This format needs ffmpeg, which was not found, so it cannot be played.":
        "この形式の再生には ffmpeg が必要ですが、見つからないため再生できません。",
    "No library found. Run moum deck once to create it, or pick its library file in the File menu.":
        "ライブラリが見つかりません。moum deck を一度起動して作成するか、ファイルメニューでライブラリのファイルを選んでください。",
    "The moum deck library is busy right now. It will refresh when it is free.":
        "moum deck のライブラリは現在使用中です。空き次第、自動的に更新します。",
    "The library could not be read: {detail}": "ライブラリを読み込めませんでした: {detail}",
    "The library is empty. Add music folders in moum deck.":
        "ライブラリは空です。moum deck で音楽フォルダーを追加してください。",
    "Nothing is playing": "再生中の曲はありません",
    "Loaded {n} tracks": "{n}曲を読み込みました",
    "Queued {n} tracks": "{n}曲をキューに追加しました",
    'Cannot play "{title}": the file is missing or unreadable.':
        "「{title}」を再生できません: ファイルが見つからないか、読み取れません。",
    'Cannot play "{title}": this format needs ffmpeg, which was not found.':
        "「{title}」を再生できません: この形式には ffmpeg が必要ですが、見つかりません。",
    "Cannot open the audio output: {detail}": "オーディオ出力を開けません: {detail}",
    "The selected output device is not available, so the system default is used.":
        "選択した出力デバイスが使えないため、システムの既定のデバイスを使います。",
    # U1 (texts from the mock-up's TX table where it has them)
    "Search songs, artists, albums, key": "曲・アーティスト・アルバム・キーで検索",
    "Add a folder or import from moum deck to start listening.":
        "フォルダーを追加するか、moum deck から取り込むと再生できます。",
    "Check the spelling, or search by artist, album or key.":
        "綴りを確かめるか、アーティスト・アルバム・キーで検索してください。",
    "The queue is empty. Right-click a song and choose Play next or Add to queue.":
        "キューは空です。曲を右クリックして 「次に再生」か「キューに追加」を選んでください。",
    "Nothing added yet. Right-click a song and choose Play next or Add to queue.":
        "追加した曲はありません。曲を右クリックして「次に再生」か「キューに追加」を選べます。",
    "Then playing": "このあと再生",
    "moum deck database not found. BPM and key shown fainter are moum player's provisional values until moum deck has analysed your library.":
        "moum deck のデータベースが見つかりません。moum deck で解析されるまで、薄く表示している BPM とキーは moum player の仮の値です。",
    "moum deck is using its database right now. BPM and Key will refresh when it is free.":
        "moum deck がデータベースを使用中です。空き次第 BPM とキーを更新します。",
    "BPM and Key come from moum deck. Read-only.": "BPM とキーは moum deck の解析値です（読み取り専用）。",
    "Not found. Provisional BPM and key shown.": "見つかりません。BPM とキーは仮の値を表示しています。",
    "(provisional)": "（仮）",
    "Where moum player keeps your songs. Every imported song is copied here.":
        "moum player が曲を保存しておく場所です。取り込んだ曲はすべてここにコピーされます。",
    "How songs are named inside the library folder, e.g. Artist / Album / 01 Title.flac.":
        "ライブラリフォルダーの中での曲の並べ方です。例: アーティスト / アルバム / 01 曲名.flac",
    "Pick a folder or files to import from (or drop them on the window). They are copied into the library folder; the originals stay where they are.":
        "取り込み元のフォルダーやファイルを選びます(ウィンドウへのドロップでも可)。ライブラリフォルダーにコピーされ、元のファイルはそのまま残ります。",
    "Import the songs of an iTunes or Music library export (Library.xml). They are copied into the library folder. The XML file is only read.":
        "iTunes / ミュージックの書き出し(Library.xml)から曲を取り込みます。曲はライブラリフォルダーにコピーされます。XML ファイルは読むだけです。",
    "Added before imported songs were copied into the library folder. They are played from where they are. Removing a folder takes its songs out of moum player; the files are not deleted.":
        "取り込み時にコピーする方式になる前に追加した曲です。元の場所から再生しています。フォルダーを外すと moum player から曲が外れます(ファイルは削除しません)。",
    "Folders moum deck scans, for reference. Manage them in moum deck.":
        "moum deck が読み込んでいるフォルダーです(参考表示)。管理は moum deck で行ってください。",
    "Library folder and imports": "ライブラリフォルダーと取り込み",
    "Songs are copied here, organised by artist and album. The original files are not changed. {path}":
        "ここにコピーし、アーティスト・アルバムごとに整理して保存します。元のファイルは変更しません。{path}",
    "Imported songs are copied here, organised by artist and album: {path}":
        "取り込んだ曲をここにコピーし、アーティスト・アルバムごとに整理して保存します: {path}",
    "In use by moum deck. Showing last values.": "moum deck が使用中です。前回の値を表示しています。",
    "The moum deck database could not be read: {detail}": "moum deck のデータベースを読み込めませんでした: {detail}",
    "“{name}” can’t be played. ffmpeg is needed for {ext} files.":
        "「{name}」を再生できません。{ext} の再生には ffmpeg が必要です。",
    "“{name}” can’t be played. The file is missing or unreadable.":
        "「{name}」を再生できません。ファイルが見つからないか、読み取れません。",
    "The folder could not be opened: {path}": "フォルダーを開けませんでした: {path}",
    "Not available yet: this comes in a later stage of moum player.":
        "まだ使えません。moum player の今後の段階で対応します。",
    "Not available yet: moum player reads its library from moum deck for now.":
        "まだ使えません。現在の moum player は moum deck のライブラリを読み込んで使います。",
    "Purchase sources come with the moum player library (next stage).":
        "購入元は moum player 独自のライブラリ（次の段階）で扱います。",
    # U2: player library (player.db), Edit properties, Remove from library, toasts
    "Songs bought from {source}. Set the source in Edit properties.":
        "{source} で購入した曲です。購入元は「プロパティを編集」で設定します。",
    "Use the cover from the files again.": "ファイルのジャケットに戻します。",
    "From moum deck analysis. Change it in moum deck.": "moum deck の解析値です。変更は moum deck で行います。",
    "Off: only the moum player library changes. On: the tags inside the music files are rewritten too "
    "(remembered in Settings).":
        "オフ: moum player のライブラリだけを変更します。オン: 音楽ファイルのタグも書き換えます（この選択は設定に記憶されます）。",
    "Saved to the moum player library. moum deck is not changed.":
        "moum player のライブラリに保存します。moum deck は変更しません。",
    "The tags inside the music files are rewritten. This cannot be undone in moum player. "
    "The moum deck database is not changed.":
        "音楽ファイルの中のタグを書き換えます。moum player では元に戻せません。moum deck のデータベースは変更しません。",
    "{n} file(s) of this selection cannot get tags (format not supported); only the moum player library "
    "changes for them.":
        "{n}個のファイルは形式が対応していないためタグを書き込めません。これらは moum player のライブラリだけを変更します。",
    "The moum player library file was damaged, so a new one was started. The old file was kept as {name}.":
        "moum player のライブラリのファイルが壊れていたため、新しく作り直しました。元のファイルは {name} として残しています。",
    "The moum player library was saved by a newer moum player. It is shown, but changes cannot be saved.":
        "moum player のライブラリは新しい版の moum player で保存されています。表示はしますが、変更は保存できません。",
    "The moum player library could not be opened ({why}). Changes are kept until you quit only.":
        "moum player のライブラリを開けませんでした（{why}）。変更は終了するまでの間だけ保たれます。",
    "Select one song to edit its properties.": "プロパティを編集するには曲を 1曲だけ選んでください。",
    "The moum player library was saved by a newer moum player. Changes cannot be saved.":
        "moum player のライブラリは新しい版の moum player で保存されています。変更は保存できません。",
    "This file is not an image moum player can read (JPEG or PNG).":
        "このファイルは moum player が読める画像（JPEG または PNG）ではありません。",
    "The changes could not be saved: {detail}": "変更を保存できませんでした: {detail}",
    "Saved to the moum player library, but the tags could not be written: {detail}":
        "moum player のライブラリには保存しましたが、タグを書き込めませんでした: {detail}",
    "Saved to the moum player library. Stopped: {i} of {n} files have the new tags, the rest were not changed.":
        "moum player のライブラリには保存しました。中止したため、新しいタグになったのは{n}個中{i}個のファイルで、残りは変えていません。",
    "Saved to the moum player library. The tags were not written because another task is running: use Edit › Write tags to files… later (these songs are listed first there).":
        "moum player のライブラリには保存しました。ほかの作業が実行中のため、タグは書き込んでいません。あとで 編集 › タグをファイルに書き込む… を使ってください（書けなかった曲はその一覧の先頭に並びます）。",
    "Saved to the moum player library, but the tags of {n} file(s) could not be written.":
        "moum player のライブラリには保存しましたが、{n}個のファイルにタグを書き込めませんでした。",
    "Saved. The tags of {n} file were written.": "保存しました。{n}個のファイルにタグを書き込みました。",
    "Saved. The tags of {n} files were written.": "保存しました。{n}個のファイルにタグを書き込みました。",
    # ---- clean-up: Find duplicates / Find missing files (ui/dupes_relink*.py) ----
    "No duplicates were found.": "重複している曲は見つかりませんでした。",
    "Hid {n} duplicate. {b} file went to the Recycle Bin (restore it from there).":
        "重複した {n}曲を非表示にしました。{b}個のファイルをごみ箱に移しました（ごみ箱から元に戻せます）。",
    "Hid {n} duplicates. {b} files went to the Recycle Bin (restore them from there).":
        "重複した {n}曲を非表示にしました。{b}個のファイルをごみ箱に移しました（ごみ箱から元に戻せます）。",
    "Hid {n} duplicate from the library. The file and moum deck are not changed.":
        "重複した {n}曲をライブラリで非表示にしました。ファイルと moum deck は変更していません。",
    "Hid {n} duplicates from the library. The files and moum deck are not changed.":
        "重複した {n}曲をライブラリで非表示にしました。ファイルと moum deck は変更していません。",
    "{n} file(s) could not be moved to the Recycle Bin.": "{n}個のファイルはごみ箱に移せませんでした。",
    "{n} file(s) are on a drive without a Recycle Bin, so they were only hidden and not deleted.":
        "{n}個のファイルはごみ箱のないドライブにあるため、非表示にしただけで削除していません。",
    "{n} file(s) are also used by a song you kept, so they were only hidden and not deleted.":
        "{n}個のファイルは残した曲も使っているため、非表示にしただけで削除していません。",
    "Files on a drive without a Recycle Bin (network drives, many USB drives) and files a kept song also uses are "
    "only hidden, never deleted.":
        "ごみ箱のないドライブ（ネットワークドライブや多くの USB ドライブ）にあるファイルと、残した曲も使っている"
        "ファイルは、非表示にするだけで削除しません。",
    "No missing files: every song added to moum player is where it should be.":
        "見つからないファイルはありません。moum player に追加した曲はすべて元の場所にあります。",
    "Found {n} of the missing files.": "見つからなかったファイルのうち {n}個が見つかりました。",
    "That file is already another song of the library.": "そのファイルは、すでにライブラリの別の曲として登録されています。",
    "Relinked {n} song. Its edits, added date and play count are kept.":
        "{n}曲の場所を付け直しました。編集内容・追加日・再生回数はそのままです。",
    "Relinked {n} songs. Their edits, added dates and play counts are kept.":
        "{n}曲の場所を付け直しました。編集内容・追加日・再生回数はそのままです。",
    "Ticked: hidden from the library. Unticked: kept.": "チェックあり：ライブラリで非表示にします。チェックなし：残します。",
    "Songs that are in the library more than once: the same file in two places, or the same song (artist, title "
    "and length) as another file. In each group the ticked songs are hidden; the one suggested to keep is unticked "
    "(one moum deck knows, the better format, the bigger file).":
        "ライブラリに複数入っている曲です。同じファイルが別の場所にある場合と、同じ曲（アーティスト・タイトル・長さ）が"
        "別のファイルとしてある場合があります。各グループでチェックした曲を非表示にします。残す候補（moum deck が"
        "知っている曲、より良い形式、より大きいファイル）はチェックを外してあります。",
    "Hiding only changes the moum player library (Undo in the message). The files and moum deck are not changed.":
        "非表示にするのは moum player のライブラリだけです（メッセージの「元に戻す」で戻せます）。ファイルと moum deck は"
        "変更しません。",
    "Same file": "同じファイル",
    "Same song, different file": "同じ曲・別のファイル",
    "Also move the hidden songs' files to the Recycle Bin": "非表示にした曲のファイルをごみ箱にも移す",
    "Only files of songs added to moum player. Files moum deck knows are never deleted.":
        "moum player に追加した曲のファイルだけが対象です。moum deck が知っているファイルは削除しません。",
    "Was: {path}": "元の場所: {path}",
    "Found: {path}": "見つかった場所: {path}",
    "Not found yet.": "まだ見つかっていません。",
    "These songs' files are not where moum player has them. Search a folder (a moved music folder, another drive) "
    "or locate a file yourself: a file with the same name (or the same size) is suggested. Relink keeps the song's "
    "edits, added date and play count.":
        "これらの曲のファイルが、moum player の記録している場所にありません。フォルダーを検索する（移動した音楽"
        "フォルダーや別のドライブなど）か、ファイルを自分で指定してください。同じ名前（または同じサイズ）のファイルを"
        "候補として表示します。場所を付け直しても、編集内容・追加日・再生回数はそのままです。",
    "Only the moum player library is changed. Files are not moved, and moum deck is not changed.":
        "変更するのは moum player のライブラリだけです。ファイルは移動せず、moum deck も変更しません。",
    "Find songs that are in the library more than once, and hide the extra copies.":
        "ライブラリに複数入っている曲を探し、余分なものを非表示にします。",
    "Find the new place of songs whose file was moved or renamed, and relink them.":
        "移動や名前の変更で見つからなくなった曲のファイルを探し、場所を付け直します。",
    "Removed {n} song from the library. The file and moum deck are not changed.":
        "{n}曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    "Removed {n} songs from the library. The files and moum deck are not changed.":
        "{n}曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    # short messages (kept in _SHORT_MESSAGES)
    "No tracks": "曲がありません",
    # U3: Settings, Export library (shell), ffmpeg install, notices
    "Language, look and startup": "言語・表示・起動",
    "Changes apply at once.": "変更はすぐに反映されます。",
    "Works out a provisional BPM for songs that have none, in the background. Shown fainter; moum deck's "
    "analysis is never replaced.":
        "BPM のない曲の仮の BPM をバックグラウンドで推定します。薄く表示され、moum deck の解析結果は置き換えません。",
    "Music folders and file types": "音楽フォルダーとファイル形式",
    "Link to the deck library": "deck ライブラリとの連携",
    "Output and playback behaviour": "出力と再生の動作",
    "Defaults for Export library": "ライブラリ書き出しの既定値",
    "Keyboard": "キーボード",
    "The language of the menus, labels and messages.": "メニュー・ラベル・メッセージの言語です。",
    "Also Ctrl + / Ctrl − / Ctrl 0.": "Ctrl + / Ctrl − / Ctrl 0 でも変更できます。",
    "Start moum player when you sign in to Windows.": "Windows へのサインイン時に起動します。",
    "While the library and the moum deck database load.": "ライブラリと moum deck のデータベースを読み込む間に表示します。",
    "Keep playing in the tray, or quit moum player.": "トレイで再生を続けるか、終了するかを選びます。",
    "moum player reads the songs moum deck knows for now. Folders of your library:":
        "現在の moum player は moum deck が把握している曲を読み込みます。ライブラリのフォルダー:",
    "Add new files automatically when they appear.": "新しいファイルを自動で追加します。",
    "Last read from moum deck {when} · {n} files.": "moum deck からの最終読み込み {when} · {n}ファイル。",
    "From moum deck analysis. Editing happens in moum deck.": "moum deck の解析値を表示します。編集は moum deck で行います。",
    "Listed under PLAYLISTS · FROM DECK. Read-only.": "サイドバーの「プレイリスト · DECK から」に表示します（読み取り専用）。",
    "Pick up new analysis and playlists automatically.": "新しい解析値とプレイリストを自動で取り込みます。",
    "Bypass the Windows mixer. Bit-perfect only at full volume with levelling and crossfade off. Other apps are muted. Needs a WASAPI device; when it cannot be opened, shared mode is used.":
        "Windows のミキサーを通さず出力します。ビットパーフェクトになるのは、音量が最大で、音量の均一化とクロスフェードがオフのときだけです。他のアプリの音は出なくなります。WASAPI のデバイスが必要で、開けないときは共有モードで再生します。",
    "The chosen output has no WASAPI device, so shared mode is used. Pick a WASAPI device.":
        "選んだ出力には WASAPI のデバイスがないため、共有モードで再生しています。WASAPI のデバイスを選んでください。",
    "Could not be opened exclusively on {device}; shared mode is in use.":
        "{device} を排他モードで開けなかったため、共有モードで再生しています。",
    "Exclusive mode is available on Windows only.": "排他モードは Windows でのみ使えます。",
    "Exclusive mode could not be opened, so playback continues in shared mode.":
        "排他モードで開けなかったため、共有モードで再生しています。",
    "No silence between tracks on the same album.": "同じアルバムの曲間を無音なしでつなぎます。",
    "Overlaps songs that are not consecutive tracks of one album; those stay gapless. Next and Previous cut at once.":
        "同じアルバムの続きの曲どうし以外で、曲の終わりと次の曲の始まりを重ねます。同じアルバムの続きの曲はギャップレスのままです。「次へ」「前へ」はすぐに切り替わります。",
    "Evens out loudness with ReplayGain tags, or moum deck auto gain when present. Applies at once; the gain is in the tooltip of the playing song.":
        "ReplayGain タグ、または moum deck の Auto gain があればそれで、曲どうしの音量をそろえます。すぐに反映され、かかっているゲインは再生中の曲のツールチップで確かめられます。",
    "Volume levelling: no gain data for this song, so it plays as it is.":
        "音量の均一化: この曲にはゲインの情報がないため、そのまま再生しています。",
    "Volume levelling: {db} dB ({source})": "音量の均一化: {db} dB（{source}）",
    "track gain": "トラックゲイン", "album gain": "アルバムゲイン", "iTunes Sound Check": "iTunes のサウンドチェック",
    "moum deck auto gain": "moum deck の Auto gain",
    "Lowered so the loudest peak does not clip.": "最も大きいピークが歪まないよう、ゲインを下げています。",
    "A soft limiter guards against clipping.": "歪みを防ぐため、ソフトリミッターを使っています。",
    "Reopen with the same song, position and queue.": "前回の曲・位置・キューから再開します。",
    "USB and external drives only.": "USB と外付けドライブのみ。",
    "Export to a USB drive or folder, to this PC's moum deck, rekordbox or Traktor.": "USB ドライブやフォルダー、この PC の moum deck、rekordbox、Traktor へ書き出します。",
    "Once a day.": "1日 1回確認します。",
    "You are using version {v}.": "バージョン {v} を使っています。",
    "You are using version {v}. New versions are published on GitHub.":
        "バージョン {v} を使っています。新しいバージョンは GitHub で公開しています。",
    "Open GitHub": "GitHub を開く",
    "moum player is free software under the GNU GPL, version 3 or later.":
        "moum player は GNU GPL バージョン 3 以降のフリーソフトウェアです。",
    "Not available yet: the tray icon comes in a later stage of moum player.":
        "まだ使えません。トレイ常駐は moum player の今後の段階で対応します。",
    "moum player does not go online yet. Checking for updates comes in a later version.":
        "moum player はまだインターネットに接続しません。更新の確認は今後の版で対応します。",
    "moum player plays these types. Choosing types comes in a later stage.":
        "moum player はこれらの形式を再生します。形式の選択は今後の段階で対応します。",
    "Turned off in Settings › moum deck › Show BPM and key.": "設定 › moum deck › BPM とキーを表示 でオフになっています。",
    "Not found. Needed to play M4A and ALAC files.": "見つかりません。M4A と ALAC の再生に必要です。",
    "Installed for moum player. M4A and ALAC files can be played.": "moum player 用にインストール済みです。M4A と ALAC を再生できます。",
    "Installed for moum player (version {version}). M4A and ALAC files can be played.":
        "moum player 用にインストール済みです（バージョン {version}）。M4A と ALAC を再生できます。",
    "Using the copy moum deck installed. M4A and ALAC files can be played.":
        "moum deck がインストールしたものを使っています。M4A と ALAC を再生できます。",
    "Found at {path}. M4A and ALAC files can be played.": "{path} にあります。M4A と ALAC を再生できます。",
    "Automatic installation is only available on Windows. Install ffmpeg from ffmpeg.org, then choose Locate….":
        "自動インストールは Windows でのみ使えます。ffmpeg.org から ffmpeg を入れ、「場所を指定…」で選んでください。",
    "Automatic installation is only available on Windows. Install ffmpeg from ffmpeg.org, then choose Locate… in "
    "Settings › Convert.":
        "自動インストールは Windows でのみ使えます。ffmpeg.org から ffmpeg を入れ、設定 › 変換の「場所を指定…」で選んでください。",
    "moum player needs ffmpeg to play M4A and ALAC files. It is downloaded once and kept for moum player.":
        "M4A と ALAC の再生には ffmpeg が必要です。一度だけダウンロードし、moum player 用に保存します。",
    "About {mb} MB to download. Only ffmpeg.exe is kept.": "ダウンロードは約 {mb} MB です。残すのは ffmpeg.exe だけです。",
    "ffmpeg is free software under the GNU GPL. You download it from its publisher; moum player does not include it.":
        "ffmpeg は GNU GPL のフリーソフトウェアです。配布元からあなたがダウンロードします（moum player には同梱していません）。",
    "The download is checked against the checksum its publisher posts and the one on its GitHub mirror, and tried once, "
    "before it is used.":
        "ダウンロードしたファイルは、配布元と、その GitHub のミラーが公開しているチェックサムの両方と照合し、試しに起動してから使います。",
    "You can keep listening while ffmpeg downloads.": "ダウンロード中も再生を続けられます。",
    "Saved to {path}.": "{path} に保存しました。",
    "The download was cancelled. Nothing was installed.": "ダウンロードを取り消しました。何もインストールしていません。",
    "ffmpeg could not be installed: {why}": "ffmpeg をインストールできませんでした: {why}",
    "Nothing was installed. You can try again, or install ffmpeg yourself and choose Locate… in Settings › Convert.":
        "何もインストールしていません。もう一度試すか、ffmpeg を自分で入れて 設定 › 変換の「場所を指定…」で選んでください。",
    "refusing a non-HTTPS download": "HTTPS 以外のダウンロードは行いません",
    "the download is larger than expected": "ダウンロードが想定より大きいため中止しました",
    "the published checksum could not be read": "公開されているチェックサムを読み取れませんでした",
    "the download does not match its published checksum": "ダウンロードしたファイルが公開チェックサムと一致しません",
    "Songs of the iTunes library on another computer: {n}": "ネットワーク上の別の PC にある iTunes ライブラリの曲: {n}",
    "Include them": "含める",
    "Include songs on other computers": "別の PC にある曲を含める",
    "Songs on other computers": "別の PC にある曲",
    "{n:,} song of this library is on another computer in the network. moum player has not opened that location: "
    "opening it sends your Windows sign-in to that computer. Include it only if you know the computer.":
        "このライブラリの {n:,} 曲は、ネットワーク上の別の PC にあります。開くとその PC に Windows のサインイン情報が送られるため、"
        "moum player はまだ開いていません。知っている PC の場合だけ含めてください。",
    "{n:,} songs of this library are on another computer in the network. moum player has not opened that location: "
    "opening it sends your Windows sign-in to that computer. Include them only if you know the computer.":
        "このライブラリの {n:,} 曲は、ネットワーク上の別の PC にあります。開くとその PC に Windows のサインイン情報が送られるため、"
        "moum player はまだ開いていません。知っている PC の場合だけ含めてください。",
    "{n:,} song was edited in moum deck after the preview, so moum deck's values were kept for it. See the log.":
        "{n:,} 曲はプレビューのあとに moum deck で編集されていたため、moum deck の値を残しました。詳しくはログを見てください。",
    "{n:,} songs were edited in moum deck after the preview, so moum deck's values were kept for them. See the log.":
        "{n:,} 曲はプレビューのあとに moum deck で編集されていたため、moum deck の値を残しました。詳しくはログを見てください。",
    "The drive's library was not changed": "ドライブのライブラリは変更していません",
    "moum player could not read moum deck's library on this PC, so it could not check the moum deck library on this "
    "drive and did not touch the drive. Open moum deck once, close it, and try again.":
        "この PC の moum deck のライブラリを読めなかったため、ドライブの moum deck ライブラリを確かめられず、"
        "ドライブには手を付けていません。moum deck を一度開いて閉じてから、もう一度試してください。",
    "The moum deck library on this drive contains database rules (triggers) that moum deck on this PC does not "
    "create, so moum player did not touch the drive. Open moum deck and export to this drive once from there, or use "
    "another drive. Deleting the .moum_deck folder on the drive also works, but the playlists and cues on the drive "
    "are then lost.":
        "このドライブの moum deck ライブラリには、この PC の moum deck が作らないデータベースの仕掛け（トリガー）が"
        "入っているため、ドライブには手を付けていません。moum deck を開いてこのドライブへ一度書き出すか、別のドライブを"
        "使ってください。ドライブの .moum_deck フォルダーを削除しても書き出せますが、ドライブ上のプレイリストや cue は"
        "消えます。",
    "the checksum on the GitHub mirror could not be read": "GitHub のミラーのチェックサムを読み取れませんでした",
    "GitHub, where the checksum is checked, cannot be reached right now (too many requests from this network): try "
    "again later":
        "チェックサムを確かめる GitHub のミラーに今つながりません（このネットワークからの接続が多すぎます）。"
        "しばらくしてからもう一度試してください",
    "the checksum on gyan.dev and the one on its GitHub mirror differ (a new version may be coming out: try again later)":
        "gyan.dev と GitHub のミラーでチェックサムが違います（新しい版の公開中かもしれません。しばらくしてからもう一度試してください）",
    "ffmpeg.exe was not found in the download": "ダウンロードしたファイルに ffmpeg.exe がありません",
    "ffmpeg.exe in the download is larger than expected": "ダウンロード内の ffmpeg.exe が想定より大きいため中止しました",
    "the download is not a valid archive": "ダウンロードしたファイルが正しい zip ではありません",
    "automatic installation is not available on this system": "このシステムでは自動インストールを使えません",
    "USB, HDD or folder · for DJ use, backup or another PC": "USB・HDD・フォルダーへ · DJ 用、バックアップ、別の PC 用",
    "Only new and changed files are copied. Export again any time to bring the drive up to date.":
        "新しいファイルと変更されたファイルだけをコピーします。いつでも書き出し直して最新にできます。",
    "You can keep listening while the export runs. Don't unplug the drive.":
        "書き出し中も再生を続けられます。ドライブを抜かないでください。",
    "Any folder or network drive": "任意のフォルダー、ネットワークドライブ",
    "Songs removed from the library are also removed from {where}.": "ライブラリから外した曲は {where} からも削除します。",
    "Nothing is deleted. Files already on the drive that are not in the library are left alone.":
        "何も削除しません。ライブラリにないファイルが書き出し先にあっても、そのまま残します。",
    "exFAT works with moum deck on Windows and Mac.": "exFAT は Windows と Mac の moum deck で使えます。",
    "{name} was ejected. You can unplug it.": "{name} を取り出しました。抜いてかまいません。",
    "Not enough space on {name}. Free {need} or choose fewer songs.":
        "{name} の空き容量が足りません。{need} 空けるか、曲を減らしてください。",
    "Music, artwork, playlists and analysis, laid out the way moum deck reads a USB.":
        "音楽・ジャケット・プレイリスト・解析値を、moum deck が USB を読む並びで書き出します。",
    "Everything, including the library database and settings, as an exact copy.":
        "ライブラリのデータベースと設定を含め、すべてをそのままコピーします。",
    "Your folder layout plus a copy of moum player's database and settings. Paths inside that copy are this PC's: "
    "moum player does not rewrite them for the other PC.":
        "フォルダー構成をそのままに、moum player のデータベースと設定のコピーを加えます。コピー内のパスはこの PC のもので、"
        "別の PC 用には書き換えません。",
    "{path} is a folder, not the top of a drive. moum deck only looks for its library at the top of a USB or external "
    "drive, so it will not find this one. Fine for staging: copy the folder's contents to the drive's top folder "
    "afterwards.":
        "{path} はドライブの最上位ではなくフォルダーです。moum deck は USB や外付けドライブの最上位にあるライブラリしか"
        "探さないため、これは見つかりません。準備用なら問題ありません。あとでフォルダーの中身をドライブの最上位へコピーして"
        "ください。",
    "Warning": "警告",
    "Checking files… {n}/{total}": "ファイルを確認中… {n}/{total}",
    "The destination could not be read.": "書き出し先を読み取れませんでした。",
    "Close moum deck and try again. Nothing was copied or written to the drive.":
        "moum deck を閉じてからもう一度お試しください。ドライブにはコピーも書き込みもしていません。",
    "Checking that moum deck is closed": "moum deck が閉じているか確認中",
    # P2: import, multi-select editing, garbled tags, rescan, moum deck folder registration
    "Some tags look garbled (Japanese text read with the wrong encoding). Suggested: “{fixed}”.":
        "文字化けしているタグがあります（日本語が違う文字コードで読まれています）。修正候補:「{fixed}」",
    "The selected songs differ here. Leave it empty to keep each song's own value.":
        "選んだ曲ごとに値が異なります。空のままにすると、各曲の値をそのまま残します。",
    "These tags look like Japanese (or accented) text read with the wrong encoding. The suggestion is the same "
    "bytes read the right way. Untick what should stay as it is.":
        "これらのタグは、日本語（またはアクセント付きの文字）が違う文字コードで読まれているようです。"
        "修正候補は同じバイト列を正しい文字コードで読み直したものです。そのままにする項目はチェックを外してください。",
    "Saved to the moum player library. The files and moum deck are not changed.":
        "moum player のライブラリに保存します。ファイルと moum deck は変更しません。",
    "Duplicates: {list}.": "重複: {list}。",
    "Could not be added: {detail}": "追加できませんでした: {detail}",
    "You can keep listening while moum player looks at the files.": "ファイルを調べている間も再生を続けられます。",
    "You can keep listening while moum player imports. The original files are not changed.":
        "取り込み中も再生を続けられます。元のファイルは変更しません。",
    "Copied into the music folder below and named by their tags. The original files are not changed.":
        "下の音楽フォルダーにコピーし、タグに沿った名前を付けます。元のファイルは変更しません。",
    "The songs stay where they are. Nothing is copied or moved.":
        "曲は今の場所のまま登録します。コピーも移動もしません。",
    "Nothing to add.": "追加するものはありません。",
    "Hot cues and loops set in moum deck, on the seek bar. Editing happens in moum deck.":
        "moum deck で打ったホットキューとループを再生バーに表示します。編集は moum deck で行います。",
    "Order of the albums: by date added (newest or oldest first) or by name":
        "アルバムの並び順：追加日（新しい順・古い順）または名前順",
    # E: purchase details / health check
    "Kept in the moum player library only (not written to the files).":
        "moum player のライブラリにだけ保存します（ファイルには書き込みません）。",
    "Songs added to moum player whose file is not where it was.":
        "moum player に追加した曲のうち、ファイルが元の場所にないもの。",
    "The same file, or the same song, more than once in the library.":
        "同じファイル、または同じ曲がライブラリに複数あるもの。",
    "Japanese text read with the wrong encoding.": "日本語が違う文字コードで読まれて文字化けしているもの。",
    "One artist written in several ways (case, full-width, spaces).":
        "同じアーティストが違う表記（大文字小文字・全角半角・空白）で書かれているもの。",
    "Albums with no embedded, folder or moum player cover.":
        "埋め込み・フォルダー・moum player のどのジャケットもないアルバム。",
    "moum player looks through the library regularly for things the clean-up tools can fix. Nothing is "
    "changed until you open a tool and apply it.":
        "moum player は定期的にライブラリを見て、整理ツールで直せるものを数えます。ツールを開いて適用するまで、"
        "何も変更しません。",
    "Not checked yet.": "まだ点検していません。",
    "Checked {when}. Nothing to look at.": "{when} に点検しました。気になるところはありません。",
    "Checked {when}: {what}.": "{when} に点検しました：{what}。",
    "Checking the library. Nothing is changed.": "ライブラリを点検しています。何も変更しません。",
    "Library check: nothing to look at.": "ライブラリの点検：気になるところはありません。",
    "The startup log folder could not be opened.": "起動ログのフォルダーを開けませんでした。",
    "Copied the last startup timings.": "直近の起動タイミングをコピーしました。",
    "Library check: {n} things to look at.": "ライブラリの点検：見ておきたいところが {n}件あります。",
    "Looks for missing files, duplicates, garbled tags, artist name variants and albums without a cover "
    "after start-up and once a day. Nothing is changed.":
        "起動後と 1日 1回、見つからないファイル・重複・文字化け・アーティスト名の表記揺れ・ジャケットのない"
        "アルバムを数えます。何も変更しません。",
    "Not added (turned off).": "追加していません（オフになっています）。",
    "Not added: moum deck cannot play OGG songs.": "追加していません（moum deck は OGG の曲を再生できません）。",
    "moum player will add the folder when you open it next time.": "次に moum player を開いたときにフォルダーを追加します。",
    "Added {path}. moum deck picks the songs up when it scans the folder.":
        "{path} を追加しました。moum deck がフォルダーをスキャンすると曲が現れます。",
    "The folder is already in moum deck's library.": "このフォルダーはすでに moum deck のライブラリにあります。",
    "moum deck's database is busy. moum player will try again.":
        "moum deck のデータベースが使用中です。moum player があとでもう一度試します。",
    "moum deck's database was not found, so nothing was added.":
        "moum deck のデータベースが見つからないため、何も追加していません。",
    "This moum deck cannot take folders from moum player (it is too old). Add the folder in moum deck.":
        "この moum deck は moum player からフォルダーを受け取れません（版が古いため）。moum deck でフォルダーを追加してください。",
    "moum deck's database was not found, so nothing is added there.":
        "moum deck のデータベースが見つからないため、moum deck には何も追加しません。",
    "Adds the folder to moum deck's library sources, so moum deck finds these songs too. Nothing else in moum deck "
    "is changed.":
        "フォルダーを moum deck のライブラリのソースに追加し、moum deck でもこれらの曲が見つかるようにします。"
        "moum deck のほかの部分は変更しません。",
    "{n} already in the library": "{n}曲はすでにライブラリにあります",
    "{n} identical to a file in the library or in this import": "{n}曲はライブラリまたは今回の取り込みのファイルと同じ内容です",
    "{n} with the same title, artist, album and length": "{n}曲は曲名・アーティスト・アルバム・長さが同じです",
    "M4A files, because ffmpeg is not installed: {n}": "M4A ファイル（ffmpeg が入っていないため）: {n}",
    "{list} (file type not imported)": "{list}（取り込まない形式）",
    "Files that could not be read: {n}": "読み取れなかったファイル: {n}",
    "Songs of the iTunes library whose file is missing: {n}": "iTunes ライブラリのうちファイルが見つからない曲: {n}",
    "moum player imports FLAC, MP3, WAV and AIFF files, and M4A when ffmpeg is installed. File types can be "
    "chosen in Settings › Library.":
        "moum player が取り込むのは FLAC・MP3・WAV・AIFF と、ffmpeg があるときの M4A です。"
        "取り込む形式は 設定 › ライブラリ で選べます。",
    "The import could not run: {why}": "取り込みを実行できませんでした: {why}",
    "{n} song has tags that look garbled (Japanese text read with the wrong encoding), e.g. “{shown}” → "
    "“{fixed}”. The repair is saved in moum player; the files are not changed.":
        "{n}曲のタグが文字化けしているようです（日本語が違う文字コードで読まれています）。例:「{shown}」→「{fixed}」。"
        "修正は moum player に保存し、ファイルは変更しません。",
    "{n} songs have tags that look garbled (Japanese text read with the wrong encoding), e.g. “{shown}” → "
    "“{fixed}”. The repair is saved in moum player; the files are not changed.":
        "{n}曲のタグが文字化けしているようです（日本語が違う文字コードで読まれています）。例:「{shown}」→「{fixed}」。"
        "修正は moum player に保存し、ファイルは変更しません。",
    "Songs are named like this: {path}": "名前の例: {path}",
    "{n} songs, kept where they are": "{n}曲（今の場所のまま）",
    "{n} songs copied to {path}": "{n}曲を {path} にコピーしました",
    "{n} songs added to the library ({copied} copied to {path})": "{n}曲をライブラリに追加しました（{path} へのコピーは{copied}曲）",
    "({n} of them were already there)": "（うち {n}曲はすでにありました）",
    "{count} duplicate was not imported": "重複 {count}曲は取り込んでいません",
    "{count} duplicates were not imported": "重複 {count}曲は取り込んでいません",
    "{n} songs repaired in moum player": "{n}曲のタグを moum player で修正しました",
    "{n} files could not be imported, e.g. {name} ({why})": "{n}個のファイルを取り込めませんでした。例: {name}（{why}）",
    "The library could not be saved: {detail}": "ライブラリを保存できませんでした: {detail}",
    "Reading tags · {done} of {total}": "タグを読み込み中 · {done} / {total}",
    "The music folder cannot be used: {detail}": "音楽フォルダーを使えません: {detail}",
    "Adding the folder to moum deck…": "moum deck にフォルダーを追加しています…",
    "Choose a folder of music, or drop folders and files on the window.":
        "音楽のフォルダーを選ぶか、フォルダーやファイルをウィンドウにドロップしてください。",
    "Not available yet: importing from moum deck comes in a later stage of moum player.":
        "まだ使えません。moum deck からの取り込みは moum player の今後の段階で対応します。",
    "Checks the songs added to moum player for missing and changed files. Last rescan {when} · {n} files.":
        "moum player に追加した曲について、見つからないファイルと変更されたファイルを確認します。前回 {when} · {n}ファイル。",
    "Repaired the tags of {n} song in moum player. The file is not changed.":
        "{n}曲のタグを moum player で修正しました。ファイルは変更していません。",
    "Repaired the tags of {n} songs in moum player. The files are not changed.":
        "{n}曲のタグを moum player で修正しました。ファイルは変更していません。",
    "Removed {n} song of this folder from the library. The files and moum deck are not changed.":
        "このフォルダーの {n}曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    "Removed {n} songs of this folder from the library. The files and moum deck are not changed.":
        "このフォルダーの {n}曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    "No garbled tags were found.": "文字化けしているタグは見つかりませんでした。",
    # 整理・掃除: Merge artist names / Organise files (ui/tidy.py, ui/tidy_panels.py)
    "No artist names written in different ways were found.": "表記の揺れているアーティスト名は見つかりませんでした。",
    "Merged the artist name of {n} song in moum player.": "{n}曲のアーティスト名を moum player で統一しました。",
    "Merged the artist names of {n} songs in moum player.": "{n}曲のアーティスト名を moum player で統一しました。",
    "The tags of {n} file were written.": "{n}個のファイルにタグを書き込みました。",
    "The tags of {n} files were written.": "{n}個のファイルにタグを書き込みました。",
    "The tags of {n} file(s) could not be written.": "{n}個のファイルにはタグを書き込めませんでした。",
    "Every song moum player imported is already where its tags put it.":
        "moum player で取り込んだ曲は、すべてタグどおりの場所にあります。",
    "The files were not moved: {detail}": "ファイルは移動していません: {detail}",
    "Finishing the running task before moum player closes…": "moum player を閉じる前に、実行中の作業を終えています…",
    "Close now": "待たずに閉じる",
    "Moved {n} file to match its tags.": "{n}個のファイルをタグに合わせて移動しました。",
    "Moved {n} files to match their tags.": "{n}個のファイルをタグに合わせて移動しました。",
    "{n} file(s) could not be moved.": "{n}個のファイルは移動できませんでした。",
    "The changes could not be saved, so the files were left where they were: {detail}":
        "変更を保存できなかったため、ファイルは元に戻していません: {detail}",
    "{n} file could not be moved back and stays at its new place.":
        "{n}個のファイルは元に戻せなかったため、移動先のままにしています。",
    "{n} files could not be moved back and stay at their new places.":
        "{n}個のファイルは元に戻せなかったため、移動先のままにしています。",
    "{n} file could not be moved back and is shown as missing; it is at {path}.":
        "{n}個のファイルは元に戻せず「見つからない曲」と表示されます。ファイルの場所: {path}",
    "{n} files could not be moved back and are shown as missing; one is at {path}.":
        "{n}個のファイルは元に戻せず「見つからない曲」と表示されます。ファイルの場所の例: {path}",
    "Click to keep this spelling.": "クリックすると、この表記に統一します。",
    "A name with \"feat.\" is not merged unless you tick it. Ticked, it becomes the kept spelling and the "
    "featured artist is no longer in the name.":
        "「feat.」を含む名前は、チェックしたときだけ統一します。チェックすると残す表記に変わり、"
        "フィーチャリングのアーティストは名前から外れます。",
    "These artist names differ only in upper / lower case, full-width letters, spaces or \"The\". Pick the "
    "spelling to keep; untick an artist to leave it as it is.":
        "大文字・小文字、全角・半角、スペース、「The」の有無だけが違うアーティスト名です。残す表記を選んでください。"
        "そのままにするアーティストはチェックを外します。",
    "Also write the name into the files of songs imported into moum player":
        "moum player で取り込んだ曲は、ファイルのタグにも書き込む",
    "Only songs moum player imported. Songs moum deck has are changed in moum player only.":
        "moum player で取り込んだ曲だけが対象です。moum deck にある曲は moum player 上だけで変更します。",
    "Saved to the moum player library. moum deck is not changed. Undo is offered afterwards.":
        "moum player のライブラリに保存します。moum deck は変更しません。あとから取り消せます。",
    "{n} in moum deck's library: left where they are, so moum deck still finds them.":
        "moum deck のライブラリにある {n}曲は、moum deck が見失わないようそのままにします。",
    "{n} outside the library folder: left where they are.": "ライブラリフォルダーの外にある {n}曲はそのままにします。",
    "{n} not moved: an identical file is already where they would go.":
        "{n}曲は移動しません：移動先に同じファイルがすでにあります。",
    "{n} not moved: the file was not found.": "{n}曲は移動しません：ファイルが見つかりません。",
    "{n} not moved: playing now.": "{n}曲は移動しません：再生中です。",
    "Moves the songs moum player imported into the library folder to match their tags, in the folder layout "
    "{layout}. Empty folders left behind are removed.":
        "moum player で取り込んだ曲を、タグに合わせてライブラリフォルダー内のフォルダー構成（{layout}）に移動します。"
        "空になったフォルダーは削除します。",
    "…and {n} more.": "ほか {n}個",
    "{n} already in place.": "{n}曲はすでに正しい場所にあります。",
    "Files are moved, never overwritten. moum deck's songs are not touched. Undo is offered afterwards.":
        "ファイルは移動するだけで、上書きはしません。moum deck の曲には触れません。あとから取り消せます。",
    "Merge artist names written in different ways (case, full-width letters, spaces).":
        "表記の揺れているアーティスト名（大文字・小文字、全角・半角、スペース）をまとめます。",
    "Move the songs moum player imported to match their tags, in the folder layout set on the Library tab. "
    "moum deck's songs are not moved.":
        "moum player で取り込んだ曲を、タグに合わせて 設定 › ライブラリの「フォルダー構成」の構成に移動します。"
        "moum deck の曲は移動しません。",
    "The moum player library cannot be changed right now, so nothing can be imported.":
        "moum player のライブラリを今は変更できないため、取り込めません。",
    "Rescanned {n} files: {u} changed, {m} missing.": "{n}ファイルを再スキャンしました: 変更 {u}、見つからない {m}。",
    "The rescan could not finish: {detail}": "再スキャンを完了できませんでした: {detail}",
    "Adds the folders of imported songs to moum deck's library sources, so moum deck scans them and shows the "
    "songs too.":
        "取り込んだ曲のフォルダーを moum deck のライブラリのソースに追加し、moum deck でもスキャンして曲を表示できるようにします。",
    "Take this folder's songs out of the moum player library. The files are not deleted.":
        "このフォルダーの曲を moum player のライブラリから外します。ファイルは削除しません。",
    "From moum deck. Manage it in moum deck.": "moum deck のフォルダーです。moum deck で管理してください。",
    "Import the songs of an iTunes or Music library export (Library.xml). The XML file is only read.":
        "iTunes またはミュージックから書き出したライブラリ（Library.xml）の曲を取り込みます。XML は読み取るだけです。",
    "Where Copy and organise puts songs: {path}": "「コピーして整理」でのコピー先: {path}",
    "How copied songs are named, e.g. Artist / Album / 01 Title.flac.":
        "コピーした曲の名前の付け方。例: アーティスト / アルバム / 01 曲名.flac",
    "Look through the library for tags read with the wrong encoding.": "違う文字コードで読まれたタグをライブラリから探します。",
    "What Add folder imports. M4A needs ffmpeg.": "「フォルダーを追加」で取り込む形式。M4A には ffmpeg が必要です。",
    "moum player writes nothing to the moum deck database except the folders of imported songs, and only while "
    "Add imported folders to moum deck is on.":
        "moum player が moum deck のデータベースに書き込むのは、取り込んだ曲のフォルダーだけです"
        "（「取り込んだフォルダーを moum deck に追加」がオンのときのみ）。",
    "{n} folder waits to be added (moum deck was busy or not found).":
        "{n}個のフォルダーが追加待ちです（moum deck が使用中か、見つかりませんでした）。",
    "{n} folders wait to be added (moum deck was busy or not found).":
        "{n}個のフォルダーが追加待ちです（moum deck が使用中か、見つかりませんでした）。",
    "Songs copied by Copy and organise.": "「コピーして整理」でコピーした曲です。",
    "Folders you added to moum player. Removing one takes its songs out of the moum player library; the files "
    "stay where they are.":
        "moum player に追加したフォルダーです。外すとその曲を moum player のライブラリから外します（ファイルはそのまま）。",
    "Add a folder, or drop music files on the window. Folders of your library:":
        "フォルダーを追加するか、音楽ファイルをウィンドウにドロップしてください。ライブラリのフォルダー:",
    "Click to import OGG files (Ogg Vorbis and Opus) or not. moum deck and rekordbox cannot play them, so they are left out of those exports.":
        "クリックで OGG ファイル（Ogg Vorbis と Opus）を取り込むかどうかを切り替えます。moum deck と rekordbox では再生できないため、それらへの書き出しには含めません。",
    "{n} {kind} song is left out: {app} cannot play them.": "{kind} の{n}曲は、{app} で再生できないため書き出しません。",
    "{n} {kind} songs are left out: {app} cannot play them.": "{kind} の{n}曲は、{app} で再生できないため書き出しません。",
    "Needs ffmpeg (below).": "ffmpeg が必要です（下の項目）。",
    "Click to import {kind} files or not.": "{kind} ファイルを取り込むかどうかを切り替えます。",
    "Folders, music files or an iTunes library XML.": "フォルダー、音楽ファイル、iTunes ライブラリの XML。",
    "Also put the cover into the music files": "ジャケットも音楽ファイルに入れる",
    "Also write the tags into the music files": "タグも音楽ファイルに書き込む",
    "Also write the name into the music files": "名前も音楽ファイルのタグに書き込む",
    "The tags inside the files are rewritten. The moum deck database is not changed.":
        "ファイルの中のタグを書き換えます。moum deck のデータベースは変更しません。",
    "When you edit a song, the tags (title, artist, album, genre, year, track number, cover ...) are written "
    "into the music file too, so iTunes and other players show them. The moum deck database is not changed.":
        "曲を編集すると、タグ（タイトル、アーティスト、アルバム、ジャンル、年、トラック番号、ジャケットなど）を"
        "音楽ファイルにも書き込みます。iTunes など他のプレーヤーでも同じ内容で表示されます。"
        "moum deck のデータベースは変更しません。",
    "Write what moum player shows into the tags of all music files that differ. You see the list first.":
        "moum player が表示している内容を、違いのある音楽ファイルすべてのタグに書き込みます。先に一覧を確認できます。",
    "Looking at the files one by one…": "ファイルを1つずつ確認しています…",
    "{n} song differs from its file.": "{n}曲がファイルと違っています。",
    "{n} songs differ from their files.": "{n}曲がファイルと違っています。",
    "Finished.": "完了しました。",
    "Puts what moum player shows (your edits included) into the tags of the music files: title, artist, album "
    "artist, album, genre, year, track and disc number, BPM, key, label, catalog number and the cover. Purchase "
    "details stay in moum player. The moum deck database is not changed.":
        "moum player が表示している内容（編集した内容を含む）を、音楽ファイルのタグに書き込みます。対象は、タイトル、"
        "アーティスト、アルバムアーティスト、アルバム、ジャンル、年、トラック・ディスク番号、BPM、キー、レーベル、"
        "カタログ番号、ジャケットです。購入情報は moum player の中だけに残ります。moum deck のデータベースは変更しません。",
    "Every file already has the tags moum player shows.": "すべてのファイルに、表示中のタグがすでに入っています。",
    "{n} file(s) could not be read.": "{n}件のファイルを読み込めませんでした。",
    "Writing the tags into the files…": "タグをファイルに書き込んでいます…",
    "{n} file was written.": "{n}ファイルに書き込みました。",
    "{n} files were written.": "{n}ファイルに書き込みました。",
    "Already up to date: {n}": "変更なし（すでに同じ）: {n}",
    "{n} file(s) failed.": "{n}ファイルは失敗しました。",
    "Stopped.": "中止しました。",
    "The old tag values were saved in {name} next to the moum player library.":
        "書き込み前のタグの値を、moum player のライブラリの隣の {name} に保存しました。",
    "Checking song {i} of {n}…": "{i} / {n}曲目を確認中…",
    "Writing file {i} of {n}…": "{i} / {n}ファイル目を書き込み中…",
    "{i} of {n}": "{i} / {n}", "Stopping…": "中止しています…", "Undo": "元に戻す",
    "Find duplicates": "重複を探す", "Looking for the same songs…": "同じ曲を探しています…",
    "Looking at the files…": "ファイルを確認しています…",
    "Checking the files…": "ファイルを確認しています…",
    "The duplicates could not be removed: {detail}": "重複を外せませんでした: {detail}",
    "Stopped. Nothing was hidden or moved.": "中止しました。何も隠したり移動したりしていません。",
    "The duplicates could not be searched: {detail}": "重複を調べられませんでした: {detail}",
    "Stopped. No duplicates were found so far.": "中止しました。ここまでに重複は見つかっていません。",
    "Stopped. These are the duplicates found so far.": "中止しました。ここまでに見つかった重複です。",
    "Merge artist names": "アーティスト名を統一", "Looking at the artist names…": "アーティスト名を確認しています…",
    "The artist names could not be checked: {detail}": "アーティスト名を確認できませんでした: {detail}",
    "Writing the old tags back…": "元のタグを書き戻しています…",
    "Stopped: {i} of {n} files were written.": "中止しました: {n}ファイル中 {i}ファイルに書き込みました。",
    "The files could not be written: {detail}": "ファイルに書き込めませんでした: {detail}",
    "Find missing covers": "カバーのないアルバムを探す",
    "Another task is still running. Wait for it or cancel it first.":
        "ほかの処理が実行中です。終わるまで待つか、先に「キャンセル」で中止してください。",
    "The files could not be put back: {detail}": "ファイルを元に戻せませんでした: {detail}",
    "Stopped: {i} of {n} files were put back. The rest keep the new tags / cover.":
        "中止しました: {n}ファイル中 {i}ファイルを元に戻しました。残りは新しいタグ / カバーのままです。",
    "Stopped. These are the albums found so far.": "中止しました。ここまでに見つかったアルバムです。",
    "Downloading {i} of {n}…": "{i} / {n}件をダウンロード中…",
    "Stopped: {i} of {n} covers were downloaded.": "中止しました: {n}件中 {i}件のカバーをダウンロードしました。",
    "Stopped: {i} of {n} files got the cover.": "中止しました: {n}ファイル中 {i}ファイルにカバーを入れました。",
    "Putting the cover into the files…": "ファイルにカバーを入れています…",
    "Putting the old covers back…": "元のカバーに戻しています…",
    "Complete missing tags": "足りないタグを補う", "Looking for songs with missing tags…": "タグの足りない曲を探しています…",
    "The songs could not be checked: {detail}": "曲を確認できませんでした: {detail}",
    "Undo tag writes…": "タグの書き込みを元に戻す…", "Undo tag writes": "タグの書き込みを元に戻す",
    "Puts the tags (and covers) back the way they were before moum player wrote them. A file is restored only if "
    "its tags are still what moum player wrote; files that were changed or moved since are skipped. The values "
    "moum player holds for a restored song (your edits and the replacement cover from that write) go back too, "
    "unless you changed them since.":
        "moum player が書き込む前のタグ（とジャケット）に戻します。タグが書き込んだ内容のままのファイルだけを戻し、"
        "その後に変更・移動されたファイルはスキップします。戻したファイルの moum player 側の値（その書き込みの編集内容と"
        "差し替えたジャケット）も、その後に変更していなければ元に戻ります。",
    "File: {x}": "ファイル: {x}", "Library: {x}": "ライブラリ: {x}", "nothing to change": "変更なし",
    "{f} set back": "{f} を元に戻す", "{f} kept (changed in moum player since)": "{f} はそのまま（その後 moum player で変更済み）",
    "The moum player values of {n} song were set back too.": "{n}曲の moum player 側の値も元に戻しました。",
    "The moum player values of {n} songs were set back too.": "{n}曲の moum player 側の値も元に戻しました。",
    "Kept in moum player (edited since): {n} song": "moum player 側でそのまま（変更済み）: {n}曲",
    "Kept in moum player (edited since): {n} songs": "moum player 側でそのまま（変更済み）: {n}曲",
    "Nothing to undo: moum player has not written any tags that can be restored.":
        "元に戻せる書き込みはありません。",
    "Choose what to undo.": "元に戻す書き込みを選んでください。",
    "Newest first. The log keeps about {d} days.": "新しい順です。記録は約 {d}日分保持されます。",
    "{n} file": "{n}ファイル", "{n} files": "{n}ファイル",
    "Skipped: the tags changed since moum player wrote them": "スキップ: 書き込み後にタグが変更されています",
    "Skipped: the file is gone": "スキップ: ファイルがありません",
    "Skipped: the file cannot be read": "スキップ: ファイルを読み込めません",
    "Tags are put back.": "タグを元に戻します。",
    "the old cover was not kept (the folder is capped), so the cover stays":
        "元のジャケットは保存されていない（保存フォルダーに上限があります）ため、ジャケットはそのままです",
    "the old cover was not kept, so the cover stays": "元のジャケットは保存されていないため、ジャケットはそのままです",
    "the tags were changed after moum player wrote them": "moum player が書き込んだ後にタグが変更されています",
    "the file is gone": "ファイルがありません",
    "Written {t}": "書き込み日時 {t}",
    "{n} file(s) will be skipped.": "{n}ファイルはスキップされます。",
    "Restoring the tags…": "タグを元に戻しています…",
    "Restoring file {i} of {n}…": "{i} / {n}ファイル目を元に戻し中…",
    "{n} file was restored.": "{n}ファイルを元に戻しました。", "{n} files were restored.": "{n}ファイルを元に戻しました。",
    "Skipped: {n}": "スキップ: {n}",
    "Title": "タイトル", "Artist": "アーティスト", "Album artist": "アルバムアーティスト", "Album": "アルバム",
    "Genre": "ジャンル", "Year": "年", "Track #": "トラック番号", "Disc #": "ディスク番号", "Key": "キー",
    "Label": "レーベル", "Catalog #": "カタログ番号", "Compilation": "コンピレーション", "Cover": "ジャケット",}


# ---- online lookups: Find missing covers / Complete missing tags (ui/online_panels.py, ui/online_tools.py) ----
JA.update({
    "Online lookups are turned off in Settings › Online.": "オンライン検索は 設定 › オンライン でオフになっています。",
    "Leave this album without a cover.": "このアルバムはジャケットなしのままにします。",
    "Not looked up yet.": "まだ検索していません。",
    "Looking up…": "検索中…",
    "Could not reach the online services: {detail}": "オンラインのサービスに接続できませんでした: {detail}",
    "No cover found.": "ジャケットが見つかりませんでした。",
    "{n} found. Pick one, or Skip.": "{n}件見つかりました。1つ選ぶか、「スキップ」を選んでください。",
    "Look up covers online (iTunes, Deezer, MusicBrainz / Cover Art Archive) and pick one per album. Only the "
    "album and artist names (and the barcode, if the files have one) are sent.":
        "ジャケットをオンライン（iTunes、Deezer、MusicBrainz / Cover Art Archive）で探し、アルバムごとに 1つ選びます。"
        "送るのはアルバム名とアーティスト名（ファイルにバーコードがあればそれも）だけです。",
    "Include albums that already have a cover": "ジャケットがあるアルバムも含める",
    "Shows the current cover next to the candidates, so you can compare. Choosing one replaces it.":
        "いまのジャケットを候補の横に表示して見比べられます。選ぶと置き換わります。",
    "Current cover": "いまのジャケット",
    "Keep the current cover.": "いまのジャケットのままにします。",
    "There are no albums to look up.": "検索できるアルバムがありません。",
    "barcode match": "バーコード一致",
    "…and {n} more.": "…ほか {n}件。",
    "Also put the cover into the files of songs imported into moum player":
        "moum player で取り込んだ曲のファイルにもジャケットを入れる",
    "Only songs moum player imported. moum deck's songs get the cover in moum player only.":
        "moum player で取り込んだ曲だけが対象です。moum deck の曲は moum player の中だけでジャケットが付きます。",
    "Saved to the moum player library. moum deck is not changed. Undo is offered afterwards.":
        "moum player のライブラリに保存します。moum deck は変更しません。保存後に元に戻せます。",
    "(empty)": "（空）",
    "No suggestion yet.": "まだ候補はありません。",
    "Suggestions for empty tags, from the file and folder names. Look up online asks MusicBrainz too (one song per "
    "second). Tags a song already has are not changed.":
        "空のタグの候補を、ファイル名とフォルダー名から出します。「オンラインで検索」を押すと MusicBrainz にも問い合わせます"
        "（1秒に 1曲）。すでに入っているタグは変更しません。",
    "Also write the tags into the files of songs imported into moum player":
        "moum player で取り込んだ曲のファイルにもタグを書き込む",
    "Only songs moum player imported. Songs moum deck has are changed in moum player only.":
        "moum player で取り込んだ曲だけが対象です。moum deck の曲は moum player の中だけで変更します。",
    "Looking for albums…": "アルバムを探しています…",
    "The albums could not be checked: {detail}": "アルバムを確認できませんでした: {detail}",
    "Every album has a cover.": "すべてのアルバムにジャケットがあります。",
    "Looking up {i} of {n}…": "{n}件中 {i}件目を検索中…",
    "Could not reach the online services. Check the connection and try again.":
        "オンラインのサービスに接続できませんでした。接続を確認して、もう一度お試しください。",
    "Stopped.": "中止しました。",
    "MusicBrainz knew {n} of {total} songs.": "{total}曲中 {n}曲が MusicBrainz で見つかりました。",
    "Covers found for {n} of {total} albums.": "{total}件中 {n}件のアルバムでジャケットが見つかりました。",
    "Downloading {n} cover(s)…": "{n}件のジャケットをダウンロード中…",
    "The covers could not be downloaded.": "ジャケットをダウンロードできませんでした。",
    "Saved a cover for {n} album in moum player.": "{n}件のアルバムのジャケットを moum player に保存しました。",
    "Saved covers for {n} albums in moum player.": "{n}件のアルバムのジャケットを moum player に保存しました。",
    "The cover was put into {n} file.": "{n}件のファイルにジャケットを入れました。",
    "The cover was put into {n} files.": "{n}件のファイルにジャケットを入れました。",
    "No song is missing a title, artist, album, year or track number.":
        "曲名・アーティスト・アルバム・年・トラック番号が欠けている曲はありません。",
    "Completed the tags of {n} song in moum player.": "{n}曲のタグを moum player で補完しました。",
    "Completed the tags of {n} songs in moum player.": "{n}曲のタグを moum player で補完しました。",
    "The tags of {n} file were written.": "{n}件のファイルにタグを書き込みました。",
    "The tags of {n} files were written.": "{n}件のファイルにタグを書き込みました。",
    "The tags of {n} file(s) could not be written.": "{n}件のファイルにタグを書き込めませんでした。",
    "The changes could not be saved: {detail}": "変更を保存できませんでした: {detail}",
    "List the albums that have no cover (or, if you ask, those that have one) and look one up online. moum deck is not changed.":
        "ジャケットのないアルバム（指定すればジャケットがあるアルバムも）を一覧にし、オンラインで探します。moum deck は変更しません。",
    "Suggest titles, artists, albums, years and track numbers for songs whose tags are empty, from the file names "
    "(and online when you ask).":
        "タグが空の曲に、曲名・アーティスト・アルバム・年・トラック番号の候補をファイル名から出します"
        "（指示したときはオンラインでも探します）。",
    "Uses the iTunes Search API, Deezer and MusicBrainz / Cover Art Archive, only when you press Look up. Sends the "
    "album, artist and song names (and the barcode, if there is one), nothing else.":
        "「検索」を押したときだけ iTunes Search API、Deezer、MusicBrainz / Cover Art Archive を使います。"
        "送るのはアルバム名・アーティスト名・曲名（バーコードがあればそれも）だけです。",
    # F: export (moum deck USB / on this PC, rekordbox, Traktor)
    "moum deck reads the new values the next time it starts.":
        "moum deck は次回の起動時に新しい値を読み込みます。",
    "In rekordbox: Preferences › Advanced › Database › rekordbox xml, choose this file, then find it under rekordbox xml in the tree view and import the songs or playlists.":
        "rekordbox で、環境設定 › 詳細 › データベース › rekordbox xml にこのファイルを指定し、ツリービューの rekordbox xml から曲やプレイリストをインポートしてください。",
    "In Traktor: right-click Track Collection in the Browser Tree, choose Import Another Collection and pick this file. Traktor's own collection is not replaced.":
        "Traktor で、ブラウザツリーの Track Collection を右クリックし、Import Another Collection でこのファイルを選びます。Traktor 自身のコレクションは置き換わりません。",
    "Nothing is copied and no other program's data is changed.":
        "ファイルのコピーや、他のプログラムのデータの変更は行いません。",
    "Close moum deck and try again. Nothing was written and no backup was needed.":
        "moum deck を閉じてからやり直してください。何も書き込まれておらず、バックアップも作られていません。",
    "Open Export library from the main window.":
        "メインウィンドウからライブラリの書き出しを開いてください。",
    "No songs are chosen.":
        "曲が選ばれていません。",
    "moum player writes the title, artist, album, album artist, genre, year, track number, label, catalog number and date added shown here into moum deck's library on this PC. Analysis, cues and playlists are not changed; a song moved in moum player gets its new file path in moum deck (its cues and playlists stay). Close moum deck first; a backup of its library is made before anything is written.":
        "ここに表示しているタイトル、アーティスト、アルバム、アルバムアーティスト、ジャンル、年、トラック番号、レーベル、カタログ番号、追加日を、この PC の moum deck のライブラリに書き込みます。解析値・キュー・プレイリストは変更しません。moum player で移動した曲は、moum deck でも新しいファイルパスになります（キューとプレイリストは残ります）。先に moum deck を閉じてください。書き込む前にライブラリのバックアップを作ります。",
    "moum player writes the title, artist, album, genre, year, track number and date added shown here into moum deck's library on this PC. Analysis, cues and playlists are not changed; a song moved in moum player gets its new file path in moum deck (its cues and playlists stay). Close moum deck first; a backup of its library is made before anything is written.":
        "ここに表示しているタイトル、アーティスト、アルバム、ジャンル、年、トラック番号、追加日を、この PC の moum deck のライブラリに書き込みます。解析値・キュー・プレイリストは変更しません。moum player で移動した曲は、moum deck でも新しいファイルパスになります（キューとプレイリストは残ります）。先に moum deck を閉じてください。書き込む前にライブラリのバックアップを作ります。",
    "file path": "ファイルパス",
    "not changed ({why})": "変更しません（{why}）",
    "{n} moved songs cannot be updated because moum deck already has a song at the new path. They are forgotten after the next update, or now:":
        "{n}曲は、新しいパスに moum deck の曲が既にあるため更新できません。次の更新のあとに忘れます。今すぐ忘れるには：",
    "the new path already has a song in moum deck": "新しいパスには moum deck の曲が既にあります",
    "the file is not there": "ファイルが見つかりません",
    "another move of the same song": "同じ曲の別の移動があります",
    "Nothing to change.":
        "変更はありません。",
    "The songs stay where they are; the file points to them. Cues and loops come from moum deck's analysis.":
        "曲は元の場所に残り、ファイルはそれを指します。キューとループは moum deck の解析値です。",
    "Written to one file. Export again to replace it with the library as it is then.":
        "1つのファイルに書き出します。もう一度書き出すと、その時点のライブラリで置き換わります。",
    "moum deck's library on this PC is changed. A backup is saved next to it first (the newest {k} are kept), so it can be put back.":
        "この PC の moum deck のライブラリを変更します。先に隣へバックアップを保存します（新しい {k}件を保持）ので、元に戻せます。",
    "Close moum deck before you continue. If it is open, nothing is written.":
        "続ける前に moum deck を閉じてください。開いている場合は何も書き込みません。",
    "Choose a USB or external drive, or a folder.":
        "USB または外付けドライブ、もしくはフォルダーを選んでください。",
    "Choose a folder first.":
        "先にフォルダーを選んでください。",
    "Not enough space on the drive.":
        "ドライブの空き容量が足りません。",
    "moum deck already has everything shown here.":
        "ここに表示している内容は moum deck にすでに反映されています。",
    "Songs this export put on {where} earlier and no longer chosen are removed from it. Other files are left alone.":
        "以前の書き出しで {where} に置いた曲のうち、選ばれなくなったものを削除します。それ以外のファイルには触れません。",
    "{n} files were not found and are skipped.":
        "{n}件のファイルが見つからないため、スキップします。",
    "Not chosen yet.":
        "まだ選ばれていません。",
    "moum deck's library was not found.":
        "moum deck のライブラリが見つかりません。",
    "{n} songs were updated. Backup: {path}":
        "{n}曲を更新しました。バックアップ: {path}",
    "{n} files could not be copied. See the log.":
        "{n}件のファイルをコピーできませんでした。ログを確認してください。",
})


# Convert (Edit > Convert..., Settings > Library > Convert)
JA.update({
    "{n} song selected.": "{n}曲を選択中です。",
    "{n} songs selected.": "{n}曲を選択中です。",
    "{k} will be converted, {s} skipped.": "{k}曲を変換し、{s}曲をスキップします。",
    "Same folder as the original; the extension changes to {ext}.":
        "元のファイルと同じフォルダーに保存し、拡張子を {ext} に変えます。",
    "The old files are moved there, with the same folder structure.":
        "古いファイルはそこへ、同じフォルダー構成のまま移動します。",
    "The old files are sent to the Recycle Bin.": "古いファイルはごみ箱へ送ります。",
    "The songs could not be converted: {detail}": "曲を変換できませんでした: {detail}",
    "Converted {n} song.": "{n}曲を変換しました。",
    "Converted {n} songs.": "{n}曲を変換しました。",
    "{n} failed.": "{n}曲は失敗しました。",
    "{n} skipped.": "{n}曲をスキップしました。",
    "Stopped before the end.": "最後まで終わる前に止めました。",
    "The original files were moved to {path}": "元のファイルを {path} へ移動しました。",
    "The original files were sent to the Recycle Bin.": "元のファイルをごみ箱へ送りました。",
    "The library could not be updated: {detail}": "ライブラリを更新できませんでした: {detail}",
    "ALAC and AAC need ffmpeg. Install it in Settings › Convert.":
        "ALAC と AAC には ffmpeg が必要です。設定 › 変換 でインストールしてください。",
    "Select the songs to convert first.": "先に変換する曲を選んでください。",
    "The format Library › Convert… starts with: AIFF (the default), WAV, FLAC, Apple Lossless, MP3 or AAC.":
        "ライブラリ › 変換… の初期の形式です: AIFF（既定）、WAV、FLAC、Apple Lossless、MP3、AAC。",
    "Move the old files to the backup folder (outside the library) when songs are converted. Off: they go to the Recycle Bin.":
        "曲を変換するとき、古いファイルをバックアップフォルダー（ライブラリの外）へ移します。オフにするとごみ箱へ送ります。",
    "Must be outside the library folder. Each file keeps its folder structure inside it.":
        "ライブラリフォルダーの外を指定してください。各ファイルはその中で元のフォルダー構成を保ちます。",
    "Choose a backup folder.": "バックアップフォルダーを選んでください。",
    "The backup folder must be a full path.": "バックアップフォルダーはフルパスで指定してください。",
    "The backup folder is inside the library. Choose a folder outside it.":
        "バックアップフォルダーがライブラリの中にあります。外のフォルダーを選んでください。",
    "The backup folder contains the library. Choose a folder outside it.":
        "バックアップフォルダーの中にライブラリがあります。外のフォルダーを選んでください。",
    "A file with the new name already exists": "新しい名前のファイルがすでにあります",
    "Another song would get the same new name": "別の曲が同じ新しい名前になります",
    "Needs ffmpeg to be read": "読み込みに ffmpeg が必要です",
    "This format cannot be converted": "この形式は変換できません",
    "Not a file on this PC": "このPC上のファイルではありません",
    "Not converted (stopped)": "変換していません（中止）",
    "moum deck: run Export > moum deck on this PC to relink (cues are kept; lossy formats can shift cue positions slightly).":
        "moum deck: 書き出し › この PC の moum deck を実行して再リンクしてください（キューは保たれます。非可逆形式ではキュー位置が少しずれることがあります）。",
})


# ---- Import CD (ui/cd_import_window.py, library/cdrom.py, Settings > Library > CD import) --------------------------
_CD_JA = {
    "Import CD": "CD を取り込む",
    "Import CD…": "CD を取り込む…",
    "CD import": "CD の取り込み",
    "Refresh": "更新",
    "Release": "リリース",
    "Disc": "ディスク",
    "Disc {n}": "ディスク{n}",
    "of": "/",
    "Format": "形式",
    "Secure mode": "セキュアモード",
    "Eject when done": "完了後にディスクを出す",
    "Close": "閉じる",
    "Cancel": "キャンセル",
    "Start": "開始",
    "Import again": "もう一度取り込む",
    "Done": "完了",
    "Failed": "失敗",
    "Cancelled": "キャンセル済み",
    "Artist": "アーティスト",
    "Album": "アルバム",
    "Album artist": "アルバムアーティスト",
    "Year": "年",
    "Genre": "ジャンル",
    "Track {n}": "トラック {n}",
    "Reading the disc…": "ディスクを読み取っています…",
    "Encoding…": "エンコード中…",
    "Stopping…": "中止しています…",
    "Track {i} of {n}": "トラック {i} / {n}",
    "Reading {p}%": "読み取り中 {p}%",
    "{n} audio track, {m:.0f} min": "オーディオ {n}トラック、{m:.0f}分",
    "{n} audio tracks, {m:.0f} min": "オーディオ {n}トラック、{m:.0f}分",
    "{n} data track is skipped": "データトラック {n}個は取り込みません",
    "{n} data tracks are skipped": "データトラック {n}個は取り込みません",
    "Found on MusicBrainz. Check the details before you start.":
        "MusicBrainz で見つかりました。開始する前に内容を確認してください。",
    "This disc is not on MusicBrainz. Fill in the details yourself.":
        "このディスクは MusicBrainz にありません。情報を自分で入力してください。",
    "MusicBrainz could not be reached. Fill in the details yourself.":
        "MusicBrainz に接続できませんでした。情報を自分で入力してください。",
    "This disc is not on MusicBrainz. The details come from the disc's CD-Text; check them.":
        "このディスクは MusicBrainz にありません。ディスクの CD-Text から入れた内容です。確認してください。",
    "MusicBrainz could not be reached. The details come from the disc's CD-Text; check them.":
        "MusicBrainz に接続できませんでした。ディスクの CD-Text から入れた内容です。確認してください。",
    "Online lookup is off in Settings. The details come from the disc's CD-Text; check them.":
        "オンライン検索は設定でオフです。ディスクの CD-Text から入れた内容です。確認してください。",
    "Choose image…": "画像を選択…",
    "Your file": "選んだファイル",
    "release group": "リリースグループ",
    "release": "リリース",
    "That file is not a JPEG or PNG image.": "JPEG か PNG の画像ではありません。",
    "The image is too large (over 30 MB).": "画像が大きすぎます（30 MB を超えています）。",
    "Couldn't fetch the cover art.": "ジャケット画像を取得できませんでした。",
    "No cover art found.": "ジャケット画像が見つかりません。",
    "Online lookup is off in Settings. Fill in the details yourself.":
        "設定でオンライン検索がオフになっています。情報を自分で入力してください。",
    "No CD drive was found.": "CD ドライブが見つかりません。",
    "This disc has no audio tracks.": "このディスクにはオーディオトラックがありません。",
    "The disc could not be read.": "ディスクを読み取れませんでした。",
    "CD import is available on Windows only.": "CD の取り込みは Windows でのみ利用できます。",
    "There is no disc in the drive.": "ドライブにディスクが入っていません。",
    "There is no readable disc in the drive.": "ドライブに読み取れるディスクがありません。",
    "The disc's table of contents could not be read.": "ディスクの目次（TOC）を読み取れませんでした。",
    "Data track (not imported)": "データトラック（取り込みません）",
    "Tick at least one track to import.": "取り込むトラックを1つ以上選んでください。",
    "The moum player library cannot be changed right now, so nothing can be imported.":
        "moum player のライブラリを今は変更できないため、取り込めません。",
    "The music folder cannot be used: {detail}": "音楽フォルダーを使用できません: {detail}",
    "The import stopped: {detail}": "取り込みを中断しました: {detail}",
    "Imported {n} of {t} track into the library.": "{t}トラック中 {n}トラックをライブラリに取り込みました。",
    "Imported {n} of {t} tracks into the library.": "{t}トラック中 {n}トラックをライブラリに取り込みました。",
    "Stopped: the tracks already finished were kept, nothing half-written was left.":
        "中止しました。完了したトラックは残し、書きかけのファイルは残していません。",
    "The disc could not be read any more: {detail}": "ディスクをこれ以上読み取れませんでした: {detail}",
    "{n} track failed.": "{n}トラックが失敗しました。",
    "{n} tracks failed.": "{n}トラックが失敗しました。",
    "{n} track had read errors: unreadable parts were filled with silence.":
        "{n}トラックで読み取りエラーがありました。読み取れない部分は無音で埋めました。",
    "{n} tracks had read errors: unreadable parts were filled with silence.":
        "{n}トラックで読み取りエラーがありました。読み取れない部分は無音で埋めました。",
    "Added to moum deck.": "moum deck に追加しました。",
    "another edition": "別の版",
    "Verify with AccurateRip": "AccurateRip で照合する",
    "Checks every ripped track against the checksums other people got from the same disc (AccurateRip). Needs the "
    "internet; the rip works without it.":
        "取り込んだ各トラックを、同じディスクから他の人が得たチェックサム（AccurateRip）と照合します。"
        "インターネットが必要です。照合できなくても取り込みはできます。",
    "Drive read offset (samples)": "ドライブの読み取りオフセット（サンプル）",
    "How many samples your drive's audio is shifted. AccurateRip only matches when this is right; the Import CD "
    "window's Detect button finds it with a disc that AccurateRip knows.":
        "ドライブが読み取る音声が何サンプルずれているかです。これが合っていないと AccurateRip と一致しません。"
        "CD を取り込むウィンドウの「検出」ボタンで、AccurateRip に登録のあるディスクから調べられます。",
    "How many samples your drive's audio is shifted (AccurateRip's list of drives has it). Detect finds it with a "
    "disc that AccurateRip knows.":
        "ドライブが読み取る音声が何サンプルずれているかです（AccurateRip のドライブ一覧に載っています）。"
        "「検出」は AccurateRip に登録のあるディスクから調べます。",
    "Detect": "検出",
    "Detecting the read offset…": "読み取りオフセットを検出しています…",
    "Read offset detected: {n} samples (confidence {c}).": "読み取りオフセットを検出しました: {n}サンプル（信頼度{c}）。",
    "The offset could not be detected: {detail}": "オフセットを検出できませんでした: {detail}",
    "The offset could not be found. Clean the disc, or try another one that AccurateRip knows.":
        "オフセットが見つかりませんでした。ディスクを拭くか、AccurateRip に登録のある別のディスクを試してください。",
    "AccurateRip could not be reached, so the offset cannot be detected.":
        "AccurateRip に接続できなかったため、オフセットを検出できません。",
    "This disc is not in the AccurateRip database, so the offset cannot be detected. Try a popular disc.":
        "このディスクは AccurateRip に登録がないため、オフセットを検出できません。よく知られたディスクで試してください。",
    "Accurately ripped (confidence {n})": "正確に取り込めました(信頼度{n})",
    "Not in AccurateRip database": "AccurateRip に登録がありません",
    "Mismatch": "一致しません",
    "Offset not set": "オフセット未設定",
    "Couldn't verify": "照合できませんでした",
    "AccurateRip could not be reached, so the tracks were not verified.":
        "AccurateRip に接続できなかったため、照合できませんでした。",
    "This disc is not in the AccurateRip database, so the tracks could not be verified.":
        "このディスクは AccurateRip に登録がないため、照合できませんでした。",
    "Accurately ripped (AccurateRip): {n} of {t}.": "AccurateRip で正確に取り込めたトラック: {t}曲中{n}曲。",
    "Online lookup is off in Settings, so the offset cannot be detected.":
        "設定でオンライン検索がオフのため、オフセットを検出できません。",
    "The drive's read offset is not set, so tracks that did not match cannot be judged. Set it (Detect) and import "
    "again.":
        "ドライブの読み取りオフセットが未設定のため、一致しなかったトラックは判定できません。"
        "オフセットを設定（検出）してからもう一度取り込んでください。",
    "{n} track did not match.": "{n}曲が一致しませんでした。",
    "{n} tracks did not match.": "{n}曲が一致しませんでした。",
    "{n} read error": "読み取りエラー {n}件",
    "{n} read errors": "読み取りエラー {n}件",
    "Reads every part of a track twice and reads again when the two reads differ. Slower; helps to catch read "
    "errors.":
        "トラックの各部分を2回読み取り、2回の結果が違うときはもう一度読み取ります。時間はかかりますが、読み取りエラーの検出に役立ちます。",
    "The drive could not be opened.": "ドライブを開けませんでした。",
    "The drive could not be opened to eject the disc.": "ディスクを出すためにドライブを開けませんでした。",
    "The disc could not be ejected.": "ディスクを出せませんでした。",
    "The disc was changed. Press Refresh and try again.": "ディスクが入れ替わりました。更新を押してやり直してください。",
    "This is not an audio track.": "オーディオトラックではありません。",
    "kbps": "kbps",
    "Drive": "ドライブ",
    "Rip an audio CD into the library folder, with the tags from MusicBrainz when the disc is found. Opens a "
    "window; the files are named by the folder layout in Settings › Library.":
        "音楽 CD をライブラリフォルダーに取り込みます。ディスクが見つかれば MusicBrainz のタグを使います。"
        "ウィンドウが開きます。ファイル名は 設定 › ライブラリ のフォルダー構成に従います。",
    "CD import format": "CD 取り込みの形式",
    "The file type of ripped tracks: AIFF (the default), WAV, FLAC, Apple Lossless, MP3 or AAC. You can also pick "
    "it in the Import CD window.":
        "取り込んだトラックのファイル形式: AIFF（既定）、WAV、FLAC、Apple Lossless、MP3、AAC。"
        "CD を取り込むウィンドウでも選べます。",
    "CD import bitrate": "CD 取り込みのビットレート",
    "Quality of MP3 and AAC files.": "MP3 と AAC ファイルの音質です。",
    "CD import secure mode": "CD 取り込みのセキュアモード",
    "CD import eject": "CD 取り込み後に取り出す",
    "Eject the disc when the import is done.": "取り込みが終わったらディスクを出します。",
}
for _k, _v in _CD_JA.items():
    JA.setdefault(_k, _v)

# Convert: labels (everything is translated in Japanese now)
JA.update({
    "Convert": "変換", "Convert…": "変換…", "Destination": "保存先", "Back up originals": "元のファイルをバックアップ",
    "Backup folder": "バックアップフォルダー", "Choose…": "選択…", "Open backup folder": "バックアップフォルダーを開く",
    "kbps": "kbps", "Same as source": "元と同じ", "{d}-bit": "{d}ビット", "Open": "開く",
    "Convert: default format": "変換: 既定の形式", "Convert: back up originals": "変換: 元のファイルをバックアップ",
    "Songs to convert": "変換する曲", "Quality": "品質",
    "Back up originals outside the library": "元のファイルをライブラリの外にバックアップ",
    "Choose backup folder": "バックアップフォルダーを選択", "Convert format": "変換の形式",
    "Already in this format": "すでにこの形式です", "The file is missing": "ファイルが見つかりません",
    "Playing now": "再生中",
    "Resize sidebar": "サイドバーの幅", "Resize Up next": "「次に再生」の幅",
    "Drag to resize the sidebar. Double-click to reset.": "ドラッグでサイドバーの幅を変更します。ダブルクリックで元の幅に戻します。",
    "Drag to resize Up next. Double-click to reset.": "ドラッグで 「次に再生」の幅を変更します。ダブルクリックで元の幅に戻します。",
})


# ==== Y: the full Japanese UI (labels, menus, headings, buttons, column headers ...) =========================
# Style: concise, like the Japanese Apple Music / iTunes. Proper nouns and format names stay as they are (i18n.SAME).
JA.update({
    # ---- menu bar and menus ----
    "File": "ファイル", "Edit": "編集", "View": "表示", "Controls": "コントロール", "Help": "ヘルプ",
    "Add folder…": "フォルダーを追加…", "Add files…": "ファイルを追加…", "Import iTunes library…": "iTunes ライブラリを取り込む…",
    "Import CD…": "CD を取り込む…", "Import from moum deck…": "moum deck から取り込む…",
    "Export library…": "ライブラリを書き出す…", "Export again…": "もう一度書き出す…",
    "Show in folder": "フォルダーで表示", "Settings…": "設定…", "Exit": "終了",
    "Edit properties…": "プロパティを編集…", "Find": "検索", "Select all": "すべて選択", "Copy": "コピー",
    "Remove from library": "ライブラリから外す", "Merge artist names…": "アーティスト名を統一…",
    "Organise files…": "ファイルを整理…", "Convert…": "変換…", "Write tags to files…": "タグをファイルに書き込む…", "{n} song whose tags are not in its file yet is listed first.": "まだファイルに書き込まれていない{n}曲を先頭に並べています。", "{n} songs whose tags are not in their files yet are listed first.": "まだファイルに書き込まれていない{n}曲を先頭に並べています。",
    "Find duplicates…": "重複を探す…", "Find missing files…": "見つからないファイルを探す…",
    "Find missing covers…": "ジャケットのないアルバムを探す…", "Complete missing tags…": "足りないタグを補う…",
    "Show queue": "キューを表示", "Dark mode": "ダークモード", "Zoom in": "拡大", "Zoom out": "縮小",
    "Actual size": "実際のサイズ", "Mini player": "ミニプレーヤー", "Play": "再生", "Pause": "一時停止",
    "Next": "次へ", "Previous": "前へ", "Shuffle": "シャッフル", "Repeat": "リピート",
    "Repeat off": "リピートしない", "Repeat all": "全曲をリピート", "Repeat one": "1曲をリピート",
    "Volume up": "音量を上げる", "Volume down": "音量を下げる", "Seek back": "巻き戻す", "Seek forward": "早送り",
    "Keyboard shortcuts": "キーボードショートカット", "Third-party notices": "サードパーティの通知",
    "About moum player": "moum player について", "Open startup log folder": "起動ログのフォルダーを開く",
    "Copy last startup timings": "直近の起動タイミングをコピー", "Refresh library": "ライブラリを更新",
    "Songs": "曲", "Albums": "アルバム", "Artists": "アーティスト", "Playlists": "プレイリスト",
    # ---- sidebar, page headings, lists ----
    "LIBRARY": "ライブラリ", "PLAYLISTS · FROM DECK": "プレイリスト · DECK から", "SOURCES": "購入元",
    "Other": "その他", "NOW PLAYING": "再生中", "Up next": "キュー", "Clear": "消去",
    "{n} song": "{n}曲", "{n} songs": "{n}曲", "{n:,} song": "{n:,}曲", "{n:,} songs": "{n:,}曲",
    "{n:,} album": "{n:,}枚のアルバム", "{n:,} albums": "{n:,}枚のアルバム",
    "{n:,} artist": "{n:,}組のアーティスト", "{n:,} artists": "{n:,}組のアーティスト",
    "{n:,} playlist": "{n:,}件のプレイリスト", "{n:,} playlists": "{n:,}件のプレイリスト",
    "{n:,} file": "{n:,}ファイル", "{n:,} files": "{n:,}ファイル",
    "{n:,} group": "{n:,}グループ", "{n:,} groups": "{n:,}グループ",
    "{n} h": "{n}時間", "{n} min": "{n}分", "{n} s": "{n}秒",
    "{shown} of {total}": "{total}中 {shown}曲", "{done} of {total}": "{total} 中 {done}",
    "(No album)": "(アルバムなし)", "(Unknown artist)": "(不明なアーティスト)", "Artist: {name}": "アーティスト: {name}",
    "Read-only": "読み取り専用", "Mixed": "複数の値", "Album": "アルバム",
    "No results": "見つかりません", "Back to albums": "アルバムに戻る", "Columns": "表示項目",
    "No music yet": "曲がありません", "Your library is empty": "ライブラリは空です",
    "Grid": "グリッド", "List": "リスト", "Clear search": "検索をクリア", "More": "その他",
    "Add folder…": "フォルダーを追加…", "Import from moum deck": "moum deck から取り込む",
    "Newest first": "新しい順", "Oldest first": "古い順", "Name (A–Z)": "名前順",
    "TITLE": "タイトル", "ARTIST": "アーティスト", "ALBUM": "アルバム", "TIME": "時間", "BPM": "BPM", "KEY": "キー",
    "SOURCE": "購入元", "ADDED": "追加日", "LABEL": "レーベル", "CAT#": "カタログ番号", "PURCHASED": "購入日",
    "PRICE": "価格", "Source": "購入元", "Added": "追加日", "Catalog #": "カタログ番号", "Purchased": "購入日",
    "Price": "価格", "Cue {i}": "キュー {i}",
    "PLAYS": "再生回数", "LAST PLAYED": "最終再生日", "SKIPS": "スキップ", "Plays": "再生回数",
    "Last played": "最終再生日", "Skips": "スキップ回数",
    "Play next": "次に再生", "Add to queue": "キューに追加", "Edit album info…": "アルバム情報を編集…",
    "Change artwork": "ジャケットを選択", "Find cover online…": "ジャケットをオンラインで探す…",
    "Go to album": "アルバムへ移動", "Go to artist": "アーティストへ移動", "Fix garbled tags…": "文字化けを直す…",
    "Edit album": "アルバムを編集", "Edit properties": "プロパティを編集",
    "Add folder": "フォルダーを追加", "Add files": "ファイルを追加", "Import iTunes library": "iTunes ライブラリを取り込む",
    "moum deck library": "moum deck のライブラリ", "Library folder": "ライブラリフォルダー",
    "Locate ffmpeg": "ffmpeg の場所を指定",
    # ---- play bar, mini player, window ----
    "Play / Pause (Space)": "再生 / 一時停止 (スペース)", "Seek (← →)": "シーク (← →)", "Seek": "シーク",
    "Volume": "音量", "Output device": "出力デバイス", "Output device: {name}": "出力デバイス: {name}",
    "System default": "システムの既定", "Settings": "設定", "Settings (Ctrl ,)": "設定 (Ctrl ,)",
    "Mini player (Ctrl M)": "ミニプレーヤー (Ctrl M)", "Queue": "キュー", "Nothing playing": "再生中の曲はありません",
    "Display size (Ctrl + / Ctrl − / Ctrl 0)": "表示サイズ (Ctrl + / Ctrl − / Ctrl 0)",
    "Drag to reorder. Alt Up / Alt Down moves, Delete removes, Enter plays.":
        "ドラッグで並べ替えます。Alt ↑ / Alt ↓ で移動、Delete で削除、Enter で再生します。",
    "Keep on top": "最前面に表示", "Keep on top: on": "最前面に表示: オン", "Keep on top: off": "最前面に表示: オフ",
    "Full player": "フルプレーヤー", "Full player (Ctrl M)": "フルプレーヤー (Ctrl M)",
    "Close mini player": "ミニプレーヤーを閉じる", "Close": "閉じる", "moum player mini player": "moum player ミニプレーヤー",
    "Minimise": "最小化", "Maximise": "最大化", "Restore down": "元のサイズに戻す", "moum player is starting": "moum player を起動しています",
    "moum player logo": "moum player のロゴ", "Notification": "通知", "Drop to import": "ドロップして取り込む",
    "Opening library": "ライブラリを開いています", "Opening library…": "ライブラリを開いています…",
    "Reading moum deck database": "moum deck のデータベースを読み込んでいます", "Reading moum deck's library…": "moum deck のライブラリを読み込んでいます…", "moum deck's library could not be read: {detail}. Close moum deck, then change a setting here or open Export library again to try again.": "moum deck のライブラリを読み込めませんでした: {detail}。moum deck を閉じてから、ここで設定を変えるか、書き出しを開き直すと、もう一度読み込みます。", "Checking {n} files": "{n}ファイルを確認しています",
    "Loading artwork": "ジャケットを読み込んでいます", "Ready": "準備完了",
    "moum deck · connected": "moum deck：つながっています", "moum deck · in use": "moum deck：使用中",
    "moum deck · not found": "moum deck：見つかりません", "moum deck · cannot read": "moum deck：読めません",
    "MOUM DECK DB · LOOKING…": "MOUM DECK DB · 確認中…", "MOUM DECK DB · CONNECTED": "MOUM DECK DB · 接続済み",
    "MOUM DECK DB · NOT FOUND": "MOUM DECK DB · 見つかりません", "MOUM DECK DB · LOCKED": "MOUM DECK DB · 使用中",
    "MOUM DECK DB · ERROR": "MOUM DECK DB · エラー",
    "Connected": "接続済み", "Not found": "見つかりません", "In use by moum deck": "moum deck が使用中", "Cannot be read": "読み込めません",
    "Retry": "再試行", "Skip": "スキップ", "Selected: {name}": "選択中: {name}",
    "{name}: on": "{name}: オン", "{name}: off": "{name}: オフ",
    # ---- common buttons ----
    "Cancel": "キャンセル", "Done": "完了", "Save": "保存", "Remove": "削除", "Back": "戻る", "Stop": "停止",
    "Open…": "開く…", "Open {name}": "{name} を開く", "Check now": "今すぐ点検", "Fix": "修正", "Fix {n}": "{n}件を修正",
    "Save {n}": "{n}件を保存", "Write": "書き込む", "Write {n}": "{n}件を書き込む", "Restore": "元に戻す",
    "Restore {n}": "{n}件を元に戻す", "Undo {t}": "{t} の書き込みを元に戻す", "Merge": "統一", "Merge {n}": "{n}件を統一",
    "Merge {name}": "{name} を統一", "Move": "移動", "Move {n}": "{n}件を移動", "Hide {name}": "{name} を非表示",
    "Locate": "場所を指定", "Locate…": "場所を指定…", "Locate {name}": "{name} の場所を指定", "Relink": "場所を付け直す",
    "Hide": "非表示", "Search folder": "フォルダーを検索", "Search folder…": "フォルダーを検索…",
    "Select none": "選択解除", "Cancelling…": "キャンセルしています…", "Look up": "検索", "Look up online": "オンラインで検索",
    "File name": "ファイル名", "Install…": "インストール…", "Import…": "取り込む…", "Find…": "探す…", "Preview…": "プレビュー…",
    "Refresh now": "今すぐ更新", "Rescan now": "今すぐ再スキャン", "Retry now": "今すぐ再試行", "Export now…": "今すぐ書き出す…",
    "Rescanning…": "再スキャンしています…", "Rescanning… {progress}": "再スキャンしています… {progress}",
    "Change…": "変更…", "Choose…": "選択…", "Open": "開く",
    # ---- edit dialog, write tags ----
    "Also write tags to file": "タグもファイルに書き込む", "Write tags to files?": "タグをファイルに書き込みますか?",
    "Write tags": "タグを書き込む", "Write tags to files": "タグをファイルに書き込む", "Use suggestions": "候補を使う",
    "Change artwork…": "ジャケットを変更…", "FILE": "ファイル", "BPM · KEY": "BPM · キー",
    "Fix garbled tags": "文字化けを直す", "Edit properties…": "プロパティを編集…",
    "{n} to look at": "見てほしいもの {n}件", "Library check": "ライブラリの点検", "Checking…": "点検中…",
    "Not checked yet": "まだ点検していません", "Nothing to look at": "問題なし", "Library check · checking…": "ライブラリの点検：点検中…",
    "Library check · not yet": "ライブラリの点検：まだ", "Library check · OK": "ライブラリの点検：問題なし",
    "Library check · {n} to look at": "ライブラリの点検：{n}件", "Open {name}": "{name} を開く",
    "Missing files": "見つからないファイル", "Duplicates": "重複", "Garbled tags": "文字化けしたタグ",
    "Artist name variants": "アーティスト名の表記揺れ", "Albums without a cover": "ジャケットのないアルバム",
    "Artist names": "アーティスト名", "Missing tags": "足りないタグ", "Covers": "ジャケット", "Updates": "アップデート",
    "Merge artist names": "アーティスト名を統一",
    "{n} spelling": "{n}通りの表記", "{n} spellings": "{n}通りの表記",
    "{n:,} file to move": "移動するファイル {n:,}個", "{n:,} files to move": "移動するファイル {n:,}個",
    "{n:,} album without a cover": "ジャケットのないアルバム {n:,}枚", "{n:,} albums without a cover": "ジャケットのないアルバム {n:,}枚",
    "Find missing covers": "ジャケットのないアルバムを探す", "Find duplicates": "重複を探す",
    "Find missing files": "見つからないファイルを探す", "Organise files": "ファイルを整理",
    "Complete missing tags": "足りないタグを補う",
    # ---- import ----
    "Import": "取り込み", "Importing": "取り込み中", "Import {n:,} song": "{n:,}曲を取り込む", "Import {n:,} songs": "{n:,}曲を取り込む",
    "Add to moum deck": "moum deck に追加", "Nothing to import": "取り込むものがありません", "No music files found": "音楽ファイルが見つかりません",
    "Copy to": "コピー先", "Reading files…": "ファイルを読み込んでいます…", "Reading the iTunes library…": "iTunes ライブラリを読み込んでいます…",
    "Copying and organising": "コピーして整理しています", "Adding to the library": "ライブラリに追加しています",
    "Save to (library folder)": "保存先 (ライブラリフォルダー)", "Repair garbled tags": "文字化けしたタグを修復",
    "Import cancelled": "取り込みをキャンセルしました", "{n:,} song added": "{n:,}曲を追加しました", "{n:,} songs added": "{n:,}曲を追加しました",
    "Import finished": "取り込み完了", "+ {n} more": "ほか {n}件",
    "{count} music file found": "音楽ファイル {count}件が見つかりました", "{count} music files found": "音楽ファイル {count}件が見つかりました",
    "Copying · {done} of {total}": "コピー中 · {total} 中 {done}", "Adding · {done} of {total}": "追加中 · {total} 中 {done}",
    "Something went wrong": "問題が発生しました", "Cancelled": "キャンセルしました",
    "IMPORT FROM": "取り込み元", "FOUND": "見つかった数", "NOT IMPORTED": "取り込まないもの", "SKIPPED": "スキップ",
    "GARBLED TAGS": "文字化けしたタグ", "FAILED": "失敗", "NOT SAVED": "保存できなかったもの", "MOUM DECK": "MOUM DECK",
    "NOT IN LIBRARY": "ライブラリにないファイル", "IMPORTED": "追加した曲",
    "FROM": "取得元", "SIZE": "サイズ", "LICENCE": "ライセンス", "SAVED TO": "保存先",
    "Keep in place": "今の場所のまま", "Copy and organise": "コピーして整理",
    "{n} file was copied into {path} but is not in moum player's library, e.g. {name}. Import that folder again "
    "(Keep in place) to add it.":
        "{n}個のファイルは {path} にコピーされましたが、moum player のライブラリに入っていません（例: {name}）。"
        "そのフォルダーを「今の場所のまま」でもう一度取り込むと追加されます。",
    "{n} files were copied into {path} but are not in moum player's library, e.g. {name}. Import that folder again "
    "(Keep in place) to add them.":
        "{n}個のファイルは {path} にコピーされましたが、moum player のライブラリに入っていません（例: {name}）。"
        "そのフォルダーを「今の場所のまま」でもう一度取り込むと追加されます。",
    "Artist / Album / 01 Title": "アーティスト / アルバム / 01 タイトル", "Artist / Album / Title": "アーティスト / アルバム / タイトル",
    "Artist - Album / 01 Title": "アーティスト - アルバム / 01 タイトル",
    # ---- ffmpeg ----
    "Install ffmpeg": "ffmpeg をインストール", "for M4A and ALAC files": "M4A と ALAC を再生するために", "Install": "インストール",
    "Installing ffmpeg": "ffmpeg をインストール中", "Downloading…": "ダウンロード中…", "ffmpeg is ready": "ffmpeg の準備ができました",
    "M4A and ALAC files can be played": "M4A と ALAC を再生できます", "ffmpeg was not installed": "ffmpeg をインストールしませんでした",
    "Play “{title}”": "「{title}」を再生", "Try again": "もう一度試す",
    # ---- export ----
    "Export library": "ライブラリを書き出す", "Export": "書き出し", "Export to folder": "書き出し先のフォルダー", "Save export as": "書き出しファイルの保存先",
    "under a minute": "1分未満", "about {n} min": "約{n}分", "about {n} h": "約{n}時間", "{t} left": "残り {t}", "— left": "残り —",
    "moum deck on this PC": "この PC の moum deck", "to {name}": "{name} へ", "the folder": "フォルダー", "a folder": "フォルダー",
    "Update moum deck…": "moum deck を更新…", "Write to moum deck": "moum deck に書き込む", "Cancel export": "書き出しを中止",
    "moum deck is open": "moum deck が開いています", "FORMAT": "形式", "Whole library": "ライブラリ全体", "Playlists only": "プレイリストのみ",
    "SONGS": "曲", "DESTINATION": "書き出し先", "PURPOSE": "用途", "SYNC": "同期", "FOLDERS": "フォルダー", "INCLUDE": "含める項目",
    "SUMMARY": "概要", "To copy": "コピーするもの", "Time": "時間", "CHANGES": "変更内容", "SAVE TO": "保存先",
    "Remove the \"[moum player] ...\" note an earlier version added to the comments":
        "以前の版がコメントに追加した「[moum player] …」のメモを削除する",
    "Also write label, catalog number, source and purchase into the comment":
        "レーベル、カタログ番号、購入元、購入情報もコメントに書き込む",
    "{n:,} change": "{n:,}件の変更", "{n:,} changes": "{n:,}件の変更", "Forget": "忘れる",
    "Write {n:,} song into moum deck?": "{n:,}曲を moum deck に書き込みますか?", "Write {n:,} songs into moum deck?": "{n:,}曲を moum deck に書き込みますか?",
    "Copying music and artwork": "音楽とジャケットをコピーしています", "Removing songs no longer chosen": "選ばれなくなった曲を削除しています",
    "Writing playlists and analysis": "プレイリストと解析値を書き込んでいます", "Finishing": "仕上げています",
    "Writing to moum deck": "moum deck に書き込んでいます", "Writing the file": "ファイルを書き出しています",
    "Verifying copied files": "コピーしたファイルを確認しています",
    "{a} of {b} files · {c} of {d}": "{b}ファイル中 {a} · {d} 中 {c}",
    "Export cancelled": "書き出しを中止しました", "{name} is up to date": "{name} は最新です", "Hide log": "ログを隠す", "Show log": "ログを表示",
    "Export failed": "書き出しに失敗しました", "Sources": "購入元", "Selected · {n}": "選択中 · {n}",
    "Unchanged": "変更なし", "{size} free after export": "書き出し後の空き {size}", "{size} free": "空き {size}",
    "Changed": "変更あり", "Not in deck": "deck にない", "Moved": "移動", "Add and update": "追加と更新", "Mirror": "ミラー",
    "New": "新規", "Removed": "削除", "{n} files copied": "{n}ファイルをコピー", "{n} unchanged": "{n}ファイルは変更なし",
    "{n} removed": "{n}ファイルを削除", "moum deck is updated": "moum deck を更新しました", "{name} is ready": "{name} を作成しました",
    "{n} files copied.": "{n}ファイルをコピーしました。",
    ".": "。", ", ": "、", "Choose folder…": "フォルダーを選択…",
    "Verify files after copying": "コピー後にファイルを確認する", "Eject when finished": "完了したら取り出す",
    "DJ USB": "DJ 用 USB", "Backup": "バックアップ", "Another PC": "別の PC",
    "Music files": "音楽ファイル", "FLAC, MP3, M4A, WAV, AIFF, OGG": "FLAC, MP3, M4A, WAV, AIFF, OGG", "Artwork": "ジャケット", "Album covers": "アルバムのジャケット",
    "From moum deck": "moum deck から", "moum deck analysis": "moum deck の解析値", "BPM, key, cues, beat grid": "BPM、キー、キュー、ビートグリッド",
    "Library edits": "ライブラリの編集内容", "Properties and sources changed here": "ここで変えたプロパティと購入元",
    "Library database & settings": "ライブラリのデータベースと設定", "Needed to open the library on another PC": "別の PC でライブラリを開くのに必要です",
    "USB drive": "USB ドライブ", "External drive": "外付けドライブ", "Folder": "フォルダー", "System drive": "システムドライブ", "Drive": "ドライブ",
    "Not exported yet": "未書き出し", "Any folder": "任意のフォルダー", "rekordbox XML": "rekordbox XML", "Traktor NML": "Traktor NML",
    "moum deck USB": "moum deck USB", "Artist › Album": "アーティスト › アルバム", "moum deck layout": "moum deck の並び",
    "Same as library": "ライブラリと同じ",
    # ---- settings ----
    "General": "一般", "Library": "ライブラリ", "Tags": "タグ", "Online": "オンライン", "Advanced": "詳細",
    "Language": "言語", "Theme": "テーマ", "Light": "ライト", "Dark": "ダーク", "Display size": "表示サイズ",
    "Open at sign-in": "サインイン時に開く", "Show splash screen": "起動画面を表示", "Close button": "閉じるボタン",
    "Keep playing in tray": "トレイで再生を続ける", "Quit": "終了", "Add music": "曲を追加", "iTunes / Music library": "iTunes / ミュージックのライブラリ",
    "Watch folders": "フォルダーを監視", "File types": "ファイル形式", "Rescan library": "ライブラリを再スキャン",
    "Add imported folders to moum deck": "取り込んだフォルダーを moum deck に追加", "Songs outside the library folder": "ライブラリフォルダー外の曲",
    "moum deck folders": "moum deck のフォルダー", "Check the library regularly": "ライブラリを定期的に点検",
    "Write changes into the music files": "変更内容を音楽ファイルに書き込む", "Look up covers and tags online": "ジャケットとタグをオンラインで検索",
    "Check for updates": "アップデートを確認", "Show BPM and key": "BPM とキーを表示", "Estimate missing BPM": "足りない BPM を推定",
    "Show cue points": "キューポイントを表示", "Show deck playlists": "deck のプレイリストを表示", "Refresh when moum deck closes": "moum deck を閉じたら更新",
    "Exclusive mode": "排他モード", "Gapless playback": "ギャップレス再生", "Volume levelling": "音量の均一化", "Resume where I left off": "前回の続きから再生",
    "Crossfade": "クロスフェード", "Off": "オフ", "Track": "トラック", "Default destination": "既定の書き出し先", "Default purpose": "既定の用途",
    "Licences": "ライセンス", "Keyboard": "キーボード", "Folder layout": "フォルダー構成", "Convert": "変換", "CD import": "CD 取り込み",
    "Third-party notices text": "サードパーティの通知(本文)",
    "Play / pause": "再生 / 一時停止", "Seek 5 s": "5秒シーク", "Select": "選択", "Play selected": "選択した曲を再生", "Search": "検索",
    "Views": "表示切り替え", "Next / previous": "次へ / 前へ", "Menus": "メニュー", "Space": "スペース",
})

# ---- Y (2): more labels ----
JA.update({
    "Playback": "再生",
})

# ---- Y (3): control names read by screen readers / shown as tooltips ----
JA.update({
    "Format": "形式", "Scope": "対象", "Mode": "モード", "Layout": "並び",
})

# ---- Y (4): export preview ----
JA.update({
    "… {n} more moved songs": "… ほか移動した曲 {n}曲", "… {n} more": "… ほか {n}件",
})

# ---- Y (5): review fixes ----
JA.update({
    "Show": "表示", "More": "その他", "All files": "すべてのファイル", "Images": "画像", "Music": "ミュージック",
    "Audio": "オーディオ", "iTunes / Music library": "iTunes / ミュージックのライブラリ",
    "Traktor collection": "Traktor コレクション", "SQLite": "SQLite",
})

# ---- Y (6): wording (review) ----
JA.update({
    "Third-party notices": "サードパーティのライセンス表記",
    "Not exported yet": "まだ書き出していません", "Not in deck": "moum deck にない",
    "Change artwork": "ジャケットを変更",
})

# ---- user-defined purchase sources ----
JA.update({
    "Manage sources…": "購入元を管理…", "Purchase sources": "購入元",
    "Where your songs were bought: shown in the sidebar and in Edit properties. Add your own, hide the ones you do "
    "not use. Hiding keeps each song's source; deleting asks where its songs go.":
        "曲を購入した場所です。サイドバーと「プロパティを編集」に表示されます。自分の購入元を追加したり、使わないものを非表示にできます。"
        "非表示にしても各曲の購入元は残ります。削除するときは、その曲の移動先を選びます。",
    "+ Add…": "+ 追加…", "Add a source": "購入元を追加",
    "Add a purchase source of your own and use it for these songs.": "自分の購入元を追加して、これらの曲に設定します。",
    "New source name": "新しい購入元の名前", "Add": "追加", "hidden": "非表示", "built-in": "標準",
    "{n} song": "{n}曲", "{n} songs": "{n}曲", "Move up": "上へ", "Move down": "下へ", "Rename": "名前を変更",
    "Delete": "削除",
    "Show this source in the sidebar and in Edit properties.": "この購入元をサイドバーと「プロパティを編集」に表示します。",
    "Hide this source from the sidebar and from Edit properties. Its songs keep it.":
        "この購入元をサイドバーと「プロパティを編集」から隠します。曲の購入元は残ります。",
    "The names of the built-in sources cannot be changed.": "標準の購入元の名前は変更できません。",
    "Built-in sources cannot be deleted. Hide it instead.": "標準の購入元は削除できません。非表示にしてください。",
    "Move {n} song to…": "{n}曲の移動先…", "Move {n} songs to…": "{n}曲の移動先…", "No source": "購入元なし",
    "no source": "購入元なし",
    "Deleted “{name}”. {n} song moved to {to}.": "「{name}」を削除しました。{n}曲を {to} に移しました。",
    "Deleted “{name}”. {n} songs moved to {to}.": "「{name}」を削除しました。{n}曲を {to} に移しました。",
})

JA.update({
    "The source needs a name.": "購入元の名前を入力してください。",
    "The name is longer than {n} characters.": "名前は {n}文字以内にしてください。",
    "There is already a source named “{name}”.": "「{name}」という購入元はすでにあります。",
    "The built-in sources cannot be renamed or deleted. Hide them instead.": "標準の購入元は名前の変更も削除もできません。非表示にしてください。",
    "That source no longer exists.": "その購入元はもうありません。",
})

# ---- sidebar icons, the collapsible sidebar, purchase source icons ----
JA.update({
    "Collapse sidebar": "サイドバーをたたむ", "Expand sidebar": "サイドバーを広げる",
    "Collapse sidebar (Ctrl Alt S)": "サイドバーをたたむ (Ctrl Alt S)", "Expand sidebar (Ctrl Alt S)": "サイドバーを広げる (Ctrl Alt S)",
    "Sidebar": "サイドバー",
    "Choose a PNG, JPEG, SVG or ICO image.": "PNG、JPEG、SVG、ICO のいずれかの画像を選んでください。",
    "The image is larger than {n} MB.": "画像が {n} MB を超えています。",
    "That image could not be read.": "その画像を読み込めませんでした。",
    "Store": "ストア", "Download": "ダウンロード", "Vinyl record": "レコード", "Cassette": "カセット",
    "Gift": "ギフト", "Cloud": "クラウド",
    "The icon now in use": "現在のアイコン",
    "PNG, JPEG, SVG or ICO, up to {n} MB. A copy is kept in moum player's own folder.":
        "PNG、JPEG、SVG、ICO（{n} MB まで）。コピーを moum player 専用のフォルダーに保存します。",
    "Choose image…": "画像を選択…",
    "Use an image of your own as this source's icon.": "お持ちの画像をこの購入元のアイコンにします。",
    "Remove icon": "アイコンを外す",
    "Go back to the default icon for this source.": "この購入元の標準のアイコンに戻します。",
    "Choose an icon image": "アイコンの画像を選択",
    "Change the icon of {source}": "{source} のアイコンを変更",
})

# ---- Look up album info (library/album_lookup.py, ui/album_lookup_panel.py) ----
JA.update({
    "AccurateRip check skipped: online lookup is off.": "AccurateRip の照合は行いませんでした（オンライン検索がオフです）。",
    "Album info": "アルバム情報",
    "Look up album info": "アルバム情報を調べる",
    "Look up the albums of your library on MusicBrainz and compare their titles, artists, year, genre, label and track "
    "numbers with what you have. You choose what to take over. moum deck is not changed.":
        "ライブラリのアルバムを MusicBrainz で調べ、タイトル・アーティスト・年・ジャンル・レーベル・トラック番号を今の内容と比べます。"
        "取り込む項目は自分で選べます。moum deck は変更しません。",
    "Look up info of the selected albums online…": "選択したアルバムの情報をオンラインで調べる…",
    "Look up info of all albums online…": "すべてのアルバムの情報をオンラインで調べる…",
    "Look up album info online…": "アルバム情報をオンラインで調べる…",
    "Finds this album on MusicBrainz and shows what would change. Tick what you want to take over. Only the album and "
    "artist names (and the barcode or release id, if the files have one) are sent to MusicBrainz, and only the "
    "release's barcode to iTunes and Deezer for the song titles. When MusicBrainz has nothing that fits, a few song "
    "titles are asked there too, and iTunes and Deezer are searched by album and artist name.":
        "このアルバムを MusicBrainz で探し、変わる内容を表示します。取り込みたい項目にチェックを入れてください。"
        "MusicBrainz に送信するのはアルバム名とアーティスト名（ファイルにあればバーコードかリリース ID）だけで、"
        "曲名のために iTunes と Deezer に送信するのはリリースのバーコードだけです。MusicBrainz に合うものがないときは、"
        "曲名をいくつかそちらにも問い合わせ、iTunes と Deezer をアルバム名とアーティスト名で検索します。",
    "High confidence": "一致度 高", "Medium confidence": "一致度 中", "Low confidence": "一致度 低",
    "No close match. Check the possible matches below before choosing one.":
        "近い一致はありません。下の候補は可能性のあるものです。内容を確認してから選んでください。",
    "Searched: MusicBrainz, iTunes and Deezer.": "検索先: MusicBrainz、iTunes、Deezer。",
    "Some requests failed ({detail}), so this list may be incomplete. Press Try again.":
        "一部の問い合わせが失敗しました（{detail}）。この一覧は不完全かもしれません。「もう一度試す」を押してください。",
    "Data from {store}, not MusicBrainz": "{store} のデータ（MusicBrainz ではありません）",
    "Found by the song titles": "曲名から検索",
    "Found by the release id in the files": "ファイルのリリース ID で一致",
    "Best match": "最有力",
    "edited by you": "自分で編集済み",
    "Song title source": "曲名の取得元",
    "Song titles are as written on {source}.": "曲名は {source} の表記です。",
    "Song titles already in the files are kept. Tick to replace.":
        "ファイルにある曲名はそのまま残します。置き換えるときはチェックを入れてください。",
    "Tick song titles by default": "曲名に最初からチェックを入れる",
    "When on, changed song titles are ticked in the album info comparison, so they are replaced when you apply. "
    "Titles you edited by hand stay unticked, unless they are empty.":
        "オンにすると、アルバム情報の比較で、変わる曲名に最初からチェックが入ります(反映すると置き換わります)。"
        "自分で編集した曲名は、空でなければチェックされません。",
    "Changed song titles are ticked from the start. Untick the ones you want to keep.":
        "変わる曲名に最初からチェックが入っています。残すときはチェックを外してください。",
    "Tick the album name by default": "アルバム名に最初からチェックを入れる",
    "When on, a changed album name is ticked in the album info comparison, so it is replaced when you apply. "
    "An album name you edited by hand stays unticked, unless it is empty.":
        "オンにすると、アルバム情報の比較で、変わるアルバム名に最初からチェックが入ります(反映すると置き換わります)。"
        "自分で編集したアルバム名は、空でなければチェックされません。",
    "Album names already in the files are kept. Tick to replace.":
        "ファイルにあるアルバム名はそのまま残します。置き換えるときはチェックを入れてください。",
    "Changed album names are ticked from the start.": "変わるアルバム名に最初からチェックが入っています。",
    "MusicBrainz has no album details for this release.": "このリリースにはアルバムの詳細情報がありません。",
    "(No title)": "(曲名なし)",
    "{n} song already matches.": "{n}曲はすでに一致しています。",
    "{n} songs already match.": "{n}曲はすでに一致しています。",
    "{n} song has no matching track in this release and keeps its details.":
        "{n}曲はこのリリースに対応するトラックがないため、そのままにします。",
    "{n} songs have no matching track in this release and keep their details.":
        "{n}曲はこのリリースに対応するトラックがないため、そのままにします。",
    "Album {i} of {n}": "アルバム {i} / {n}",
    "Apply": "適用", "Apply and next": "適用して次へ",
    "The tags inside the files are rewritten, and the MusicBrainz release id is stored in them, so a later lookup is "
    "exact. The moum deck database is not changed.":
        "ファイル内のタグを書き換え、MusicBrainz のリリース ID も保存します。次回からの検索が正確になります。moum deck のデータベースは変更しません。",
    "{n} release found. Check it and choose what to take over.": "{n}件のリリースが見つかりました。内容を確認して、取り込む項目を選んでください。",
    "{n} releases found. Check the best one and choose what to take over.":
        "{n}件のリリースが見つかりました。最有力のものを確認して、取り込む項目を選んでください。",
    "No release found for this album.": "このアルバムに一致するリリースが見つかりませんでした。",
    "Updated the info of {n} song in moum player.": "{n}曲の情報を moum player で更新しました。",
    "Updated the info of {n} songs in moum player.": "{n}曲の情報を moum player で更新しました。",
    "Writing {i} of {n}…": "{i} / {n}を書き込み中…",
    "{n} track": "{n}トラック", "{n} tracks": "{n}トラック",
    "Putting the old tags back…": "元のタグを書き戻しています…",
    "{n} file(s) were not put back: their tags changed after the lookup.":
        "{n}個のファイルは元に戻せませんでした（検索後にタグが変更されています）。",
})

JA.update({
    "{n} disc": "{n}枚組", "{n} discs": "{n}枚組",
    "Total": "総数", "Total discs": "ディスク総数",
})

JA.update({
    "{counts} track": "{counts}曲", "{counts} tracks": "{counts}曲",
    "+{n} identical edition": "同一のエディション +{n}件", "+{n} identical editions": "同一のエディション +{n}件",
})

JA.update({
    "~{size}": "約{size}", "Higher quality": "より高画質",
})

JA.update({
    "Promotion": "プロモーション盤", "Bootleg": "ブートレグ", "Pseudo-release": "疑似リリース",
    "Withdrawn": "回収", "Cancelled release": "中止",
})

JA.update({
    # Open at sign-in / tray / Watch folders / Check for updates
    "Not available: this computer has no system tray (notification area) to keep moum player in.":
        "このパソコンには、moum player を置いておくシステムトレイ(通知領域)がないため、使えません。",
    "Not available: opening at sign-in is not supported on this system.":
        "このシステムではサインイン時の起動に対応していないため、使えません。",
    "Start moum player when you sign in.": "サインインしたときに moum player を起動します。",
    "Start moum player when you sign in to your Mac.": "Mac にサインインしたときに moum player を起動します。",
    "Start minimized at sign-in": "サインイン時は最小化して起動",
    "When moum player opens at sign-in, keep it in the tray (or minimized if the tray is off).":
        "サインイン時に起動したときは、ウィンドウを出さずにトレイに置きます(トレイを使わない設定のときは最小化します)。",
    "Turn on Open at sign-in first.": "先に「サインイン時に開く」をオンにしてください。",
    "Could not change the sign-in setting. Your system did not allow it.":
        "サインイン時の起動設定を変更できませんでした。システムに許可されませんでした。",
    "Show window": "ウィンドウを表示", "Hide window": "ウィンドウを隠す",
    "Now playing: {title}": "再生中: {title}",
    "moum player keeps playing in the tray. Double-click the icon to open the window; choose Exit in its menu to quit.":
        "moum player はトレイで再生を続けます。アイコンをダブルクリックするとウィンドウが開きます。終了するには、アイコンのメニューから「終了」を選んでください。",
    "Add new files automatically when they appear. The library folder is looked at about once a minute; files that went away are marked as missing, never deleted.":
        "新しいファイルが現れたら自動で追加します。ライブラリのフォルダーは約1分ごとに確認し、なくなったファイルは「見つかりません」の印を付けるだけで、削除はしません。",
    "Added {n} song": "{n}曲を追加しました", "Added {n} songs": "{n}曲を追加しました",
    "Not configured: this build of moum player has no update source (release page) set yet.":
        "未設定: この版の moum player には、アップデートの確認先(リリースページ)がまだ設定されていません。",
    "Last checked {when}.": "最終確認: {when}",
    "Not configured. You are using version {v}.": "未設定です。バージョン {v} を使っています。",
    "Update checking is not set up in this build.": "この版ではアップデートの確認先が設定されていません。",
    "Online access is off. Turn on “Look up covers and tags online” in Settings › Online first.":
        "オンラインへの接続がオフです。先に「設定 › オンライン」で「ジャケットとタグをオンラインで検索」をオンにしてください。",
    "Version {v} of moum player is available.": "moum player のバージョン {v} が公開されています。",
    "Open the release page": "リリースページを開く",
    "moum player is up to date (version {v}).": "moum player は最新です(バージョン {v})。",
    "Could not check for updates. Check your internet connection and try again.":
        "アップデートを確認できませんでした。インターネットの接続を確かめて、もう一度お試しください。",
})

JA.update({
    "Opens Export library with the last format and folder, and your defaults from Settings.":
        "前回の形式とフォルダー、設定の既定値で「ライブラリを書き出す」を開きます。",
    "Export library opens with this destination selected. You can still choose another one for each export.":
        "「ライブラリを書き出す」をこの書き出し先を選んだ状態で開きます。書き出しごとに別の書き出し先も選べます。",
    "DJ USB lays the songs out the way moum deck reads a USB. Backup copies everything with your folders and the "
    "library database. Another PC does the same; the paths inside the database are this PC's. You can still change "
    "it for each export.":
        "「DJ 用 USB」は moum deck が USB を読む並びで曲を置きます。「バックアップ」はフォルダー構成のまま、"
        "ライブラリのデータベースも含めてすべてコピーします。「別の PC」も同じ内容で、データベースの中のパスはこの PC のものです。"
        "書き出しごとに変えることもできます。",
    "Reads every copied file back from the drive, past Windows' file cache when the drive allows it, and compares "
    "it with the original (size and checksum). A file that differs is copied again once. This makes exports slower.":
        "コピーしたファイルをドライブから読み直して、元のファイルと比べます(サイズとチェックサム)。ドライブが対応していれば、"
        "Windows のキャッシュを通さずに読みます。違っていたファイルは、もう一度だけコピーし直します。"
        "そのぶん書き出しに時間がかかります。",
    "{n:,} copy checked against the original.": "{n:,}件のコピーを元のファイルと照合しました。",
    "{n:,} copies checked against the originals.": "{n:,}件のコピーを元のファイルと照合しました。",
    "Everything is written to {name}. Use Safely Remove Hardware before unplugging it.":
        "{name} への書き出しは完了しています。取り外す前に、Windows の「ハードウェアを安全に取り外してメディアを取り出す」を使ってください。",
    "The drive could not be ejected because Windows did not allow it. Use Safely Remove Hardware before unplugging it.":
        "ドライブを取り出せませんでした。Windows が許可しませんでした。取り外す前に、「ハードウェアを安全に取り外してメディアを取り出す」を使ってください。",
    "{n:,} song verified.": "{n:,}曲を確認しました。", "{n:,} songs verified.": "{n:,}曲を確認しました。",
    "{n} files did not match their originals after copying, even after a second try, and were not kept: {names}":
        "{n}ファイルは、コピー後に元のファイルと一致せず、もう一度コピーしても同じだったため残していません: {names}",
    "The drive could not be ejected. Another app may be using it.":
        "ドライブを取り出せませんでした。ほかのアプリが使用中の可能性があります。",
    "Ejecting the drive": "ドライブを取り出しています",
    "The drive could not be ejected. Use Safely Remove Hardware before unplugging it.":
        "ドライブを取り出せませんでした。取り外す前に、「ハードウェアを安全に取り外してメディアを取り出す」を使ってください。",
})

# ---- artists: Group artists by / Artist name exceptions (library/artist_credit.py) ---------------------------
JA.update({
    "Group artists by": "アーティスト一覧のまとめ方",
    "Main artist": "メインのアーティスト", "Album artist": "アルバムアーティスト", "As tagged": "タグのまま",
    "How the Artists page lists artists. Main artist: every credited artist lists the song as their own (A feat. B, "
    "A & B). Album artist: by each song's album artist. As tagged: every artist "
    "text on its own. Only what is shown changes, never your files.":
        "「アーティスト」ページでの並べ方です。「メインのアーティスト」は、クレジットされた全員（「A feat. B」「A & B」など）が"
        "その曲を自分の曲として載せます。「アルバムアーティスト」は曲のアルバムアーティストでまとめます。"
        "「タグのまま」はタグの文字列ごとに別のアーティストにします。表示が変わるだけで、ファイルは変わりません。",
    "Artist name exceptions": "アーティスト名の例外",
    "Artist name exceptions…": "アーティスト名の例外…",
    "Names that must not be split, and credits to split. One name per line.":
        "区切らない名前と、区切りたいクレジットを登録します。1行に1つずつ書きます。",
    "Display only": "表示だけの設定", "Songs, tags and files are never changed.": "曲・タグ・ファイルは変更しません。",
    "DON'T SPLIT": "区切らない名前", "Don't split": "区切らない名前",
    "ALSO SPLIT ON": "区切りたいクレジット", "Also split on": "区切りたいクレジット",
    "Names that stay one artist, one per line. Example: Tyler, the Creator":
        "1つのアーティストのままにする名前を、1行に1つずつ書きます。例: Tyler, the Creator",
    "Whole credits to split at \"&\", \",\" and \"and\" too, one per line. Example: Avicii & Chris Martin "
    "(main Avicii, featured Chris Martin)":
        "「&」「,」「and」でも区切るクレジットを、1行に1つずつ書きます。例: Avicii & Chris Martin"
        "（メインはAvicii、共演はChris Martin）",
    "Already built in: {names}": "あらかじめ登録済み: {names}",
})

# ---- skipped folders: "_original" (library/skip_folders.py, ui/skip_folders_panel.py) --------------------------
JA.update({
    "Left out of the library: {n} song in folders not to read ({names})":
        "読み込まないフォルダー({names})の中の曲をライブラリから外しました: {n}曲",
    "Left out of the library: {n} songs in folders not to read ({names})":
        "読み込まないフォルダー({names})の中の曲をライブラリから外しました: {n}曲",
    "{n:,} song in folders not to read ({names}) was skipped.":
        "読み込まないフォルダー({names})の中の{n:,}曲は飛ばしました。",
    "{n:,} songs in folders not to read ({names}) were skipped.":
        "読み込まないフォルダー({names})の中の{n:,}曲は飛ばしました。",
    "At most {n} folder names.": "フォルダー名は{n}個までです。",
    "Showing them again until moum player is restarted.": "moum player を再起動するまで、もう一度表示します。",
    "Folder names not to read": "読み込まないフォルダー名",
    "Songs are never deleted": "曲は削除されません",
    "Songs inside folders with these names are never imported and are hidden if already in the library "
    "(default: _original, where an older converter put the file from before conversion). Files are "
    "not touched. Currently: {names}":
        "この名前のフォルダーの中の曲は、読み込まず、すでにライブラリにあっても表示しません"
        "(初期値は _original。以前の変換ツールが、変換前のファイルを入れていたフォルダーです)。"
        "ファイルには触りません。いまの設定: {names}",
    "none": "なし",
    "Edit…": "編集…",
    "Songs in folders with these names are not imported, and are hidden from the library. "
    "The files stay where they are.":
        "この名前のフォルダーの中の曲は、読み込まず、ライブラリにも表示しません。ファイルはそのまま残ります。",
    "One folder name per line, any case, any depth. Only the whole name counts: "
    "\"Originals\" is not \"_original\". Applies at once.":
        "1行に1つ、フォルダー名を書きます。大文字・小文字は区別せず、どの深さのフォルダーにも効きます。"
        "名前が丸ごと同じときだけ対象です(「Originals」は「_original」ではありません)。すぐに反映されます。",
    "Built-in default: {names}": "初期値: {names}",
    "Not a folder name: {names}. A name cannot contain slashes or : * ? \" < > |, end with a "
    "period, or be longer than {n} characters.":
        "フォルダー名として使えません: {names}。スラッシュと : * ? \" < > | は使えません。末尾をピリオドにすることも、{n}文字を超えることもできません。",
    # brush-up A7: short messages for network errors
    "The service did not answer in time. Try again in a moment.":
        "サービスから時間内に返事がありませんでした。しばらくしてからもう一度お試しください。",
    "No internet connection.": "インターネットに接続されていません。",
    "The service refused the connection. Try again later.":
        "サービスに接続を断られました。しばらくしてからもう一度お試しください。",
    "A secure connection could not be made.": "安全な接続を確立できませんでした。",
    "The service sent an answer that could not be used.": "サービスの返事を読み取れませんでした。",
    "The service has nothing for this.": "サービスにこの情報はありませんでした。",
    "The service did not allow the request.": "サービスに要求を受け付けてもらえませんでした。",
    "Too many requests. Wait a moment and try again.": "リクエストが多すぎます。少し待ってからもう一度お試しください。",
    "The service is busy right now. Try again later.": "サービスが混み合っています。しばらくしてからもう一度お試しください。",
    "The service has a problem right now. Try again later.":
        "サービス側で問題が起きています。しばらくしてからもう一度お試しください。",
    "The service did not answer as expected.": "サービスから想定外の返事がありました。",
    # brush-up A9: Export again
    "Export again": "もう一度書き出す",
    "Repeats the last export with the same format, destination and options. You see a summary and press Start; "
    "Change… opens every choice.":
        "前回の書き出しを、同じ形式・書き出し先・設定でもう一度行います。内容を確かめて「書き出しを開始」を押すだけです。"
        "「変更…」で、すべての項目を見直せます。",
    "There is no earlier export to repeat yet. Use Export library… the first time.":
        "くり返せる前回の書き出しがまだありません。最初は「ライブラリを書き出す…」を使ってください。",
    "The last export was of selected songs. Use Export library… to choose them again.":
        "前回は選んだ曲だけを書き出しました。「ライブラリを書き出す…」で、もう一度選んでください。",
    "The folder of the last export is not available any more. Use Export library… to choose another.":
        "前回の書き出し先のフォルダーが見つかりません。「ライブラリを書き出す…」で、別の場所を選んでください。",
    "The drive of the last export is not connected. Connect it, or use Export library… to choose another.":
        "前回の書き出し先のドライブがつながっていません。つなぐか、「ライブラリを書き出す…」で別の場所を選んでください。",
    "The playlists of the last export are not there any more. Use Export library… to choose again.":
        "前回書き出したプレイリストが見つかりません。「ライブラリを書き出す…」で、もう一度選んでください。",
    "THE LAST EXPORT, AGAIN": "前回の書き出しをもう一度",
    "OPTIONS": "オプション",
    "on": "オン", "off": "オフ",
    "Start export": "書き出しを開始",
    "Nothing else is asked. Change… shows every choice.": "ほかに確認はありません。「変更…」で、すべての項目を見直せます。",
    "Nothing added yet. The list starts over when this song ends.":
        "追加した曲はありません。この曲が終わると、一覧の最初に戻ります。",
})


# ==== 単体リミックスの置き場所 (library/single_remix.py, Settings › Library) ====
JA.update({
    "Put single remixes in Artist/Remix": "公式でない単体リミックスを『アーティスト/Remix』フォルダーにまとめる",
    "An unofficial remix that is a single (not on a remix album) is saved in the original artist's folder, in a "
    "subfolder, e.g. Artist / Remix / Title (X Remix).mp3. Applies to songs added from now on. The subfolder's name "
    "can be changed.":
        "リミックスアルバムの曲ではない単体の非公式リミックスを、元のアーティストのフォルダー内のサブフォルダーに"
        "保存します（例: アーティスト / Remix / 曲名 (X Remix).mp3）。これから追加する曲に適用されます。"
        "サブフォルダーの名前は変更できます。",
    "Remix folder name": "リミックスのフォルダー名",
    "The subfolder inside the artist's folder. Default: Remix.": "アーティストのフォルダーの中のサブフォルダーです。初期値は Remix です。",
    "That is not a usable folder name. Use up to {n} letters, without \\ / : * ? \" < > |.":
        "フォルダー名として使えません。{n}文字以内で、\\ / : * ? \" < > | は使えません。",
    "Tidy single remixes": "単体リミックスを整理", "Tidy single remixes…": "単体リミックスを整理…",
    "Move the single remixes already in the library folder into the Artist/Remix folders. You see the list first; "
    "nothing moves until you confirm. moum deck's songs are not moved.":
        "ライブラリフォルダーにある単体リミックスを、「アーティスト/Remix」フォルダーに移します。"
        "先に一覧を確認でき、確定するまで何も移動しません。moum deck の曲は移動しません。",
    "Looking for single remixes…": "単体リミックスを探しています…",
    "The songs could not be checked: {detail}": "曲を調べられませんでした: {detail}",
    "No single remixes need to be moved.": "移動する単体リミックスはありません。",
    "Moves unofficial single remixes (bootlegs, edits, flips …) that moum player imported into <original artist>/{name}/ "
    "in the library folder. Remixes that belong to an album are left alone. Empty folders left behind are removed.":
        "moum player で取り込んだ非公式の単体リミックス（ブートレグ、エディット、フリップなど）を、"
        "ライブラリフォルダー内の「元のアーティスト/{name}/」に移します。アルバムの曲のリミックスはそのままです。"
        "空になったフォルダーは削除します。",
    "Moving the files…": "ファイルを移動しています…",
    "Moved {n} single remix to its Artist/Remix folder.": "単体リミックス{n}件を「アーティスト/Remix」フォルダーに移動しました。",
    "Moved {n} single remixes to their Artist/Remix folders.": "単体リミックス{n}件を「アーティスト/Remix」フォルダーに移動しました。",
    "Stopped: {i} of {n} files were moved.": "中止しました: {n}件中{i}件のファイルを移動しました。",
})


# ---- moum deck follows the files moum player moved (library/deck_relink.py, ui/deck_relink_ui.py) -------------------
JA.update({
    "moum deck": "moum deck",
    "Song locations in moum deck": "moum deck の曲の場所",
    "moum deck is waiting for {n} song": "moum deck の曲の場所の更新待ち: {n}曲",
    "moum deck is waiting for {n} songs": "moum deck の曲の場所の更新待ち: {n}曲",
    "moum deck is open. The song locations are updated automatically when it is closed.":
        "moum deck が開いています。閉じると、曲の場所が自動で更新されます。",
    "moum deck is not open. Use Update now to update the song locations.":
        "moum deck は開いていません。「今すぐ更新」で曲の場所を更新します。",
    "Songs moved in moum player are moved in moum deck too. Nothing is waiting.":
        "moum player で動かした曲の場所は、moum deck にも反映されます。更新待ちの曲はありません。",
    "{n} song could not be updated: {list}": "{n}曲は更新できませんでした: {list}",
    "{n} songs could not be updated: {list}": "{n}曲は更新できませんでした: {list}",
    "Close moum deck first.": "先に moum deck を閉じてください。",
    "Nothing is waiting.": "更新待ちの曲はありません。",
    "Update now": "今すぐ更新",
    "Update moum deck automatically": "moum deck を自動で更新",
    "When moum player moves a song's file, moum deck's song location is updated by itself while moum deck is closed "
    "(if it is open, as soon as it is closed).":
        "moum player で曲のファイルを動かしたとき、moum deck が閉じていれば、moum deck の曲の場所も自動で更新します。"
        "開いているときは、閉じたあとすぐに更新します。",
    "moum player writes nothing to the moum deck database except the folders of imported songs (only while Add "
    "imported folders to moum deck is on), and, only while moum deck is closed, the new place of songs it moved, the "
    "songs it played and the stars given in moum player.":
        "moum player が moum deck のデータベースに書き込むのは、取り込んだ曲のフォルダー"
        "（「取り込んだフォルダーを moum deck に追加」がオンのときのみ）と、moum deck が閉じているときの"
        "動かした曲の新しい場所・再生した曲・moum player で付けた評価だけです。",
    "the new path already has a song in moum deck": "移動先に、moum deck の曲がすでにあります",
    "the file is not there": "ファイルが見つかりません",
    "another move of the same song": "同じ曲の別の移動があります",
    "moum deck's row changed in the meantime": "moum deck 側の曲が途中で変わりました",
    "The moum deck library could not be updated: {detail}": "moum deck のライブラリを更新できませんでした: {detail}",
    "Updated the song locations in moum deck: {n} song": "moum deck の曲の場所を更新しました: {n}曲",
    "Updated the song locations in moum deck: {n} songs": "moum deck の曲の場所を更新しました: {n}曲",
    "{n} song in moum deck could not be updated. See Settings > moum deck.":
        "moum deck の{n}曲は更新できませんでした。設定 › moum deck を確認してください。",
    "{n} songs in moum deck could not be updated. See Settings > moum deck.":
        "moum deck の{n}曲は更新できませんでした。設定 › moum deck を確認してください。",
    "When moum deck is closed, its song locations are updated automatically ({n} song)":
        "moum deck を閉じると、曲の場所が自動で更新されます({n}曲)",
    "When moum deck is closed, its song locations are updated automatically ({n} songs)":
        "moum deck を閉じると、曲の場所が自動で更新されます({n}曲)",
    "{n} of them is a moum deck song. moum deck will be updated automatically after the move.":
        "うち{n}曲は moum deck の曲です。移動後に、moum deck も自動で更新します。",
    "{n} of them are moum deck songs. moum deck will be updated automatically after the move.":
        "うち{n}曲は moum deck の曲です。移動後に、moum deck も自動で更新します。",
    "A moum deck song. moum deck is updated automatically after the move.":
        "moum deck の曲です。移動後に、moum deck も自動で更新します。",
    "Files are moved, never overwritten. Undo is offered afterwards.":
        "ファイルは移動するだけで、上書きはしません。あとから取り消せます。",
    "Move the single remixes already in the library folder into the Artist/Remix folders. You see the list first; "
    "nothing moves until you confirm. Songs moum deck has are moved too, and moum deck follows.":
        "ライブラリフォルダーにある単体リミックスを、「アーティスト/Remix」フォルダーに移します。"
        "先に一覧を確認でき、確定するまで何も移動しません。moum deck にある曲も移動し、moum deck も自動で追従します。",
    "Move the songs moum player imported to match their tags, in the folder layout set on the Library tab. Songs "
    "moum deck has are moved too, and moum deck follows.":
        "moum player で取り込んだ曲を、タグに合わせて 設定 › ライブラリの「フォルダー構成」の構成に移動します。"
        "moum deck にある曲も移動し、moum deck も自動で追従します。",
    "moum deck: its song locations are updated automatically when moum deck is closed (cues are kept; lossy formats "
    "can shift cue positions slightly).":
        "moum deck: moum deck が閉じているときに、曲の場所が自動で更新されます（キューは保たれます。"
        "非可逆形式ではキュー位置が少しずれることがあります）。",
})

JA.update({
    "{n} of them is a moum deck song. Automatic updating of moum deck is off: update it afterwards with Export > moum deck on this PC.":
        "うち{n}曲は moum deck の曲です。moum deck の自動更新がオフです。移動後に、書き出し › この PC の moum deck で更新してください。",
    "{n} of them are moum deck songs. Automatic updating of moum deck is off: update them afterwards with Export > moum deck on this PC.":
        "うち{n}曲は moum deck の曲です。moum deck の自動更新がオフです。移動後に、書き出し › この PC の moum deck で更新してください。",
    "Some songs could not be updated. Use Update now to try again.":
        "更新できなかった曲があります。「今すぐ更新」でもう一度試せます。",
    "not the moum deck library moum player is set to use": "moum player に設定されている moum deck のライブラリではありません",
    "moum deck's library was not found": "moum deck のライブラリが見つかりません",
    "this is not a moum deck library (tracks has no id / rel_path)": "moum deck のライブラリではありません（tracks に id / rel_path がありません）",
    "scan_state has no rel_path": "scan_state に rel_path がありません",
})

JA.update({"A moum deck song.": "moum deck の曲です。"})

JA.update({
    "Update locations now": "場所を今すぐ更新",
    "moum deck is not open. Use Update locations now to update the song locations.":
        "moum deck は開いていません。「場所を今すぐ更新」で曲の場所を更新します。",
    "Some songs could not be updated. Use Update locations now to try again.":
        "更新できなかった曲があります。「場所を今すぐ更新」でもう一度試せます。",
    "{n} moum deck songs are not moved while moum deck is open. Close moum deck, then run this again.":
        "moum deck の{n}曲は、moum deck が開いているため移動しません。moum deck を閉じてから実行してください。",
    "Close moum deck, then run this again.": "moum deck を閉じてから実行してください。",
    "{n} moum deck song was not moved because moum deck is open. Close moum deck, then run this again.":
        "moum deck の{n}曲は、moum deck が開いているため移動しませんでした。moum deck を閉じてから実行してください。",
    "{n} moum deck songs were not moved because moum deck is open. Close moum deck, then run this again.":
        "moum deck の{n}曲は、moum deck が開いているため移動しませんでした。moum deck を閉じてから実行してください。",
})

JA.update({
    "{n} moum deck song is not moved while moum deck is open. Close moum deck, then run this again.":
        "moum deck の{n}曲は、moum deck が開いているため移動しません。moum deck を閉じてから実行してください。",
    "Move the single remixes already in the library folder into the Artist/Remix folders. You see the list first; "
    "nothing moves until you confirm. Songs moum deck has are moved too (while moum deck is closed), and moum deck follows.":
        "ライブラリフォルダーにある単体リミックスを、「アーティスト/Remix」フォルダーに移します。"
        "先に一覧を確認でき、確定するまで何も移動しません。moum deck にある曲も（moum deck が閉じているときに）移動し、moum deck も自動で追従します。",
    "Move the songs moum player imported to match their tags, in the folder layout set on the Library tab. Songs "
    "moum deck has are moved too (while moum deck is closed), and moum deck follows.":
        "moum player で取り込んだ曲を、タグに合わせて 設定 › ライブラリの「フォルダー構成」の構成に移動します。"
        "moum deck にある曲も（moum deck が閉じているときに）移動し、moum deck も自動で追従します。",
    # ---- player.db update held back: no copy could be made (library/player_db.py, review SV-1) -------------------
    "There was not enough free space (or the folder could not be written) to update the moum player library to the "
    "new format. This time it is shown only, and changes are not saved. Free some space and start moum player again.":
        "空き容量が足りない（またはフォルダーに書き込めない）ため、moum player のライブラリを新しい形にできませんでした。"
        "今回は表示だけで、変更は保存されません。空き容量を増やしてから moum player を起動し直してください。",
    "The moum player library could not be updated to the new format (not enough free space). "
    "Changes cannot be saved this time.":
        "moum player のライブラリを新しい形にできませんでした（空き容量不足）。今回は変更を保存できません。",
    # ---- moum deck learns what moum player played (library/deck_outbox.py, ui/deck_outbox_ui.py) -------------------
    "Add plays to moum deck's play history": "再生した曲を moum deck の再生履歴に追加",
    "Songs you listen to in moum player are added to moum deck's play history, marked as played in moum player, "
    "while moum deck is closed.":
        "moum player で聴いた曲を、moum deck が閉じているときに moum deck の再生履歴に"
        "「moum player で再生」として追加します。",
    "{n} play waits until moum deck is closed.": "moum deck が閉じたら、{n}回分の再生を追加します。",
    "{n} plays wait until moum deck is closed.": "moum deck が閉じたら、{n}回分の再生を追加します。",
    "Could not be added just now ({detail}). moum player tries again in a while.":
        "今は追加できませんでした（{detail}）。少し時間をおいて、もう一度試します。",
    "Could not be added: {detail}": "追加できませんでした: {detail}",
    "moum deck's library has no play history with a source column (an older moum deck)":
        "moum deck のライブラリの再生履歴に再生元の列がありません（古い moum deck です）",
    # ---- stars (theme 3: ui/mainwin/play_stats.py, library/deck_outbox.py) ------------------------------------------
    "RATING": "評価", "Rating": "評価", "No stars": "評価なし", "Rate {stars}": "評価 {stars}",
    "Rate the selected songs": "選んだ曲に評価を付ける",
    "Click a star to rate. Click the same star again to take the stars away.":
        "星をクリックすると評価を付けます。同じ星をもう一度クリックすると外します。",
    "{stars} for {n} song.": "{n}曲に「{stars}」を付けました。",
    "{stars} for {n} songs.": "{n}曲に「{stars}」を付けました。",
    "Took the stars of {n} song away.": "{n}曲の評価を外しました。",
    "Took the stars of {n} songs away.": "{n}曲の評価を外しました。",
    "Give stars to moum deck too": "評価を moum deck にも付ける",
    "Stars you give in moum player become moum deck's stars too, while moum deck is closed. If the stars were "
    "changed in moum deck later, moum deck's stay.":
        "moum player で付けた評価を、moum deck が閉じているときに moum deck の評価にも反映します。"
        "あとから moum deck で評価を変えていた場合は、moum deck の評価を残します。",
    "{n} song's stars wait until moum deck is closed.": "moum deck が閉じたら、{n}曲の評価を反映します。",
    "{n} songs' stars wait until moum deck is closed.": "moum deck が閉じたら、{n}曲の評価を反映します。",
    "moum deck's library has no stars column": "moum deck のライブラリに評価の列がありません",
    # ---- D-4: moum deck 5 takes the changes in its own table, also while it runs ------------------------------------
    "Songs you listen to in moum player are added to moum deck's play history, marked as played in moum player. "
    "moum deck takes them in while it is open, or the next time it opens.":
        "moum player で聴いた曲を、moum deck の再生履歴に「moum player で再生」として追加します。"
        "moum deck が開いていればすぐに、閉じていれば次に開いたときに取り込まれます。",
    "{n} play waits to be handed to moum deck.": "{n}回分の再生が、moum deck に渡すのを待っています。",
    "{n} plays wait to be handed to moum deck.": "{n}回分の再生が、moum deck に渡すのを待っています。",
    "Stars you give in moum player become moum deck's stars too. moum deck takes them in while it is open, or the "
    "next time it opens. If the stars were changed in moum deck later, moum deck's stay.":
        "moum player で付けた評価を、moum deck の評価にも反映します。moum deck が開いていればすぐに、閉じていれば"
        "次に開いたときに取り込まれます。あとから moum deck で評価を変えていた場合は、moum deck の評価を残します。",
    "{n} song's stars wait to be handed to moum deck.": "{n}曲の評価が、moum deck に渡すのを待っています。",
    "{n} songs' stars wait to be handed to moum deck.": "{n}曲の評価が、moum deck に渡すのを待っています。",
    "{n} song's stars wait for moum deck to take them in.": "{n}曲の評価が、moum deck の取り込みを待っています。",
    "{n} songs' stars wait for moum deck to take them in.": "{n}曲の評価が、moum deck の取り込みを待っています。",
    "moum deck's table for moum player's changes is not the shape agreed with moum deck":
        "moum deck の受け取り用の表が、moum deck と決めた形になっていません",
})


# ---- UX review 1 (U-1 to U-4, U-10 to U-12, U-26): menus, the song menu, the keys, names ----
JA.update({
    "Song": "曲", "Show the song playing": "再生中の曲を表示", "Show the song playing (Ctrl L)": "再生中の曲を表示（Ctrl L）",
    "Reload the list": "一覧を読み直す", "Check the files again": "ファイルを確かめ直す",
    "Resize the queue": "キューの幅", "Drag to resize the queue. Double-click to reset.":
        "ドラッグでキューの幅を変更します。ダブルクリックで元の幅に戻します。",
    "Library tools": "ライブラリの道具",
    "Tidying, finding and tag tools are in the Library menu (and on the right-click menus).":
        "整える・探す・タグの道具は、メニューの「ライブラリ」（と右クリックのメニュー）にあります。",
    "Looking up album info and covers is in the Library menu and on an album's right-click menu.":
        "アルバム情報とジャケットを調べるのは、メニューの「ライブラリ」とアルバムの右クリックからできます。",
    "Reload the list of songs from the library (Ctrl R). Nothing on disk is read again.":
        "曲の一覧をライブラリから読み直します（Ctrl R）。ディスクのファイルは読みません。",
    "Plays are not kept for moum deck meanwhile. After moum deck has been opened, moum player checks again; with an updated moum deck they are kept again.":
        "その間の再生は moum deck 用には取っておきません。moum deck を開いたあとに、もう一度確かめます。moum deck が新しくなっていれば、また取っておくようになります。",
})


# ---- UX review 2 (U-4 to U-6, U-13 to U-15): the queue, sources, the empty library, the play bar, the pills ----
JA.update({
    "Show sources with no songs": "曲のない購入元も表示",
    "Purchase sources with no songs are left out of the sidebar. Turn this on to always show every source.":
        "曲が1曲もない購入元は、サイドバーに出しません。オンにすると、すべての購入元をいつも出します。",
    "Queue · {n} song": "キュー · {n}曲", "Queue · {n} songs": "キュー · {n}曲",
    "Add a folder, or import your iTunes library, to get started.":
        "フォルダーを追加するか、iTunes のライブラリを取り込みましょう。",
    "Import iTunes / Music library…": "iTunes / ミュージックのライブラリを取り込む…",
    "Choose the Library.xml that iTunes or Music exports. It is only read; iTunes is not changed.":
        "iTunes（ミュージック）が書き出した Library.xml を選びます。読むだけで、iTunes は変わりません。",
})

# ---- UX review 3 (U-7, U-28): Settings split into more tabs, and a search ---------------------------------------
JA.update({
    "Search settings": "設定を検索",
    "No matching settings": "一致する設定はありません",
    "No settings match “{q}”.": "「{q}」に一致する設定はありません。",
})

# ---- U-9: Edit properties gets the stars, Composer and Comment ------------------------------------------------
JA.update({
    "Composer": "作曲者",
    "Comment": "コメント",
    "{n} star": "星 {n}つ", "{n} stars": "星 {n}つ",
    "Tags are saved to moum player (and to the files when ticked). moum deck's tags are not changed.":
        "タグは moum player に保存します（チェックを入れるとファイルにも）。moum deck のタグは変えません。",
    "Enter makes a new line. Ctrl+Enter saves.": "Enter で改行、Ctrl+Enter で保存します。",
})

# ---- ④ own playlists (U-18, U-3): New playlist, Add to playlist, Ctrl N ---------------------------------------
JA.update({
    "PLAYLISTS": "プレイリスト",
    "Send my playlists to moum deck": "自作のプレイリストを moum deck に送る",
    "Playlists you make in moum player appear in moum deck 5 too (read-only there). moum deck's own playlists are never changed. Needs moum deck 5; with an older moum deck they stay here.":
        "moum player で作ったプレイリストは moum deck 5 にも表示されます（moum deck 側では読み取り専用）。moum deck のプレイリストは変更しません。moum deck 5 が必要で、古い moum deck では送らずにここだけに残します。",
    "New playlist": "新しいプレイリスト",
    "New playlist…": "新しいプレイリスト…",
    "Make a playlist of your own. Ctrl N": "自分のプレイリストを作ります。Ctrl N",
    "A moum deck playlist. Read-only.": "moum deck のプレイリストです。読み取り専用です。",
    "Playlist name": "プレイリスト名",
    "Create": "作成",
    "Rename playlist": "プレイリスト名を変更",
    "Rename…": "名前を変更…",
    "Delete playlist": "プレイリストを削除",
    "Add to playlist": "プレイリストに追加",
    "Remove from this playlist": "このプレイリストから外す",
    "Move up in the playlist": "プレイリスト内で上へ",
    "Move down in the playlist": "プレイリスト内で下へ",
    "Saved in the moum player library.": "moum player のライブラリに保存します。",
    "{n:,} song will be added": "{n:,} 曲を追加します", "{n:,} songs will be added": "{n:,} 曲を追加します",
    "Made “{name}”.": "「{name}」を作りました。",
    "Made “{name}” with {n} song.": "「{name}」を作りました（{n} 曲）。",
    "Made “{name}” with {n} songs.": "「{name}」を作りました（{n} 曲）。",
    "Added {n} song to “{name}”.": "「{name}」に {n} 曲を追加しました。",
    "Added {n} songs to “{name}”.": "「{name}」に {n} 曲を追加しました。",
    "Took {n} song out of “{name}”.": "「{name}」から {n} 曲を外しました。",
    "Took {n} songs out of “{name}”.": "「{name}」から {n} 曲を外しました。",
    "Deleted “{name}”. The songs stay in the library.": "「{name}」を削除しました。曲はライブラリに残ります。",
    "The playlist could not be saved: {detail}": "プレイリストを保存できませんでした: {detail}",
    "The playlist could not be deleted: {detail}": "プレイリストを削除できませんでした: {detail}",
    "The moum player library cannot be changed right now.": "いまは moum player のライブラリを変更できません。",
})

# ---- U-8: more columns (genre, year, album artist, composer, comment, file format) ---------------------------------
JA.update({
    "File format": "ファイル形式",
    "GENRE": "ジャンル", "YEAR": "年", "ALBUM ARTIST": "アルバムアーティスト", "COMPOSER": "作曲者", "COMMENT": "コメント",
})
