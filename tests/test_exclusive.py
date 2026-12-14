"""Exclusive mode: WASAPI device choice, rate choice, the fall back to shared mode, and the engine reopening the
output at the same position. The sounddevice layer is faked; no audio device is touched."""
import numpy as np
import pytest

from moum_player.audio import devices, output
from moum_player.audio.devices import DeviceInfo, exclusive_rates, exclusive_target
from moum_player.audio.engine import PAUSED, PLAYING, PlayerEngine
from moum_player.audio.output import NullOutput, SoundDeviceOutput
from moum_player.audio.queue import QueueItem
from moum_player.settings import Settings
from synth import write_audio

REAL_OPEN = SoundDeviceOutput.open          # conftest replaces it with a guard for every test: this is the real one


class FakeExtra:
    def __init__(self, exclusive=False):
        self.exclusive = exclusive


class FakeStream:
    def __init__(self, log, **kw):
        self.kw = kw
        self.active = False
        log.append(self)

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        self.active = False


class FakeSD:
    """Two output endpoints, each listed by MME (name cut at 31 chars), DirectSound and WASAPI."""
    LONG = "Speakers (Realtek High Definition Audio)"

    def __init__(self, wasapi=True, bad_rates=(), busy=False, listed=None):
        self.hostapis = [{"name": "MME"}, {"name": "Windows DirectSound"}] + ([{"name": "Windows WASAPI"}] if wasapi else [])
        self.devices = []
        for api, idx in ((0, 0), (1, 1), (2, 2)):
            if api < len(self.hostapis):
                self.devices.append({"name": self.LONG[:31] if api == 0 else self.LONG, "hostapi": api,
                                     "max_output_channels": 2, "default_samplerate": 48000.0})
        self.default = type("D", (), {"device": (0, 0)})()
        self.bad_rates, self.busy = set(bad_rates), busy
        self.streams: list[FakeStream] = []
        self.checked: list[tuple] = []

    def query_hostapis(self):
        return self.hostapis

    def query_devices(self, device=None):
        return self.devices if device is None else self.devices[int(device)]

    WasapiSettings = FakeExtra

    def check_output_settings(self, device=None, **kw):
        self.checked.append((device, kw["samplerate"]))
        if kw["samplerate"] in self.bad_rates:
            raise OSError("Invalid sample rate")

    def OutputStream(self, **kw):
        extra = kw.get("extra_settings")
        if extra is not None and extra.exclusive and self.busy:
            raise OSError("Device unavailable (exclusive mode refused)")
        return FakeStream(self.streams, **kw)


@pytest.fixture
def fake(monkeypatch):
    def install(**kw):
        sd = FakeSD(**kw)
        monkeypatch.setattr(devices, "_sd", lambda: sd)
        monkeypatch.setattr(devices, "exclusive_available", lambda: True)
        monkeypatch.setattr(SoundDeviceOutput, "open", REAL_OPEN)
        return sd

    return install


def render(frames):
    return np.zeros((frames, 2), np.float32)


# ---- choosing the device and the rate ------------------------------------------------------------------------
def info(sd):
    return [DeviceInfo(i, d["name"], sd.hostapis[d["hostapi"]]["name"], d["default_samplerate"], 2)
            for i, d in enumerate(sd.devices)]


def test_target_is_the_wasapi_device_of_the_same_endpoint():
    sd = FakeSD()
    devs = info(sd)
    assert exclusive_target(("Speakers (Realtek High Definition Audio)", "Windows WASAPI"), devs).index == 2
    assert exclusive_target((FakeSD.LONG[:31], "MME"), devs).index == 2                  # MME's cut name matches
    assert exclusive_target((FakeSD.LONG, "Windows DirectSound"), devs).index == 2
    assert exclusive_target(None, devs, default_name=FakeSD.LONG[:31]).index == 2         # the system default
    assert exclusive_target(("Headphones (USB)", "MME"), devs) is None                    # another endpoint
    assert exclusive_target(None, info(FakeSD(wasapi=False))) is None


def test_rates_to_try_start_with_the_file_then_the_device():
    assert exclusive_rates(96000, 48000.0)[:2] == [96000, 48000]
    assert exclusive_rates(None, 44100.0)[0] == 44100 and len(set(exclusive_rates(48000, 48000.0))) == len(exclusive_rates(48000, 48000.0))


