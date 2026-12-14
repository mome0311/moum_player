"""Finding and installing ffmpeg (Qt-free). Safety measures ported from moum deck's ffmpeg_setup.py.

ffmpeg is optional: m4a / ALAC (and mp3 when libsndfile cannot) are decoded by an ffmpeg subprocess.

Lookup order (`find_ffmpeg`):
  1. `MOUM_PLAYER_FFMPEG` (environment; development / tests),
  2. a file the user picked with Settings › Library › ffmpeg › Locate… (`set_custom_path`),
  3. moum player's own copy: <MOUM_PLAYER_APP_DATA_DIR>/ffmpeg/ffmpeg.exe,
  4. moum deck's own copy: <MOUM_DECK_APP_DATA_DIR>/ffmpeg/ffmpeg.exe - only read, never written:
     when deck already installed it, nothing has to be downloaded again,
  5. PATH.

Installing is always the user's explicit click (Install ffmpeg in the toast, Install… in Settings).
Windows only: the "essentials" build published by gyan.dev (the build ffmpeg.org's download page links
to, the same source moum deck uses) is downloaded over HTTPS only, cut off above MAX_DOWNLOAD, checked
against the SHA-256 published at a separate URL next to it, and only `<top>/bin/ffmpeg.exe` is read from
the zip. It is unpacked and run (`ffmpeg -version`) in a temporary folder first and moved into place only
when it runs. Nothing is bundled or redistributed with moum player: the user downloads the (GPL) build.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from . import paths

WIN_ZIP_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
WIN_SHA_URL = WIN_ZIP_URL + ".sha256"
SOURCE_NAME = "gyan.dev (ffmpeg release essentials build for Windows)"
# The same build is published as a GitHub release (gyan.dev links it as its mirror). GitHub shows each file's
# SHA-256 itself, so a checksum swapped on gyan.dev alone no longer passes: both must give the same one.
MIRROR_URL = "https://api.github.com/repos/GyanD/codexffmpeg/releases/latest"
MIRROR_NAME = "GitHub (GyanD/codexffmpeg)"
_MIRROR_ASSET = re.compile(r"^ffmpeg-(\d+(?:\.\d+){0,3})-essentials_build\.zip$")
INFO_FILE = "install.json"            # managed_dir(): which version was installed, its checksum, when
DOWNLOAD_PAGE = "https://ffmpeg.org/download.html"
SIZE_HINT_MB = 100                    # what the dialog says ("about 100 MB")
MAX_DOWNLOAD = 400 * 1024 * 1024      # a runaway / wrong download is cut off here
MAX_EXE = 300 * 1024 * 1024           # the unpacked ffmpeg.exe (a zip bomb is cut off here)
_EXE = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"

# replaced in tests (no network there)
_urlopen = urllib.request.urlopen

logger = logging.getLogger(__name__)


class InstallError(Exception):
    """Installation failed; the message (English) says why, for the dialog and the log."""


class Cancelled(InstallError):
    pass


# ---- where ----------------------------------------------------------------------------------------------
def managed_dir() -> Path:
    """moum player's own copy lives here."""
    return paths.app_data_dir() / "ffmpeg"


def deck_dir() -> Path:
    """moum deck's own copy (read only; never created or written by moum player)."""
    return paths.deck_app_data_dir() / "ffmpeg"


_custom: str | None = None


def set_custom_path(path: str | None) -> None:
    """A file the user picked (Locate…); "" / None = none."""
    global _custom
    _custom = path or None
    invalidate()


def custom_path() -> str | None:
    return _custom


def candidates() -> list[tuple[str, Path]]:
    """(where, path) in lookup order, without PATH."""
    out = []
    env = os.environ.get("MOUM_PLAYER_FFMPEG")
    if env:
        out.append(("env", Path(env)))
    if _custom:
        out.append(("custom", Path(_custom)))
    out.append(("player", managed_dir() / _EXE))
    out.append(("deck", deck_dir() / _EXE))
    return out


