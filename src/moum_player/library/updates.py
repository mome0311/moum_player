"""Check for updates: the GitHub Releases API of UPDATE_REPO (moum_player/__init__.py), through online_lookup.Fetcher
(generic User-Agent, https only). Nothing is downloaded or installed: the answer is a version and the release page,
which the user opens in the browser.

* versions are compared as semver; a leading "v" is ignored; pre-releases are skipped unless the version you run
  is a pre-release itself;
* at most once a day (`due`); the UI also checks that the online setting is on before it calls `check`.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass

from .. import __version__
from .online_lookup import Fetcher, OfflineError

API = "https://api.github.com/repos/{repo}/releases?per_page=20"
EVERY_SEC = 24 * 3600
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SEMVER = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")

CURRENT, NEWER, FAILED = "current", "newer", "failed"


def current_repo() -> str:
    """UPDATE_REPO, read when asked (so a test can change it)."""
    from .. import UPDATE_REPO

    return UPDATE_REPO


def configured(repo: str | None = None) -> bool:
    repo = current_repo() if repo is None else repo
    return bool(_REPO.match(repo or ""))


def parse_version(text: str) -> tuple | None:
    """'v1.2.3-beta.1' -> a sortable key, or None when it is not a version. A pre-release sorts before the release."""
    m = _SEMVER.match((text or "").strip())
    if not m:
        return None
    nums = tuple(int(m.group(i) or 0) for i in (1, 2, 3))
    pre = m.group(4)
    if not pre:
        return nums, (1,)
    ids = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return nums, (0, ids)


def is_prerelease(text: str) -> bool:
    m = _SEMVER.match((text or "").strip())
    return bool(m and m.group(4))


def is_newer(candidate: str, current: str = __version__) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return a is not None and b is not None and a > b


@dataclass
class UpdateResult:
    status: str                  # current | newer | failed
    version: str = ""            # the newer version (no "v")
    url: str = ""                # its release page (https://github.com/...)
    detail: str = ""


def _page_ok(url: str, repo: str) -> bool:
    return isinstance(url, str) and url.startswith(f"https://github.com/{repo}/")


def check(fetcher: Fetcher | None = None, repo: str | None = None, current: str = __version__) -> UpdateResult:
    """Ask GitHub for the releases of `repo` and pick the newest one that may be offered."""
    repo = current_repo() if repo is None else repo
    if not configured(repo):
        return UpdateResult(FAILED, detail="not configured")
    if fetcher is None:
        from .online_lookup import default_fetcher

        fetcher = default_fetcher()
    try:
        releases = fetcher.get_json(API.format(repo=repo))
    except (OfflineError, LookupError) as exc:
        return UpdateResult(FAILED, detail=str(exc))
    if not isinstance(releases, list):
        return UpdateResult(FAILED, detail="unexpected answer")
    allow_pre = is_prerelease(current)
    best = None
    for r in releases:
        if not isinstance(r, dict) or r.get("draft"):
            continue
        tag = str(r.get("tag_name") or "")
        key = parse_version(tag)
        if key is None:
            continue
        if (r.get("prerelease") or is_prerelease(tag)) and not allow_pre:
            continue
        if best is None or key > best[0]:
            best = (key, tag, str(r.get("html_url") or ""))
    if best is None or not is_newer(best[1], current):
        return UpdateResult(CURRENT)
    url = best[2] if _page_ok(best[2], repo) else f"https://github.com/{repo}/releases"
    return UpdateResult(NEWER, best[1].lstrip("vV"), url)


def due(last_iso: str, now: datetime.datetime | None = None) -> bool:
    """True when the last check is more than a day ago (or there was none / the stored time is unreadable)."""
    now = now or datetime.datetime.now()
    try:
        last = datetime.datetime.fromisoformat(last_iso)
    except (TypeError, ValueError):
        return True
    return (now - last).total_seconds() >= EVERY_SEC or last > now