# ---- the output ------------------------------------------------------------------------------------------------
def test_exclusive_opens_the_wasapi_device_at_the_files_rate(fake):
    sd = fake()
    out = SoundDeviceOutput()
    rate = out.open(None, 44100, render, exclusive=True)
    s = sd.streams[-1]
    assert rate == 44100 and out.exclusive_active and out.exclusive_fallback == ""
    assert s.kw["device"] == 2 and s.kw["extra_settings"].exclusive is True and s.kw["samplerate"] == 44100


def test_unsupported_file_rate_falls_to_the_devices_rate(fake):
    sd = fake(bad_rates=(44100,))
    out = SoundDeviceOutput()
    assert out.open(None, 44100, render, exclusive=True) == 48000 and out.exclusive_active
    assert [r for _d, r in sd.checked][:2] == [44100, 48000]


def test_a_non_wasapi_choice_uses_its_wasapi_twin(fake):
    sd = fake()
    out = SoundDeviceOutput()
    out.open((FakeSD.LONG[:31], "MME"), None, render, exclusive=True)
    assert sd.streams[-1].kw["device"] == 2 and out.exclusive_active


def test_no_wasapi_device_means_shared_mode_and_a_reason(fake):
    sd = fake(wasapi=False)
    out = SoundDeviceOutput()
    out.open((FakeSD.LONG[:31], "MME"), None, render, exclusive=True)
    assert not out.exclusive_active and out.exclusive_fallback == "no_wasapi"
    assert sd.streams[-1].kw["device"] == 0 and sd.streams[-1].kw.get("extra_settings") is None


def test_busy_device_falls_back_to_shared_mode(fake):
    sd = fake(busy=True)
    out = SoundDeviceOutput()
    rate = out.open(None, None, render, exclusive=True)
    assert rate == 48000 and not out.exclusive_active and out.exclusive_fallback.startswith("failed")
    assert sd.streams[-1].kw.get("extra_settings") is None                                  # a shared stream was opened


def test_exclusive_off_never_touches_wasapi_settings(fake):
    sd = fake()
    out = SoundDeviceOutput()
    out.open(None, None, render)
    assert sd.streams[-1].kw.get("extra_settings") is None and not out.exclusive_active and sd.checked == []


def test_not_windows_reports_unsupported_and_plays_shared(fake, monkeypatch):
    sd = fake()
    monkeypatch.setattr(devices, "exclusive_available", lambda: False)
    out = SoundDeviceOutput()
    out.open(None, None, render, exclusive=True)
    assert out.exclusive_fallback == "unsupported" and sd.streams[-1].kw.get("extra_settings") is None


# ---- the engine -------------------------------------------------------------------------------------------------
class Fake(NullOutput):
    refuse = False
    opened: list = []

    def open(self, device, samplerate, render, exclusive=False):
        Fake.opened.append((device, samplerate, exclusive))
        super().open(device, samplerate, render)
        self.exclusive_active = exclusive and not Fake.refuse
        self.exclusive_fallback = "failed: busy" if exclusive and Fake.refuse else ""
        return self.samplerate


@pytest.fixture(autouse=True)
def _reset_fake():
    Fake.refuse, Fake.opened = False, []


def engine(tmp_path, seconds=4):
    p = write_audio(tmp_path / "a.wav", seconds * 8000, 8000, kind="ramp", subtype="FLOAT")
    e = PlayerEngine(output_factory=lambda: Fake(8000), threaded=False)
    e.set_volume(1.0)
    e.set_queue([QueueItem(0, str(p), "t", duration=float(seconds))], 0)
    return e


def test_engine_asks_for_the_files_rate_only_in_exclusive_mode(tmp_path):
    e = engine(tmp_path)
    assert Fake.opened[0] == (None, None, False)
    e.set_exclusive(True)
    assert Fake.opened[-1] == (None, 8000, True) and e.exclusive_active


def test_switching_exclusive_reopens_at_the_same_position(tmp_path):
    e = engine(tmp_path)
    for _ in range(8):
        e._output.pull(500)
    e.service()
    pos = e.position()
    assert pos == pytest.approx(0.5, abs=0.01)
    e.set_exclusive(True)
    assert e.position() == pytest.approx(pos, abs=0.02) and e.state == PLAYING
    e.set_exclusive(False)
    assert e.position() == pytest.approx(pos, abs=0.02) and not e.exclusive_active
    assert [o[2] for o in Fake.opened] == [False, True, False]


