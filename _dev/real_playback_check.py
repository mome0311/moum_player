r"""Phase 2 real check: generated clips (a few seconds, low level) through the REAL SoundDeviceOutput.
Everything lives in _dev/sandbox_audio (generated here; no real music, no real settings). Quiet on purpose.
Run:  venv\Scripts\python.exe _dev\real_playback_check.py"""
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from mutagen.flac import FLAC  # noqa: E402

from moum_player.audio import devices  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.levelling import LevelResolver  # noqa: E402
from moum_player.audio.output import SoundDeviceOutput  # noqa: E402
from moum_player.audio.queue import QueueItem  # noqa: E402

D = ROOT / "_dev" / "sandbox_audio"
D.mkdir(exist_ok=True)
RATE = 44100


def tone(name, freq, seconds, album, track, gain_db=None, peak=None):
    t = np.arange(int(seconds * RATE)) / RATE
    x = (0.25 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    p = D / f"{name}.flac"
    sf.write(str(p), np.stack([x, x], 1), RATE, subtype="PCM_16")
    if gain_db is not None:
        f = FLAC(str(p))
        f["replaygain_track_gain"] = f"{gain_db:+.2f} dB"
        f["replaygain_album_gain"] = f"{gain_db / 2:+.2f} dB"
        f["replaygain_track_peak"] = f"{peak:.6f}"
        f.save()
    return QueueItem(len(name), str(p), name, "gen", album, float(seconds), track_number=track, disc_number=1)


def play(engine, seconds):
    t0 = time.time()
    events = []
    while time.time() - t0 < seconds:
        engine.service()
        events += engine.drain_events()
        time.sleep(0.05)
    return events


def main():
    devs = devices.list_output_devices()
    print("output devices:", len(devs), "; WASAPI:", [d.label for d in devs if devices.is_wasapi(d.hostapi)][:4])
    a = tone("A_440", 440, 4, "Album One", 1, gain_db=-3.0, peak=0.25)
    b = tone("B_660", 660, 4, "Album Two", 1, gain_db=-6.0, peak=0.25)
    c = tone("C_550", 550, 3, "Album Two", 2, gain_db=-6.0, peak=0.25)

    e = PlayerEngine(output_factory=SoundDeviceOutput)
    e.level_resolver = LevelResolver()
    e.set_volume(0.35)                      # square taper: a low level
    e.set_levelling("album")
    e.set_crossfade(1)
    e.set_queue([a, b, c], 0)
    ev = play(e, 3.2)
    print("shared: samplerate", e.samplerate, "state", e.state, "pos %.2f" % e.position(), "level", e.current_level())
    ev += play(e, 2.4)
    print("shared: after A->B crossfade, current index", e.queue.current_index, "level", e.current_level())
    ev += play(e, 4.0)                      # B -> C is the same album, consecutive: gapless
    print("shared: events", [v for v in ev if v[0] != "state"], "underruns", e.underruns)
    e.stop()
    e.close()

    wasapi = [d for d in devs if devices.is_wasapi(d.hostapi)]
    if not wasapi:
        print("exclusive: no WASAPI device here, not tried")
        return
    e = PlayerEngine(output_factory=SoundDeviceOutput)
    e.level_resolver = LevelResolver()
    e.set_volume(0.35)
    e.set_queue([c], 0)
    play(e, 1.0)
    e.set_exclusive(True)
    ev = play(e, 2.0)
    print("exclusive: active", e.exclusive_active, "samplerate", e.samplerate, "events", ev, "state", e.state,
          "underruns", e.underruns)
    e.set_exclusive(False)
    ev = play(e, 1.0)
    print("back to shared: active", e.exclusive_active, "state", e.state, "events", ev)
    e.close()


main()
