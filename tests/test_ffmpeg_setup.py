"""ffmpeg_setup: lookup order (player copy -> moum deck's copy -> PATH) and the installer's safety measures.
Never goes online: urllib is replaced for every test here; the "download" is a local fake zip + fake .sha256."""
import hashlib
import json
import io
import os
import zipfile

import pytest

from moum_player import ffmpeg_setup
from moum_player.audio import sources
from platform_marks import windows_only

ZIP_URL = "https://example.invalid/ffmpeg-release-essentials.zip"
SHA_URL = ZIP_URL + ".sha256"
EXE = b"MZ fake ffmpeg for tests"


class FakeResp:
    def __init__(self, data: bytes, url: str, length=None):
        self._b = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data) if length is None else length)}
        self._url = url

    def read(self, n=-1):
        return self._b.read(n)

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def make_zip(extra=True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ffmpeg-7.1-essentials_build/bin/ffmpeg.exe", EXE)
        if extra:
            z.writestr("ffmpeg-7.1-essentials_build/bin/ffplay.exe", b"other exe")
            z.writestr("ffmpeg-7.1-essentials_build/README.txt", b"readme")
            z.writestr("../evil.txt", b"must never be written")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import urllib.request

    def refuse(*a, **kw):
        raise AssertionError("a test tried to go online")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(ffmpeg_setup, "_urlopen", refuse)
    monkeypatch.setattr(ffmpeg_setup, "can_install", lambda: True)
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("MOUM_PLAYER_FFMPEG", raising=False)
    ffmpeg_setup.set_custom_path(None)
    yield
    ffmpeg_setup.set_custom_path(None)
    ffmpeg_setup.invalidate()


@pytest.fixture
def server(monkeypatch):
    """Serve `files[url] = bytes` through the replaced urlopen; records the URLs asked for."""
    files, asked = {}, []

    def opener(req, timeout=30):
        url = req.full_url
        asked.append(url)
        if url not in files:
            raise OSError("404")
        return FakeResp(files[url], url)

    monkeypatch.setattr(ffmpeg_setup, "_urlopen", opener)
    return files, asked


@pytest.fixture
def ran(monkeypatch):
    runs = []
    monkeypatch.setattr(ffmpeg_setup, "_verify_runs", lambda exe: runs.append(open(exe, "rb").read()))
    return runs


MIRROR_URL = ffmpeg_setup.MIRROR_URL


def mirror_json(sha: str, version: str = "9.1") -> bytes:
    """GitHub's release JSON: each asset carries its own digest."""
    return json.dumps({"tag_name": version, "assets": [
        {"name": f"ffmpeg-{version}-full_build.zip", "digest": "sha256:" + "1" * 64},
        {"name": f"ffmpeg-{version}-essentials_build.7z", "digest": "sha256:" + "2" * 64},
        {"name": f"ffmpeg-{version}-essentials_build.zip", "digest": "sha256:" + sha},
    ]}).encode()


def publish(files, data: bytes, sha: str | None = None, mirror: str | None = None):
    files[ZIP_URL] = data
    files[SHA_URL] = f"{sha or hashlib.sha256(data).hexdigest()}  ffmpeg-release-essentials.zip\n".encode()
    files[MIRROR_URL] = mirror_json(mirror or sha or hashlib.sha256(data).hexdigest())


def install(**kw):
    return ffmpeg_setup.install(zip_url=ZIP_URL, sha_url=SHA_URL, **kw)


def tree(path):
    return sorted(str(p.relative_to(path)) for p in path.rglob("*")) if path.exists() else []


@windows_only
def test_install_checks_and_unpacks_only_ffmpeg_exe(server, ran, tmp_path):
    files, asked = server
    publish(files, make_zip())
    deck_before = tree(ffmpeg_setup.paths.deck_app_data_dir())
    seen = []
    path = install(progress=lambda d, t: seen.append((d, t)))
    target = ffmpeg_setup.managed_dir() / "ffmpeg.exe"
    assert path == str(target) and target.read_bytes() == EXE
    assert sorted(os.listdir(ffmpeg_setup.managed_dir())) == ["ffmpeg.exe", "install.json"]   # nothing else unpacked
    assert ran == [EXE]                                                    # tried before it was moved
    assert asked == [SHA_URL, MIRROR_URL, ZIP_URL] and seen and seen[-1][0] == seen[-1][1]
    info = ffmpeg_setup.installed_info()
    assert info["version"] == "9.1" and info["sha256"] == hashlib.sha256(make_zip()).hexdigest()
    assert info["source"] == ZIP_URL and info["installed"].endswith("Z")
    assert not list(tmp_path.rglob("evil.txt")) and not (tmp_path.parent / "evil.txt").exists()
    assert tree(ffmpeg_setup.paths.deck_app_data_dir()) == deck_before     # moum deck's folder untouched
    assert ffmpeg_setup.locate() == ("player", str(target))
    assert sources.find_ffmpeg() == str(target)                            # playback finds it too


def test_checksum_mismatch_installs_nothing(server, ran):
    files, _ = server
    publish(files, make_zip(), sha="0" * 64)
    with pytest.raises(ffmpeg_setup.InstallError, match="checksum"):
        install()
    assert ran == [] and not (ffmpeg_setup.managed_dir() / "ffmpeg.exe").exists()


def test_unreadable_checksum_file(server, ran):
    files, _ = server
    publish(files, make_zip())
    files[SHA_URL] = b"<html>not a checksum</html>"
    with pytest.raises(ffmpeg_setup.InstallError, match="checksum could not be read"):
        install()


def test_http_is_refused_before_any_connection(server):
    files, asked = server
    with pytest.raises(ffmpeg_setup.InstallError, match="non-HTTPS"):
        ffmpeg_setup.install(zip_url="http://example.invalid/f.zip", sha_url="http://example.invalid/f.zip.sha256")
    assert asked == []


def test_redirect_to_http_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(ffmpeg_setup, "_urlopen", lambda req, timeout=30: FakeResp(b"x", "http://evil.invalid/"))
    with pytest.raises(ffmpeg_setup.InstallError, match="non-HTTPS"):
        ffmpeg_setup._download(ZIP_URL, tmp_path / "x")


def test_too_large_download_is_cut_off(server, ran, monkeypatch):
    files, _ = server
    publish(files, make_zip())
    monkeypatch.setattr(ffmpeg_setup, "MAX_DOWNLOAD", 100)
    with pytest.raises(ffmpeg_setup.InstallError, match="larger than expected"):
        install()
    assert not ffmpeg_setup.managed_dir().joinpath("ffmpeg.exe").exists()


def test_announced_size_over_the_limit_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(ffmpeg_setup, "_urlopen", lambda req, timeout=30: FakeResp(b"x", ZIP_URL, length=10 ** 12))
    with pytest.raises(ffmpeg_setup.InstallError, match="larger than expected"):
        ffmpeg_setup._download(ZIP_URL, tmp_path / "x")


def test_zip_without_ffmpeg_exe(server, ran):
    files, _ = server
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x/bin/other.exe", b"no")
    publish(files, buf.getvalue())
    with pytest.raises(ffmpeg_setup.InstallError, match="not found in the download"):
        install()


def test_not_a_zip(server, ran):
    files, _ = server
    publish(files, b"this is not a zip file at all")
    with pytest.raises(ffmpeg_setup.InstallError, match="not a valid archive"):
        install()


def test_cancel_stops_and_installs_nothing(server, ran):
    files, _ = server
    publish(files, make_zip() + b"\0" * (600 * 1024))       # a few chunks
    state = {"n": 0}

    def progress(d, t):
        state["n"] += 1

    with pytest.raises(ffmpeg_setup.Cancelled):
        install(progress=progress, cancel=lambda: state["n"] >= 1)
    assert ran == [] and not ffmpeg_setup.managed_dir().joinpath("ffmpeg.exe").exists()


def test_downloaded_file_that_does_not_run_is_not_installed(server):
    files, _ = server
    publish(files, make_zip())                           # the fake ffmpeg.exe is not a program
    with pytest.raises(ffmpeg_setup.InstallError, match="does not run"):
        install()
    assert not ffmpeg_setup.managed_dir().joinpath("ffmpeg.exe").exists()


def test_uses_moum_deck_copy_without_downloading_or_writing(server):
    _files, asked = server
    deck_ff = ffmpeg_setup.paths.deck_app_data_dir() / "ffmpeg"
    deck_ff.mkdir(parents=True)
    exe = deck_ff / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    exe.write_bytes(EXE)
    before = (tree(deck_ff), exe.stat().st_mtime_ns)
    ffmpeg_setup.invalidate()
    assert ffmpeg_setup.locate() == ("deck", str(exe))
    assert sources.find_ffmpeg() == str(exe) and sources.can_play("x.m4a")
    assert asked == [] and (tree(deck_ff), exe.stat().st_mtime_ns) == before
    assert not ffmpeg_setup.managed_dir().exists() or not any(ffmpeg_setup.managed_dir().iterdir())


def test_lookup_order(tmp_path, monkeypatch):
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    deck = ffmpeg_setup.deck_dir()
    deck.mkdir(parents=True)
    (deck / name).write_bytes(EXE)
    own = ffmpeg_setup.managed_dir()
    own.mkdir(parents=True)
    (own / name).write_bytes(EXE)
    ffmpeg_setup.invalidate()
    assert ffmpeg_setup.locate()[0] == "player"                         # the player's own copy first
    custom = tmp_path / "chosen" / name
    custom.parent.mkdir()
    custom.write_bytes(EXE)
    ffmpeg_setup.set_custom_path(str(custom))
    assert ffmpeg_setup.locate() == ("custom", str(custom))             # Locate… wins over both
    monkeypatch.setenv("MOUM_PLAYER_FFMPEG", str(custom))
    assert ffmpeg_setup.locate()[0] == "env"
    monkeypatch.delenv("MOUM_PLAYER_FFMPEG")
    ffmpeg_setup.set_custom_path(None)
    (own / name).unlink()
    ffmpeg_setup.invalidate()
    assert ffmpeg_setup.locate()[0] == "deck"
    (deck / name).unlink()
    ffmpeg_setup.invalidate()
    assert ffmpeg_setup.locate() is None and sources.find_ffmpeg() is None


def test_path_is_last(tmp_path, monkeypatch):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    exe = bin_ / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    exe.write_bytes(EXE)
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_))
    ffmpeg_setup.invalidate()
    assert ffmpeg_setup.locate()[0] == "path"