_found: tuple[tuple, float, tuple[str, str] | None] | None = None
_TTL = 5.0      # seconds a lookup is reused (song lists ask often; a new PATH is seen soon enough)


def _key() -> tuple:
    return (os.environ.get("MOUM_PLAYER_FFMPEG"), os.environ.get("MOUM_PLAYER_APP_DATA_DIR"),
            os.environ.get("MOUM_DECK_APP_DATA_DIR"), os.environ.get("PATH"), _custom)


def invalidate() -> None:
    global _found
    _found = None


def locate() -> tuple[str, str] | None:
    """(where, path) of the ffmpeg to use - where: env / custom / player / deck / path - or None."""
    global _found
    key, now = _key(), time.monotonic()
    if _found is not None and _found[0] == key and now - _found[1] < _TTL:
        return _found[2]
    res = None
    for where, p in candidates():
        if p.is_file():
            res = (where, str(p))
            break
    if res is None:
        from .platform.sysexe import which

        w = which("ffmpeg")
        if w:
            res = ("path", w)
    _found = (key, now, res)
    return res


def find_ffmpeg() -> str | None:
    r = locate()
    return r[1] if r else None


def can_install() -> bool:
    """Can moum player install ffmpeg by itself here? (Windows; elsewhere: the download page.)"""
    return sys.platform == "win32"


# ---- install ------------------------------------------------------------------------------------------
def parse_sha256(text: str) -> str:
    """The first 64-hex-digit word of a `.sha256` file ('<hash>' or '<hash>  <name>')."""
    for word in text.split():
        if len(word) == 64 and all(c in "0123456789abcdefABCDEF" for c in word):
            return word.lower()
    raise InstallError("the published checksum could not be read")


def _download(url: str, dest: Path, progress: Callable[[int, int], None] | None = None,
              cancel: Callable[[], bool] | None = None, limit: int | None = None) -> None:
    limit = MAX_DOWNLOAD if limit is None else limit
    if not url.lower().startswith("https://"):
        raise InstallError("refusing a non-HTTPS download")
    request = urllib.request.Request(url, headers={"User-Agent": "moum-player"})
    try:
        with _urlopen(request, timeout=30) as resp, open(dest, "wb") as out:
            final = getattr(resp, "geturl", lambda: url)() or url
            if not str(final).lower().startswith("https://"):
                raise InstallError("refusing a non-HTTPS download")
            total = int(resp.headers.get("Content-Length") or 0)
            if total > limit:
                raise InstallError("the download is larger than expected")
            done = 0
            while True:
                if cancel is not None and cancel():
                    raise Cancelled("cancelled")
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                done += len(chunk)
                if done > limit:
                    raise InstallError("the download is larger than expected")
                out.write(chunk)
                if progress:
                    progress(done, total)
    except InstallError:
        raise
    except (OSError, ValueError) as exc:
        raise InstallError(f"could not download ffmpeg: {exc}") from exc


def mirror_checksum(text: str) -> tuple[str, str]:
    """(version, sha256) of the essentials zip in the GitHub release JSON (MIRROR_URL)."""
    try:
        rel = json.loads(text)
    except ValueError as exc:
        raise InstallError("the checksum on the GitHub mirror could not be read") from exc
    for a in (rel.get("assets") or []) if isinstance(rel, dict) else []:
        m = _MIRROR_ASSET.match(str(a.get("name") or "")) if isinstance(a, dict) else None
        digest = str(a.get("digest") or "") if m else ""
        if m and digest.lower().startswith("sha256:"):
            return m.group(1), parse_sha256(digest.split(":", 1)[1])
    raise InstallError("the checksum on the GitHub mirror could not be read")


