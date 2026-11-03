"""Copy of moum deck's library schema (deck library/db.py SCHEMA + INDEXES + the additive columns
its migrations ALTER in), used ONLY to build synthetic test databases. Never applied to a real DB."""
SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path TEXT UNIQUE NOT NULL,
    title TEXT DEFAULT '',
    artist TEXT DEFAULT '',
    album TEXT DEFAULT '',
    genre TEXT DEFAULT '',
    year INTEGER,
    duration_sec REAL DEFAULT 0,
    bpm REAL,
    musical_key TEXT DEFAULT '',
    rating INTEGER DEFAULT 0,
    comment TEXT DEFAULT '',
    added_at TEXT NOT NULL,
    file_format TEXT DEFAULT '',
    bitrate INTEGER,
    has_artwork INTEGER DEFAULT 0,
    track_number INTEGER,
    disc_number INTEGER
);

CREATE TABLE IF NOT EXISTS cue_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL,
    position_sec REAL NOT NULL,
    color TEXT DEFAULT '#3B82F6',
    name TEXT DEFAULT '',
    UNIQUE(track_id, idx)
);

CREATE TABLE IF NOT EXISTS loops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    start_sec REAL NOT NULL,
    end_sec REAL NOT NULL,
    name TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS beatgrid (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    bpm REAL NOT NULL,
    first_beat_sec REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS waveform_cache (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    bucket_size INTEGER NOT NULL,
    samplerate INTEGER NOT NULL,
    peaks BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, track_id)
);

CREATE TABLE IF NOT EXISTS play_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    played_at TEXT NOT NULL
);

-- Lets scan_folder() skip re-reading tags (2 mutagen.File() calls per file - one for
-- tags, one for artwork detection) for files whose mtime hasn't changed since the
-- last scan. A separate table (not a column on `tracks`) so this is purely additive
-- for an existing database file - no ALTER TABLE migration needed.
CREATE TABLE IF NOT EXISTS scan_state (
    rel_path TEXT PRIMARY KEY,
    mtime REAL NOT NULL
);

-- small key/value table (currently: "tag_schema", the scanner's tag-reading version, so an
-- improved tag reader can force one background re-read of already-scanned files)
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- where the library's tracks come from (Preferences > Library): a scanned folder or an
-- iTunes/Music XML import. Folder membership is by path prefix; an import lists its tracks
-- in source_tracks. Removing a source deletes the tracks no other source still covers.
CREATE TABLE IF NOT EXISTS library_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    last_scanned TEXT DEFAULT '',
    UNIQUE(kind, path)
);

CREATE TABLE IF NOT EXISTS source_tracks (
    source_id INTEGER NOT NULL REFERENCES library_sources(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    PRIMARY KEY (source_id, track_id)
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_tracks_title ON tracks(title);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist);
CREATE INDEX IF NOT EXISTS idx_tracks_album ON tracks(album);
CREATE INDEX IF NOT EXISTS idx_tracks_added_at ON tracks(added_at);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_order ON playlist_tracks(playlist_id, position);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_track ON playlist_tracks(track_id);
CREATE INDEX IF NOT EXISTS idx_history_played ON play_history(played_at);
CREATE INDEX IF NOT EXISTS idx_history_track ON play_history(track_id);
CREATE INDEX IF NOT EXISTS idx_loops_track ON loops(track_id);
CREATE INDEX IF NOT EXISTS idx_source_tracks_track ON source_tracks(track_id);
"""

# columns deck adds with ALTER TABLE after creating the tables above
MIGRATION_SQL = [
    "ALTER TABLE beatgrid ADD COLUMN analysis_version INTEGER DEFAULT 1",
    "ALTER TABLE beatgrid ADD COLUMN analysed_bpm REAL",
    "ALTER TABLE beatgrid ADD COLUMN analysed_first_beat_sec REAL",
    "ALTER TABLE tracks ADD COLUMN file_added_at TEXT",
]