def test_switching_while_paused_stays_paused(tmp_path):
    e = engine(tmp_path)
    e._output.pull(800)
    e.pause()
    pos = e.position()
    e.set_exclusive(True)
    assert e.state == PAUSED and e.position() == pytest.approx(pos, abs=0.02)


def test_busy_device_gives_an_event_and_playback_continues(tmp_path):
    Fake.refuse = True
    e = engine(tmp_path)
    e.drain_events()
    e.set_exclusive(True)
    ev = e.drain_events()
    assert ("exclusive_fallback", "failed: busy") in ev
    assert e.state == PLAYING and not e.exclusive_active
    assert np.max(np.abs(e._output.pull(500))) > 0                                           # still sounding


def test_setting_the_same_value_does_not_reopen(tmp_path):
    e = engine(tmp_path)
    n = len(Fake.opened)
    e.set_exclusive(False)
    assert len(Fake.opened) == n


def test_exclusive_set_before_the_output_exists_is_used_on_first_open(tmp_path):
    e = PlayerEngine(output_factory=lambda: Fake(8000), threaded=False)
    e.set_exclusive(True)
    assert e._output is None
    p = write_audio(tmp_path / "a.wav", 8000, 8000, subtype="FLOAT")
    e.set_queue([QueueItem(0, str(p), "t", duration=1.0)], 0)
    assert Fake.opened[0][2] is True and e.exclusive_active


# ---- the settings ------------------------------------------------------------------------------------------------
def test_new_settings_keys_are_validated(tmp_path):
    p = tmp_path / "s.json"
    for raw, want in (
        ('{"exclusive_mode": true, "crossfade_sec": 5, "volume_levelling": "album"}', (True, 5, "album")),
        ('{"exclusive_mode": "yes", "crossfade_sec": 99, "volume_levelling": "loud"}', (False, 12, "off")),
        ('{"exclusive_mode": 1, "crossfade_sec": -3, "volume_levelling": 3}', (False, 0, "off")),
        ('{"crossfade_sec": true}', (False, 0, "off")),
        ('{"crossfade_sec": 2.7}', (False, 0, "off")),
        ("{}", (False, 0, "off")),
    ):
        p.write_text(raw, encoding="utf-8")
        s = Settings(p)
        assert (s.get("exclusive_mode"), s.get("crossfade_sec"), s.get("volume_levelling")) == want, raw


# ---- review fixes ----------------------------------------------------------------------------------------------
class StartFails(Fake):
    fail_exclusive_start = True

    def start(self):
        if self.exclusive_active and StartFails.fail_exclusive_start:
            raise OSError("device grabbed by another app")
        super().start()


def test_exclusive_stream_that_will_not_start_falls_back_to_shared(tmp_path):
    p = write_audio(tmp_path / "a.wav", 4 * 8000, 8000, kind="ramp", subtype="FLOAT")
    e = PlayerEngine(output_factory=lambda: StartFails(8000), threaded=False)
    e.set_volume(1.0)
    e.exclusive = True
    e.set_queue([QueueItem(0, str(p), "t", duration=4.0)], 0)
    ev = e.drain_events()
    assert any(v[0] == "exclusive_fallback" and v[1].startswith("failed") for v in ev)
    assert e.state == PLAYING and not e.exclusive_active and e._output is not None
    assert np.max(np.abs(e._output.pull(500))) > 0


def test_a_failed_start_never_leaves_a_dead_output_behind(tmp_path):
    class Dead(Fake):
        def start(self):
            raise OSError("no")

    p = write_audio(tmp_path / "a.wav", 8000, 8000, subtype="FLOAT")
    e = PlayerEngine(output_factory=lambda: Dead(8000), threaded=False)
    e.set_queue([QueueItem(0, str(p), "t", duration=1.0)], 0)
    assert e._output is None and e.samplerate == 0
    assert any(v[0] == "error" for v in e.drain_events())


def test_reopening_the_output_is_not_a_new_song_event(tmp_path):
    e = engine(tmp_path)
    e.drain_events()
    e.set_exclusive(True)
    assert not [v for v in e.drain_events() if v[0] == "track"]
