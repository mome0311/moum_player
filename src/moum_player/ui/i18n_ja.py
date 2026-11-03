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
    "Read-only link to the deck library": "deck ライブラリとの読み取り専用の連携",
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
    "moum player never writes to the moum deck database.": "moum player が moum deck のデータベースに書き込むことはありません。",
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
}
