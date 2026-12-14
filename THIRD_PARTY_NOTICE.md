# Third-party notices

moum player is licensed under the GNU General Public License, version 3 or (at your option) any later
version (see `LICENSE`). The choice of GPL follows docs/P0_PROPOSAL.md section 8 / decision D3: moum
player imports `mutagen` (GPL-2.0-or-later) for tags (from UI stage U1: album artwork), which makes the
combined work GPL.
This is a project decision, not legal advice.

## Bundled

- **Inter Tight** (fonts in `src/moum_player/ui/fonts/`): Copyright 2022 The Inter Project Authors,
  SIL Open Font License 1.1 (`src/moum_player/ui/fonts/OFL.txt`). Used unmodified.
  Details: `src/moum_player/ui/fonts/THIRD_PARTY_NOTICE.md`.

## Python dependencies

Installed by pip when moum player runs from source. **The Windows installer (Setup.exe) bundles them**,
with the Python runtime, in `<install folder>\python`; each package keeps its own license files there
(`python\Lib\site-packages\<package>-<version>.dist-info`). Qt and the other LGPL parts stay separate
DLLs and modules, so they can be replaced.

| Package | License |
|---|---|
| Python (the Windows "embeddable" runtime, from python.org; Windows installer only) | PSF License 2.0. It includes OpenSSL, libffi, SQLite, bzip2, xz, zlib, expat and mpdecimal under their own permissive licenses, listed at https://docs.python.org/3/license.html |
| PySide6 / Qt for Python (`PySide6_Essentials` and `shiboken6`) | LGPL-3.0 (Qt itself: LGPL-3.0 / GPL / commercial) |
| sounddevice | MIT (uses PortAudio, MIT-style; the Windows wheel bundles PortAudio) |
| soundfile | BSD-3-Clause (uses libsndfile, LGPL-2.1+; the wheel bundles libsndfile and the codec libraries it uses for Ogg Vorbis / Opus, FLAC and MP3) |
| numpy | BSD-3-Clause (the Windows wheel bundles OpenBLAS, BSD-3-Clause, and the GCC runtime, GPL-3.0 with the runtime library exception) |
| mutagen (https://github.com/quodlibet/mutagen) | GPL-2.0-or-later. Reads embedded album artwork (`library/artwork.py`); nothing is written to files |
| truststore (https://github.com/sethmlarson/truststore) | MIT. Lets the online lookups (MusicBrainz, Cover Art Archive) verify HTTPS certificates with the operating system's certificate store (`library/online_lookup.py`) |
| cffi, pycparser (needed by sounddevice / soundfile) | MIT, BSD-3-Clause |
| typing_extensions (needed by soundfile) | PSF License 2.0 |
| pytest, pytest-qt (tests only; not in the Windows installer) | MIT |

Licenses are listed from knowledge of these projects, not re-verified against each release; check
before distributing a build.

## Optional, not bundled

- **ffmpeg** (m4a / ALAC playback), run as a separate process. **Not shipped or redistributed with moum
  player.** Lookup order (`src/moum_player/ffmpeg_setup.py`): `MOUM_PLAYER_FFMPEG`, a file chosen in
  Settings › Library › ffmpeg › Locate…, moum player's own copy (`<app data>/ffmpeg/ffmpeg.exe`), moum
  deck's own copy (`<moum deck app data>/ffmpeg/ffmpeg.exe`, only read), then PATH.
  On Windows the user can install it from the app (Install ffmpeg in the "can't be played" notice, or
  Settings › Library › ffmpeg › Install…): only after the user's click, moum player downloads the
  "release essentials" build published by **gyan.dev** (https://www.gyan.dev/ffmpeg/builds/ - the build
  ffmpeg.org's download page links to; the same source moum deck uses) over HTTPS, checks it against the
  SHA-256 published next to it, keeps only `bin/ffmpeg.exe` and saves it in moum player's own folder. That
  build is licensed under the **GNU GPL v3** (ffmpeg: https://ffmpeg.org/legal.html); the user obtains it
  from its publisher, moum player does not include it.
- **winrt-** packages (SMTC media keys): optional, see `requirements-optional.txt`.

## Icons and design

- The icons are the SVG shapes of the moum player UI mock-up (`mock/.../moum player UI.dc.html`,
  made for this project), reproduced in `src/moum_player/ui/icons.py`. No third-party icon set is used.

## Reference code

Some modules are adapted from moum deck (same author): `ui/i18n.py` (dictionary-based translation),
`ui/theme.py` font loading, `library/artwork.py` and `ui/artwork_cache.py` (embedded covers, thumbnail cache), the device `(name, host API)` resolution idea from
`audio/engine.py`, and the test isolation approach in `tests/conftest.py`.
