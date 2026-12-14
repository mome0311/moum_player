"""B24: shared helpers that replaced copies in several modules (transactions, read-only connections, file
helpers, the moum deck running check)."""
from __future__ import annotations

import sqlite3

import pytest

from moum_player.library import db_ro, fs_util
from moum_player.library.player_db import Override, PlayerDB, PlayerDBError


def test_txn_rolls_back_and_says_what_failed(tmp_path):
    db = PlayerDB(tmp_path / "player.db")
    db.set_session({"a": "1"})
    with pytest.raises(PlayerDBError):                       # a database error comes out as PlayerDBError
        with db._txn():
            db.conn.execute("INSERT OR REPLACE INTO session (key, value) VALUES ('a', '2')")
            db.conn.execute("INSERT INTO no_such_table VALUES (1)")
    assert db.session("a") == "1"                            # ... and the first write was undone
    with pytest.raises(PlayerDBError, match="mine") as e:    # a PlayerDBError is passed on as it is
        with db._txn():
            raise PlayerDBError("mine", "unknown")
    assert e.value.__cause__ is None
    with pytest.raises(KeyError):                             # only sqlite errors are wrapped here; others roll back
        with db._txn(wrap=(sqlite3.Error,)):
            db.conn.execute("INSERT OR REPLACE INTO session (key, value) VALUES ('a', '3')")
            raise KeyError("x")
    assert db.session("a") == "1"
    assert not db.conn.in_transaction
    with pytest.raises(PlayerDBError, match="already open"):  # never nested: the inner ROLLBACK would undo the outer
        with db._txn():
            db.conn.execute("INSERT OR REPLACE INTO session (key, value) VALUES ('a', '4')")
            with db._txn():
                pass
    assert db.session("a") == "1" and not db.conn.in_transaction
    db.save_overrides([Override(path=str(tmp_path / "x.flac"), title="T")])   # still writable afterwards
    db.close()


def test_read_only_connection_never_writes_and_keeps_odd_folder_names(tmp_path):
    d = tmp_path / "a #1 ? 100%"
    d.mkdir()
    f = d / "lib.db"
    c = sqlite3.connect(f)
    c.execute("CREATE TABLE t (x)")
    c.commit()
    c.close()
    ro = db_ro.connect_ro(f)
    try:
        assert ro.execute("SELECT count(*) FROM t").fetchone()[0] == 0
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("INSERT INTO t VALUES (1)")
    finally:
        ro.close()
    with pytest.raises(sqlite3.Error):                       # mode=ro never creates a missing file
        db_ro.connect_ro(d / "missing.db")
    assert not (d / "missing.db").exists()


def test_file_helpers(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"abc")
    assert fs_util.file_size(str(f)) == 3 and fs_util.file_size(str(tmp_path / "no")) is None
    assert fs_util.sha256_file(str(f)) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert fs_util.sha256_file(str(tmp_path / "no")) is None

    class Stop(Exception):
        pass

    def stop():
        raise Stop()

    with pytest.raises(Stop):
        fs_util.sha256_file(str(f), check=stop)
    root = tmp_path / "Music"
    assert fs_util.is_inside(str(root / "x" / "1.flac"), str(root))
    assert not fs_util.is_inside(str(root), str(root)) and fs_util.is_inside(str(root), str(root), include_root=True)
    assert not fs_util.is_inside(str(tmp_path / "Music2" / "1.flac"), str(root))
    assert not fs_util.is_inside(str(root / "1.flac"), "")
    (tmp_path / "s.flac").write_bytes(b"")
    assert fs_util.free_name(str(tmp_path / "s.flac")) == str(tmp_path / "s (2).flac")
    from moum_player.library.player_db import path_key
    assert fs_util.free_name(str(tmp_path / "t.flac"), {path_key(str(tmp_path / "t.flac"))}) == str(tmp_path / "t (2).flac")


def test_deck_running_is_the_strict_look_with_unknown_as_not_running(tmp_path, monkeypatch):
    from moum_player.library import deck_sync
    for state in (True, False, None):
        monkeypatch.setattr(deck_sync, "_process_state", lambda s=state: s)
        assert deck_sync.deck_running_strict(tmp_path) is state
        assert deck_sync.deck_running(tmp_path) is (state is True)
