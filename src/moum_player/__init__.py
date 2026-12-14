# SPDX-License-Identifier: GPL-3.0-or-later
"""moum player - a music player that reads the moum deck library (read-only)."""
__version__ = "1.3.10"
APP_NAME = "moum player"
APP_USER_MODEL_ID = "moum.player.1"   # differs from moum deck's, so the taskbar keeps them apart
# Where "Check for updates" looks: the GitHub project as "owner/name" (e.g. "someone/moum-player"). While this is
# empty, Settings > Online shows "not configured" and moum player makes no update request at all.
UPDATE_REPO = ""
# Settings › Online › Updates only opens this page in the browser (no update request is ever made).
PROJECT_URL = "https://github.com/mome0311/moum_player"