def installed_info() -> dict:
    """What install() wrote next to moum player's own copy: version, sha256, source, installed (UTC).
    {} when there is none (an older install, another copy) or it cannot be read."""
    try:
        info = json.loads((managed_dir() / INFO_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _extract_exe(zip_path: Path, dest: Path) -> None:
    """Only `<top>/bin/ffmpeg.exe` is read from the archive (no other member is ever extracted)."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            member = next((i for i in z.infolist()
                           if i.filename.replace("\\", "/").lower().endswith("/bin/ffmpeg.exe")), None)
            if member is None:
                raise InstallError("ffmpeg.exe was not found in the download")
            if member.file_size > MAX_EXE:
                raise InstallError("ffmpeg.exe in the download is larger than expected")
            with z.open(member) as src, open(dest, "wb") as out:
                copied = 0
                for block in iter(lambda: src.read(1 << 20), b""):
                    copied += len(block)
                    if copied > MAX_EXE:
                        raise InstallError("ffmpeg.exe in the download is larger than expected")
                    out.write(block)
    except zipfile.BadZipFile as exc:
        raise InstallError("the download is not a valid archive") from exc


def _verify_runs(exe: str) -> None:
    try:
        subprocess.run([exe, "-version"], capture_output=True, check=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError(f"the downloaded ffmpeg does not run: {exc}") from exc


def install(progress: Callable[[int, int], None] | None = None, cancel: Callable[[], bool] | None = None,
            zip_url: str = WIN_ZIP_URL, sha_url: str = WIN_SHA_URL, mirror_url: str = MIRROR_URL) -> str:
    """Download, check and install ffmpeg into managed_dir(); returns its path. Raises InstallError
    (Cancelled when `cancel()` turned true). Nothing is left in managed_dir() on failure."""
    if not can_install():
        raise InstallError("automatic installation is not available on this system")
    with tempfile.TemporaryDirectory(prefix="moum_player_ffmpeg_") as tmp:
        tmp = Path(tmp)
        sha_file = tmp / "ffmpeg.zip.sha256"
        _download(sha_url, sha_file, None, cancel, limit=64 * 1024)
        expected = parse_sha256(sha_file.read_text(errors="ignore"))
        mirror_file = tmp / "mirror.json"
        try:
            _download(mirror_url, mirror_file, None, cancel, limit=2 * 1024 * 1024)
        except InstallError as exc:                  # GitHub allows 60 requests an hour per address (review R4)
            code = getattr(exc.__cause__, "code", None)
            if code in (403, 429):
                raise InstallError("GitHub, where the checksum is checked, cannot be reached right now "
                                   "(too many requests from this network): try again later") from exc
            raise
        version, mirrored = mirror_checksum(mirror_file.read_text(encoding="utf-8", errors="ignore"))
        if mirrored != expected:
            raise InstallError("the checksum on gyan.dev and the one on its GitHub mirror differ "
                               "(a new version may be coming out: try again later)")
        archive = tmp / "ffmpeg.zip"
        _download(zip_url, archive, progress, cancel)
        if cancel is not None and cancel():
            raise Cancelled("cancelled")
        if _sha256(archive) != expected:
            raise InstallError("the download does not match its published checksum")
        staged = tmp / _EXE
        _extract_exe(archive, staged)
        _verify_runs(str(staged))
        if cancel is not None and cancel():
            raise Cancelled("cancelled")
        target_dir = managed_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        final = target_dir / _EXE
        part = target_dir / (_EXE + ".part")
        shutil.move(str(staged), str(part))
        os.replace(part, final)
        info = {"version": version, "sha256": expected, "source": zip_url, "checked_with": mirror_url,
                "installed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            (target_dir / INFO_FILE).write_text(json.dumps(info, indent=1), encoding="utf-8")
        except OSError:
            pass                                      # only the record is missing; ffmpeg itself is in place
        logger.info("installed ffmpeg %s (sha256 %s) from %s", version, expected, zip_url)
    invalidate()
    return str(final)
