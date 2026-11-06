"""Japanese strings, keyed by the exact English text. Only descriptive text is shown in Japanese
(see i18n.is_descriptive); labels such as menu items and column headers stay English."""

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
        "ライブラリが見つかりません。moum deck を一度起動して作成するか、File メニューでライブラリのファイルを選んでください。",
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
        "フォルダを追加するか、moum deck から取り込むと再生できます。",
    "Check the spelling, or search by artist, album or key.":
        "綴りを確かめるか、アーティスト・アルバム・キーで検索してください。",
    "The queue is empty. Right-click a song and choose Play next or Add to queue.":
        "キューは空です。曲を右クリックして Play next か Add to queue を選んでください。",
    "moum deck database not found. BPM and Key are hidden until moum deck has analysed your library.":
        "moum deck のデータベースが見つかりません。moum deck でライブラリを解析すると BPM とキーが表示されます。",
    "moum deck is using its database right now. BPM and Key will refresh when it is free.":
        "moum deck がデータベースを使用中です。空き次第 BPM とキーを更新します。",
    "BPM and Key come from moum deck. Read-only.": "BPM とキーは moum deck の解析値です（読み取り専用）。",
    "Not found. BPM and Key hidden.": "見つかりません。BPM とキーは非表示です。",
    "In use by moum deck. Showing last values.": "moum deck が使用中です。前回の値を表示しています。",
    "The moum deck database could not be read: {detail}": "moum deck のデータベースを読み込めませんでした: {detail}",
    "“{name}” can’t be played. ffmpeg is needed for {ext} files.":
        "「{name}」を再生できません。{ext} の再生には ffmpeg が必要です。",
    "“{name}” can’t be played. The file is missing or unreadable.":
        "「{name}」を再生できません。ファイルが見つからないか、読み取れません。",
    "The folder could not be opened: {path}": "フォルダを開けませんでした: {path}",
    "Not available yet: this comes in a later stage of moum player.":
        "まだ使えません。moum player の今後の段階で対応します。",
    "Not available yet: moum player reads its library from moum deck for now.":
        "まだ使えません。現在の moum player は moum deck のライブラリを読み込んで使います。",
    "Purchase sources come with the moum player library (next stage).":
        "購入元は moum player 独自のライブラリ（次の段階）で扱います。",
    # U2: player library (player.db), Edit properties, Remove from library, toasts
    "Songs bought from {source}. Set the source in Edit properties.":
        "{source} で購入した曲です。購入元は Edit properties で設定します。",
    "Use the cover from the files again.": "ファイルのジャケットに戻します。",
    "From moum deck analysis. Change it in moum deck.": "moum deck の解析値です。変更は moum deck で行います。",
    "Off: only the moum player library changes. On: the tags inside the music files are rewritten too "
    "(you are asked first).":
        "オフ: moum player のライブラリだけを変更します。オン: 音楽ファイルのタグも書き換えます（書き換える前に確認します）。",
    "Saved to the moum player library. moum deck is not changed.":
        "moum player のライブラリに保存します。moum deck は変更しません。",
    "The tags inside the music files are rewritten. This cannot be undone in moum player. "
    "The moum deck database is not changed.":
        "音楽ファイルの中のタグを書き換えます。moum player では元に戻せません。moum deck のデータベースは変更しません。",
    "{n} file(s) of this selection cannot get tags (format not supported); only the moum player library "
    "changes for them.":
        "{n} 個のファイルは形式が対応していないためタグを書き込めません。これらは moum player のライブラリだけを変更します。",
    "The moum player library file was damaged, so a new one was started. The old file was kept as {name}.":
        "moum player のライブラリのファイルが壊れていたため、新しく作り直しました。元のファイルは {name} として残しています。",
    "The moum player library was saved by a newer moum player. It is shown, but changes cannot be saved.":
        "moum player のライブラリは新しい版の moum player で保存されています。表示はしますが、変更は保存できません。",
    "The moum player library could not be opened ({why}). Changes are kept until you quit only.":
        "moum player のライブラリを開けませんでした（{why}）。変更は終了するまでの間だけ保たれます。",
    "Select one song to edit its properties.": "プロパティを編集するには曲を 1 曲だけ選んでください。",
    "The moum player library was saved by a newer moum player. Changes cannot be saved.":
        "moum player のライブラリは新しい版の moum player で保存されています。変更は保存できません。",
    "This file is not an image moum player can read (JPEG or PNG).":
        "このファイルは moum player が読める画像（JPEG または PNG）ではありません。",
    "The changes could not be saved: {detail}": "変更を保存できませんでした: {detail}",
    "Saved to the moum player library, but the tags of {n} file(s) could not be written.":
        "moum player のライブラリには保存しましたが、{n} 個のファイルにタグを書き込めませんでした。",
    "Saved. The tags of {n} file were written.": "保存しました。{n} 個のファイルにタグを書き込みました。",
    "Saved. The tags of {n} files were written.": "保存しました。{n} 個のファイルにタグを書き込みました。",
    "Removed {n} song from the library. The file and moum deck are not changed.":
        "{n} 曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    "Removed {n} songs from the library. The files and moum deck are not changed.":
        "{n} 曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    # short messages (kept in _SHORT_MESSAGES)
    "No tracks": "曲がありません",
    # U3: Settings, Export library (shell), ffmpeg install, notices
    "Language, look and startup": "言語・表示・起動",
    "Music folders and file types": "音楽フォルダとファイル形式",
    "Link to the deck library": "deck ライブラリとの連携",
    "Output and playback behaviour": "出力と再生の動作",
    "Defaults for Export library": "ライブラリ書き出しの既定値",
    "Keyboard": "キーボード",
    "Descriptions and messages. Labels stay in English.": "説明文とメッセージの言語。ラベルは英語のままです。",
    "Also Ctrl + / Ctrl − / Ctrl 0.": "Ctrl + / Ctrl − / Ctrl 0 でも変更できます。",
    "Start moum player when you sign in to Windows.": "Windows へのサインイン時に起動します。",
    "While the library and the moum deck database load.": "ライブラリと moum deck のデータベースを読み込む間に表示します。",
    "Keep playing in the tray, or quit moum player.": "トレイで再生を続けるか、終了するかを選びます。",
    "moum player reads the songs moum deck knows for now. Folders of your library:":
        "現在の moum player は moum deck が把握している曲を読み込みます。ライブラリのフォルダ:",
    "Add new files automatically when they appear.": "新しいファイルを自動で追加します。",
    "Last read from moum deck {when} · {n} files.": "moum deck からの最終読み込み {when} · {n} ファイル。",
    "From moum deck analysis. Editing happens in moum deck.": "moum deck の解析値を表示します。編集は moum deck で行います。",
    "Listed under PLAYLISTS · FROM DECK. Read-only.": "サイドバーの PLAYLISTS · FROM DECK に表示します（読み取り専用）。",
    "Pick up new analysis and playlists automatically.": "新しい解析値とプレイリストを自動で取り込みます。",
    "Bypass the Windows mixer for bit-perfect output. Other apps are muted.":
        "Windows のミキサーを通さず出力します。他のアプリの音は出なくなります。",
    "No silence between tracks on the same album.": "同じアルバムの曲間を無音なしでつなぎます。",
    "Between songs that are not on the same album.": "別のアルバムの曲どうしで重ねます。",
    "Uses ReplayGain tags, or moum deck auto gain when present.": "ReplayGain タグ、または moum deck の Auto gain を使います。",
    "Reopen with the same song, position and queue.": "前回の曲・位置・キューから再開します。",
    "USB and external drives only.": "USB と外付けドライブのみ。",
    "Coming soon. Opens a preview of the export screens.": "近日対応。書き出し画面のプレビューを開きます。",
    "Once a day.": "1 日 1 回確認します。",
    "You are using version {v}.": "バージョン {v} を使っています。",
    "moum player is free software under the GNU GPL, version 3 or later.":
        "moum player は GNU GPL バージョン 3 以降のフリーソフトウェアです。",
    "Not available yet: the tray icon comes in a later stage of moum player.":
        "まだ使えません。トレイ常駐は moum player の今後の段階で対応します。",
    "Coming soon: Export library is still being designed. These settings are a preview.":
        "近日対応: ライブラリの書き出しは設計中です。この画面はプレビューです。",
    "moum player does not go online yet. Checking for updates comes in a later version.":
        "moum player はまだインターネットに接続しません。更新の確認は今後の版で対応します。",
    "moum player plays these types. Choosing types comes in a later stage.":
        "moum player はこれらの形式を再生します。形式の選択は今後の段階で対応します。",
    "Turned off in Settings › moum deck › Show BPM and key.": "Settings › moum deck › Show BPM and key でオフになっています。",
    "Not found. Needed to play M4A and ALAC files.": "見つかりません。M4A と ALAC の再生に必要です。",
    "Installed for moum player. M4A and ALAC files can be played.": "moum player 用にインストール済みです。M4A と ALAC を再生できます。",
    "Using the copy moum deck installed. M4A and ALAC files can be played.":
        "moum deck がインストールしたものを使っています。M4A と ALAC を再生できます。",
    "Found at {path}. M4A and ALAC files can be played.": "{path} にあります。M4A と ALAC を再生できます。",
    "Automatic installation is only available on Windows. Install ffmpeg from ffmpeg.org, then choose Locate….":
        "自動インストールは Windows でのみ使えます。ffmpeg.org から ffmpeg を入れ、Locate… で選んでください。",
    "Automatic installation is only available on Windows. Install ffmpeg from ffmpeg.org, then choose Locate… in "
    "Settings › Library.":
        "自動インストールは Windows でのみ使えます。ffmpeg.org から ffmpeg を入れ、Settings › Library の Locate… で選んでください。",
    "moum player needs ffmpeg to play M4A and ALAC files. It is downloaded once and kept for moum player.":
        "M4A と ALAC の再生には ffmpeg が必要です。一度だけダウンロードし、moum player 用に保存します。",
    "About {mb} MB to download. Only ffmpeg.exe is kept.": "ダウンロードは約 {mb} MB です。残すのは ffmpeg.exe だけです。",
    "ffmpeg is free software under the GNU GPL. You download it from its publisher; moum player does not include it.":
        "ffmpeg は GNU GPL のフリーソフトウェアです。配布元からあなたがダウンロードします（moum player には同梱していません）。",
    "The download is checked against the checksum its publisher posts, and tried once, before it is used.":
        "ダウンロードしたファイルは、配布元が公開しているチェックサムと照合し、試しに起動してから使います。",
    "You can keep listening while ffmpeg downloads.": "ダウンロード中も再生を続けられます。",
    "Saved to {path}.": "{path} に保存しました。",
    "The download was cancelled. Nothing was installed.": "ダウンロードを取り消しました。何もインストールしていません。",
    "ffmpeg could not be installed: {why}": "ffmpeg をインストールできませんでした: {why}",
    "Nothing was installed. You can try again, or install ffmpeg yourself and choose Locate… in Settings › Library.":
        "何もインストールしていません。もう一度試すか、ffmpeg を自分で入れて Settings › Library の Locate… で選んでください。",
    "refusing a non-HTTPS download": "HTTPS 以外のダウンロードは行いません",
    "the download is larger than expected": "ダウンロードが想定より大きいため中止しました",
    "the published checksum could not be read": "公開されているチェックサムを読み取れませんでした",
    "the download does not match its published checksum": "ダウンロードしたファイルが公開チェックサムと一致しません",
    "ffmpeg.exe was not found in the download": "ダウンロードしたファイルに ffmpeg.exe がありません",
    "ffmpeg.exe in the download is larger than expected": "ダウンロード内の ffmpeg.exe が想定より大きいため中止しました",
    "the download is not a valid archive": "ダウンロードしたファイルが正しい zip ではありません",
    "automatic installation is not available on this system": "このシステムでは自動インストールを使えません",
    "USB, HDD or folder · for DJ use, backup or another PC": "USB・HDD・フォルダへ · DJ 用、バックアップ、別の PC 用",
    "Only new and changed files are copied. Export again any time to bring the drive up to date.":
        "新しいファイルと変更されたファイルだけをコピーします。いつでも書き出し直して最新にできます。",
    "You can keep listening while the export runs. Don't unplug the drive.":
        "書き出し中も再生を続けられます。ドライブを抜かないでください。",
    "Any folder or network drive": "任意のフォルダ、ネットワークドライブ",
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
    "The library with relative paths, so moum player on another PC opens it as-is.":
        "相対パスで書き出し、別の PC の moum player でそのまま開けるようにします。",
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
        "下の音楽フォルダにコピーし、タグに沿った名前を付けます。元のファイルは変更しません。",
    "The songs stay where they are. Nothing is copied or moved.":
        "曲は今の場所のまま登録します。コピーも移動もしません。",
    "Nothing to add.": "追加するものはありません。",
    "Not added (turned off).": "追加していません（オフになっています）。",
    "moum player will add the folder when you open it next time.": "次に moum player を開いたときにフォルダを追加します。",
    "Added {path}. moum deck picks the songs up when it scans the folder.":
        "{path} を追加しました。moum deck がフォルダをスキャンすると曲が現れます。",
    "The folder is already in moum deck's library.": "このフォルダはすでに moum deck のライブラリにあります。",
    "moum deck's database is busy. moum player will try again.":
        "moum deck のデータベースが使用中です。moum player があとでもう一度試します。",
    "moum deck's database was not found, so nothing was added.":
        "moum deck のデータベースが見つからないため、何も追加していません。",
    "This moum deck cannot take folders from moum player (it is too old). Add the folder in moum deck.":
        "この moum deck は moum player からフォルダを受け取れません（版が古いため）。moum deck でフォルダを追加してください。",
    "moum deck's database was not found, so nothing is added there.":
        "moum deck のデータベースが見つからないため、moum deck には何も追加しません。",
    "Adds the folder to moum deck's library sources, so moum deck finds these songs too. Nothing else in moum deck "
    "is changed.":
        "フォルダを moum deck のライブラリのソースに追加し、moum deck でもこれらの曲が見つかるようにします。"
        "moum deck のほかの部分は変更しません。",
    "{n} already in the library": "{n} 曲はすでにライブラリにあります",
    "{n} identical to a file in the library or in this import": "{n} 曲はライブラリまたは今回の取り込みのファイルと同じ内容です",
    "{n} with the same title, artist, album and length": "{n} 曲は曲名・アーティスト・アルバム・長さが同じです",
    "M4A files, because ffmpeg is not installed: {n}": "M4A ファイル（ffmpeg が入っていないため）: {n}",
    "{list} (file type not imported)": "{list}（取り込まない形式）",
    "Files that could not be read: {n}": "読み取れなかったファイル: {n}",
    "Songs of the iTunes library whose file is missing: {n}": "iTunes ライブラリのうちファイルが見つからない曲: {n}",
    "moum player imports FLAC, MP3, WAV and AIFF files, and M4A when ffmpeg is installed. File types can be "
    "chosen in Settings › Library.":
        "moum player が取り込むのは FLAC・MP3・WAV・AIFF と、ffmpeg があるときの M4A です。"
        "取り込む形式は Settings › Library で選べます。",
    "The import could not run: {why}": "取り込みを実行できませんでした: {why}",
    "{n} song has tags that look garbled (Japanese text read with the wrong encoding), e.g. “{shown}” → "
    "“{fixed}”. The repair is saved in moum player; the files are not changed.":
        "{n} 曲のタグが文字化けしているようです（日本語が違う文字コードで読まれています）。例:「{shown}」→「{fixed}」。"
        "修正は moum player に保存し、ファイルは変更しません。",
    "{n} songs have tags that look garbled (Japanese text read with the wrong encoding), e.g. “{shown}” → "
    "“{fixed}”. The repair is saved in moum player; the files are not changed.":
        "{n} 曲のタグが文字化けしているようです（日本語が違う文字コードで読まれています）。例:「{shown}」→「{fixed}」。"
        "修正は moum player に保存し、ファイルは変更しません。",
    "Songs are named like this: {path}": "名前の例: {path}",
    "{n} songs, kept where they are": "{n} 曲（今の場所のまま）",
    "{n} songs copied to {path}": "{n} 曲を {path} にコピーしました",
    "({n} of them were already there)": "（うち {n} 曲はすでにありました）",
    "{count} duplicate was not imported": "重複 {count} 曲は取り込んでいません",
    "{count} duplicates were not imported": "重複 {count} 曲は取り込んでいません",
    "{n} songs repaired in moum player": "{n} 曲のタグを moum player で修正しました",
    "{n} files could not be imported, e.g. {name} ({why})": "{n} 個のファイルを取り込めませんでした。例: {name}（{why}）",
    "The library could not be saved: {detail}": "ライブラリを保存できませんでした: {detail}",
    "Reading tags · {done} of {total}": "タグを読み込み中 · {done} / {total}",
    "The music folder cannot be used: {detail}": "音楽フォルダを使えません: {detail}",
    "Adding the folder to moum deck…": "moum deck にフォルダを追加しています…",
    "Choose a folder of music, or drop folders and files on the window.":
        "音楽のフォルダを選ぶか、フォルダやファイルをウィンドウにドロップしてください。",
    "Not available yet: importing from moum deck comes in a later stage of moum player.":
        "まだ使えません。moum deck からの取り込みは moum player の今後の段階で対応します。",
    "Checks the songs added to moum player for missing and changed files. Last rescan {when} · {n} files.":
        "moum player に追加した曲について、見つからないファイルと変更されたファイルを確認します。前回 {when} · {n} ファイル。",
    "Repaired the tags of {n} song in moum player. The file is not changed.":
        "{n} 曲のタグを moum player で修正しました。ファイルは変更していません。",
    "Repaired the tags of {n} songs in moum player. The files are not changed.":
        "{n} 曲のタグを moum player で修正しました。ファイルは変更していません。",
    "Removed {n} song of this folder from the library. The files and moum deck are not changed.":
        "このフォルダの {n} 曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    "Removed {n} songs of this folder from the library. The files and moum deck are not changed.":
        "このフォルダの {n} 曲をライブラリから外しました。ファイルと moum deck は変更していません。",
    "No garbled tags were found.": "文字化けしているタグは見つかりませんでした。",
    "The moum player library cannot be changed right now, so nothing can be imported.":
        "moum player のライブラリを今は変更できないため、取り込めません。",
    "Rescanned {n} files: {u} changed, {m} missing.": "{n} ファイルを再スキャンしました: 変更 {u}、見つからない {m}。",
    "The rescan could not finish: {detail}": "再スキャンを完了できませんでした: {detail}",
    "Adds the folders of imported songs to moum deck's library sources, so moum deck scans them and shows the "
    "songs too.":
        "取り込んだ曲のフォルダを moum deck のライブラリのソースに追加し、moum deck でもスキャンして曲を表示できるようにします。",
    "Take this folder's songs out of the moum player library. The files are not deleted.":
        "このフォルダの曲を moum player のライブラリから外します。ファイルは削除しません。",
    "From moum deck. Manage it in moum deck.": "moum deck のフォルダです。moum deck で管理してください。",
    "Import the songs of an iTunes or Music library export (Library.xml). The XML file is only read.":
        "iTunes またはミュージックから書き出したライブラリ（Library.xml）の曲を取り込みます。XML は読み取るだけです。",
    "Where Copy and organise puts songs: {path}": "Copy and organise でのコピー先: {path}",
    "How copied songs are named, e.g. Artist / Album / 01 Title.flac.":
        "コピーした曲の名前の付け方。例: アーティスト / アルバム / 01 曲名.flac",
    "Look through the library for tags read with the wrong encoding.": "違う文字コードで読まれたタグをライブラリから探します。",
    "What Add folder imports. M4A needs ffmpeg.": "Add folder で取り込む形式。M4A には ffmpeg が必要です。",
    "moum player writes nothing to the moum deck database except the folders of imported songs, and only while "
    "Add imported folders to moum deck is on.":
        "moum player が moum deck のデータベースに書き込むのは、取り込んだ曲のフォルダだけです"
        "（Add imported folders to moum deck がオンのときのみ）。",
    "{n} folder waits to be added (moum deck was busy or not found).":
        "{n} 個のフォルダが追加待ちです（moum deck が使用中か、見つかりませんでした）。",
    "{n} folders wait to be added (moum deck was busy or not found).":
        "{n} 個のフォルダが追加待ちです（moum deck が使用中か、見つかりませんでした）。",
    "Songs copied by Copy and organise.": "Copy and organise でコピーした曲です。",
    "Folders you added to moum player. Removing one takes its songs out of the moum player library; the files "
    "stay where they are.":
        "moum player に追加したフォルダです。外すとその曲を moum player のライブラリから外します（ファイルはそのまま）。",
    "Add a folder, or drop music files on the window. Folders of your library:":
        "フォルダを追加するか、音楽ファイルをウィンドウにドロップしてください。ライブラリのフォルダ:",
    "OGG files cannot be played by moum player yet.": "OGG ファイルはまだ moum player で再生できません。",
    "Needs ffmpeg (below).": "ffmpeg が必要です（下の項目）。",
    "Click to import {kind} files or not.": "{kind} ファイルを取り込むかどうかを切り替えます。",
    "Folders, music files or an iTunes library XML.": "フォルダ、音楽ファイル、iTunes ライブラリの XML。",
}