def test_parse_sha256():
    h = "a" * 64
    assert ffmpeg_setup.parse_sha256(f"{h.upper()}  x.zip") == h
    with pytest.raises(ffmpeg_setup.InstallError):
        ffmpeg_setup.parse_sha256("nothing here")


def test_checksum_swapped_on_gyan_alone_is_refused_before_the_download(server, ran):
    """Review S1: a .sha256 that matches a replaced zip is not enough; GitHub's own digest must agree."""
    files, asked = server
    evil = make_zip()
    publish(files, evil, mirror="a" * 64)
    with pytest.raises(ffmpeg_setup.InstallError, match="GitHub mirror differ"):
        install()
    assert ZIP_URL not in asked and ran == []
    assert not (ffmpeg_setup.managed_dir() / "ffmpeg.exe").exists()


@pytest.mark.parametrize("body", [b"not json", b"[]", json.dumps({"assets": [
    {"name": "ffmpeg-9.1-essentials_build.zip"}]}).encode(), json.dumps({"assets": [
    {"name": "ffmpeg-9.1-essentials_build.zip", "digest": "md5:abc"}]}).encode()])
def test_unreadable_mirror_installs_nothing(server, ran, body):
    files, _asked = server
    publish(files, make_zip())
    files[MIRROR_URL] = body
    with pytest.raises(ffmpeg_setup.InstallError, match="GitHub mirror could not be read"):
        install()
    assert ran == [] and ffmpeg_setup.installed_info() == {}


def test_mirror_checksum_picks_the_essentials_zip():
    assert ffmpeg_setup.mirror_checksum(mirror_json("c" * 64, "9.0.2").decode()) == ("9.0.2", "c" * 64)
