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
}
