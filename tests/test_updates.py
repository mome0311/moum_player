"""Check for updates: semver, the GitHub answer (a fake Fetcher - no network), the once-a-day rule, the Settings rows."""
import datetime

import pytest

import moum_player
from moum_player import __version__
from moum_player.library import updates
from moum_player.library.online_lookup import OfflineError
from moum_player.ui import update_ui
from test_ui_u3 import build, lib  # noqa: F401


class FakeFetcher:
    def __init__(self, releases=None, error=None):
        self.releases, self.error, self.urls = releases, error, []

    def get_json(self, url, params=None):
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.releases


def rel(tag, pre=False, draft=False, url=None):
    return {"tag_name": tag, "prerelease": pre, "draft": draft,
            "html_url": url or f"https://github.com/o/r/releases/tag/{tag}"}


@pytest.fixture
def repo(monkeypatch):
    monkeypatch.setattr(moum_player, "UPDATE_REPO", "o/r")


def test_semver_compare_ignores_v_and_orders_prereleases():
    assert updates.is_newer("v1.2.0", "1.1.9") and updates.is_newer("2", "1.9.9")
    assert not updates.is_newer("1.1.0", "1.1.0") and not updates.is_newer("v1.0.9", "1.1.0")
    assert updates.is_newer("1.2.0", "1.2.0-rc.1") and not updates.is_newer("1.2.0-rc.1", "1.2.0")
    assert updates.is_newer("1.2.0-rc.2", "1.2.0-rc.1") and updates.is_newer("1.2.0-rc.10", "1.2.0-rc.9")
    assert updates.parse_version("nightly") is None and not updates.is_newer("nightly", "1.0.0")


def test_not_configured_makes_no_request():
    f = FakeFetcher([rel("v9.0.0")])
    assert moum_player.UPDATE_REPO == ""                      # the one place to set it (moum_player/__init__.py)
    r = updates.check(f)
    assert r.status == updates.FAILED and f.urls == []
    assert not updates.configured() and not updates.configured("not a repo") and updates.configured("a/b")


def test_newer_release_is_reported_with_its_page(repo):
    f = FakeFetcher([rel("v0.9.0"), rel("v99.0.0"), rel("v100.0.0-beta", pre=True), rel("v200.0.0", draft=True)])
    r = updates.check(f)
    assert (r.status, r.version) == (updates.NEWER, "99.0.0") and r.url == "https://github.com/o/r/releases/tag/v99.0.0"
    assert f.urls == ["https://api.github.com/repos/o/r/releases?per_page=20"]


def test_up_to_date_and_prereleases_skipped(repo):
    assert updates.check(FakeFetcher([rel(f"v{__version__}"), rel("v99.0.0", pre=True)])).status == updates.CURRENT
    assert updates.check(FakeFetcher([])).status == updates.CURRENT


def test_a_prerelease_build_is_offered_prereleases(repo):
    r = updates.check(FakeFetcher([rel("v1.2.0-rc.2", pre=True)]), current="1.2.0-rc.1")
    assert r.status == updates.NEWER and r.version == "1.2.0-rc.2"


def test_a_foreign_release_page_is_not_opened(repo):
    r = updates.check(FakeFetcher([rel("v99.0.0", url="https://evil.example/x")]))
    assert r.status == updates.NEWER and r.url == "https://github.com/o/r/releases"


def test_network_problems_are_failures(repo):
    for err in (OfflineError("down"), LookupError("404")):
        assert updates.check(FakeFetcher(error=err)).status == updates.FAILED
    assert updates.check(FakeFetcher({"message": "x"})).status == updates.FAILED


def test_once_a_day():
    now = datetime.datetime(2026, 11, 19, 12, 0)
    assert updates.due("", now) and updates.due("garbage", now)
    assert not updates.due("2026-11-19T01:00", now) and updates.due("2026-11-18T11:00", now)
    assert updates.due("2027-01-01T00:00", now)             # a clock set back


def _ctl(win, fetcher):
    win.updater.fetcher = fetcher
    return win.updater


def test_updates_row_only_opens_the_github_page(qtbot, lib, monkeypatch):
    """Settings › Online › Updates: one button that opens the project page; no update request is made."""
    from moum_player import PROJECT_URL

    opened = []
    monkeypatch.setattr(update_ui, "open_url", opened.append)
    win = build(qtbot)
    f = FakeFetcher([rel("v99.0.0")])
    _ctl(win, f)
    win.open_settings("online")
    p = win.settings_panel()
    assert "Check for updates" not in p.controls and "Check for updates now" not in p.controls
    b = p.controls["Open GitHub"]
    assert b.isEnabled() and b.toolTip() == PROJECT_URL == "https://github.com/mome0311/moum_player"
    b.click()
    assert opened == [PROJECT_URL] and f.urls == []
    win.close_settings_window()


def test_check_now_feedback_and_the_release_button(qtbot, lib, repo, monkeypatch):
    opened = []
    monkeypatch.setattr(update_ui, "open_url", opened.append)
    win = build(qtbot)
    up = _ctl(win, FakeFetcher([rel("v99.0.0")]))
    up.check_now()
    win.wait_jobs()
    assert "99.0.0" in win.toast_text() and [b.text() for b in win.toast.buttons]
    win.toast.buttons[0].click()
    assert opened == ["https://github.com/o/r/releases/tag/v99.0.0"]
    assert win.settings.get("last_update_check")
    up.fetcher = FakeFetcher([rel(f"v{__version__}")])
    up.check_now()
    win.wait_jobs()
    assert "up to date" in win.toast_text()
    up.fetcher = FakeFetcher(error=OfflineError("x"))
    up.check_now()
    win.wait_jobs()
    assert "Could not check" in win.toast_text()


def test_online_off_means_no_request(qtbot, lib, repo):
    win = build(qtbot)
    win.settings.set("online_lookup", False)
    f = FakeFetcher([rel("v99.0.0")])
    up = _ctl(win, f)
    assert up.check_now() is None
    win.wait_jobs()
    assert f.urls == [] and "Online access is off" in win.toast_text()


def test_never_checks_by_itself(qtbot, lib, repo):
    """The user asked for no automatic update checks: nothing is asked unless Check now is pressed."""
    win = build(qtbot)
    win.settings.set("online_lookup", True)
    f = FakeFetcher([rel("v99.0.0")])
    up = _ctl(win, f)
    assert not hasattr(up, "_timer")                            # no background schedule at all
    qtbot.wait(50)
    win.wait_jobs()
    assert f.urls == []
