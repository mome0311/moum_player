# Third-party notices

moum player is licensed under the GNU General Public License, version 3 or (at your option) any later
version (see `LICENSE`). The choice of GPL follows docs/P0_PROPOSAL.md section 8 / decision D3: later
phases will import `mutagen` (GPL-2.0-or-later) for tags, which makes the combined work GPL.
This is a project decision, not legal advice.

## Bundled

- **Inter Tight** (fonts in `src/moum_player/ui/fonts/`): Copyright 2022 The Inter Project Authors,
  SIL Open Font License 1.1 (`src/moum_player/ui/fonts/OFL.txt`). Used unmodified.
  Details: `src/moum_player/ui/fonts/THIRD_PARTY_NOTICE.md`.

## Python dependencies (installed by pip, not bundled)

| Package | License |
|---|---|
| PySide6 / Qt for Python | LGPL-3.0 (Qt itself: LGPL-3.0 / GPL / commercial) |
| sounddevice | MIT (uses PortAudio, MIT-style) |
| soundfile | BSD-3-Clause (uses libsndfile, LGPL-2.1+; the wheel bundles libsndfile) |
| numpy | BSD-3-Clause |
| pytest, pytest-qt | MIT |

Licenses are listed from knowledge of these projects, not re-verified against each release; check
before distributing a build.

## Optional, not bundled

- **ffmpeg** (m4a / ALAC playback): found on PATH (or `MOUM_PLAYER_FFMPEG`) and run as a separate
  process. Not shipped with moum player.
- **winrt-** packages (SMTC media keys): optional, see `requirements-optional.txt`.

## Reference code

Some modules are adapted from moum deck (same author): `ui/i18n.py` (dictionary-based translation),
`ui/theme.py` colour tokens and font loading, the device `(name, host API)` resolution idea from
`audio/engine.py`, and the test isolation approach in `tests/conftest.py`.
