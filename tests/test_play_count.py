"""Theme 2: when a song counts as played / skipped (library/play_count.py), the counts on the songs, the columns
and the sort, and the play waiting for moum deck's history (D-2)."""
import pytest
from PySide6.QtWidgets import QApplication

from moum_player.audio.engine import PAUSED, PLAYING
from moum_player.library import deck_outbox as O
from moum_player.library.play_count import PlayCounter, play_threshold
from moum_player.library.player_db import PlayerDB, path_key
from moum_player.ui.mainwin.common import queue_item
from moum_player.ui.song_list import OPTIONAL, visible_columns
from test_ui_u2 import build, lib, track  # noqa: F401


def feed(c, positions, playing=True):
    return [c.tick(p, playing) for p in positions]


def test_threshold_is_half_or_four_minutes():
    assert play_threshold(8) == 4 and play_threshold(300) == 150 and play_threshold(900) == 240
    assert play_threshold(0) == 30


def test_counts_once_after_half_of_the_listening():
    c = PlayCounter()
    c.start("a", 10)
    got = feed(c, [i * 0.5 for i in range(0, 13)])           # 0 .. 6 s
    assert got.count(True) == 1 and got.index(True) == 10    # at 5 s listened
    assert c.finish() is None                                # counted: not a skip


def test_a_seek_forward_adds_nothing_and_pausing_stops_the_clock():
    c = PlayCounter()
    c.start("a", 10)
    feed(c, [0, 0.5, 1.0])
    assert not any(feed(c, [9.0, 9.5]))                       # jumped to the end: 1.5 s listened
    c.start("b", 10)
    feed(c, [0, 1, 2, 3, 4], playing=False)                   # paused (positions are ignored)
    assert c.song.listened == 0


def test_skip_only_between_2_and_20_seconds():
    c = PlayCounter()
    c.start("a", 300)
    feed(c, [0, 1, 2, 3])                                     # 3 s
    assert c.start("b", 300) == "skip"
    feed(c, [0, 1])                                           # 1 s: a mis-click
    assert c.start("c", 300) is None
    feed(c, [i for i in range(0, 25)])                        # 24 s: listened on purpose
    assert c.start("d", 300) is None


def test_a_stop_is_not_a_skip():
    c = PlayCounter()
    c.start("a", 300)
    feed(c, [0, 1, 2, 3, 4])
    c.drop()
    assert c.start("b", 300) is None


class FakeClock:
    def __init__(self, win, monkeypatch):
        self.pos, self.state = 0.0, PLAYING
        monkeypatch.setattr(win, "_play_clock", lambda: (self.pos, self.state == PLAYING))

    def play(self, win, until, step=0.5):
        while self.pos < until:
            self.pos += step
            win._count_tick()


def test_window_counts_a_deck_song_and_queues_it_for_moum_deck(qtbot, lib, monkeypatch):
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    song = track(win, "Song 0")                               # a moum deck song, 8 s long
    win._count_start(queue_item(song))
    clock.play(win, 3.5)
    assert song.play_count == 0
    clock.play(win, 4.5)
    assert song.play_count == 1 and song.last_played_at
    st = win.pdb.song_stats()[path_key(song.path)]
    assert st.play_count == 1 and st.last_played_at == song.last_played_at
    [d] = win.pdb.deck_changes()
    assert (d.kind, d.path) == ("play", song.path)
    assert d.value.endswith("+00:00") and O.deck_time(d.value) == O.deck_time(song.last_played_at)   # UTC (PC-5)
    clock.play(win, 8.0)
    assert song.play_count == 1                               # once per start
    clock.pos = 0.0
    win._count_start(queue_item(song))                        # repeat: started again
    clock.play(win, 4.5)
    assert song.play_count == 2 and len(win.pdb.deck_changes()) == 2


def test_window_skip_and_pause(qtbot, lib, monkeypatch):
    win = build(qtbot)
    clock = FakeClock(win, monkeypatch)
    a, b = track(win, "Song 1"), track(win, "Song 2")
    win._count_start(queue_item(a))
    clock.play(win, 1.0)
    clock.state = PAUSED
    clock.play(win, 3.0)                                      # paused: not listened
    clock.state = PLAYING
    clock.play(win, 3.0)
    win._count_start(queue_item(b))
    assert a.skip_count == 0                                  # 1 s listened: not a skip
    clock.pos = 0.0
    clock.play(win, 2.5)
    win._count_start(queue_item(a))
    assert b.skip_count == 1 and win.pdb.song_stats()[path_key(b.path)].skip_count == 1
    assert win.pdb.deck_changes() == []                       # skips are not sent to moum deck


def test_counts_come_back_after_a_restart_and_sort(qtbot, lib):
    db = PlayerDB()
    for _ in range(3):
        db.record_play(str(lib / "3.wav"))
    db.record_play(str(lib / "5.wav"))
    db.close()
    win = build(qtbot)
    assert track(win, "Song 3").play_count == 3 and track(win, "Song 5").play_count == 1
    assert track(win, "Song 0").play_count == 0
    most = win.cache.sort(win.cache.tracks, "plays", desc=True)
    assert [t.title for t in most[:2]] == ["Song 3", "Song 5"]
    recent = win.cache.sort(win.cache.tracks, "played", desc=True)
    assert recent[0].title in ("Song 3", "Song 5") and recent[-1].last_played_at == ""


def test_columns_are_in_the_popover_and_paint(qtbot, lib):
    assert {"plays", "played", "skips"} <= set(OPTIONAL)
    win = build(qtbot)
    assert not any(c[0] in ("plays", "played") for c in visible_columns(win.effective_cols()))     # off by default
    win.set_column("plays", True)
    win.set_column("played", True)
    assert [c[0] for c in visible_columns(win.effective_cols()) if c[0] in ("plays", "played")] == ["plays", "played"]
    win.grab()
    QApplication.processEvents()
    assert win.settings.get("columns")["plays"] is True


@pytest.mark.parametrize("lang,head", [("ja", "再生回数"), ("en", "Plays")])
def test_columns_menu_names(qtbot, lib, lang, head):
    from moum_player.ui.i18n import tr

    win = build(qtbot)
    win.set_language(lang)
    assert tr("Plays") == head


def test_real_playback_counts_through_the_engine(qtbot, lib):
    """The engine's own "track" event and position, pulled 0.5 s at a time like the audio device would."""
    win = build(qtbot)
    win.songs_pane.activated_row.emit(win.songs_pane.tmodel.tracks.index(track(win, "Song 0")))
    out = win.engine._output
    song = track(win, "Song 0")
    for _ in range(7):                                       # 3.5 s
        out.pull(4000)
        win.tick()
    assert song.play_count == 0 and win.engine.state == PLAYING
    for _ in range(3):                                       # past 4 s (half of 8 s)
        out.pull(4000)
        win.tick()
    assert song.play_count == 1 and win.pdb.song_stats()[path_key(song.path)].play_count == 1


def test_a_play_while_shown_moves_the_song_in_the_sort(qtbot, lib, monkeypatch):
    win = build(qtbot)
    most = win.cache.sorted_all("plays", True)
    assert most[0].play_count == 0
    clock = FakeClock(win, monkeypatch)
    song = track(win, "Song 6")
    win._count_start(queue_item(song))
    clock.play(win, 4.5)
    assert win.cache.sorted_all("plays", True)[0] is song
    assert win.cache.sorted_all("played", True)[0] is song
    win._header_sort("plays", True)
    assert win.songs_pane.tmodel.tracks[0] is song
