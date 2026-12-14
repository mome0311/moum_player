""".github/scripts/attach-to-draft-release.sh with stand-ins for gh and curl: it attaches to the
tag's draft (or a new draft), never touches a published release, and passes the tag and file
names to jq as data. Needs bash and jq (the release job's Ubuntu runner has both)."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "attach-to-draft-release.sh"

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash") or not shutil.which("jq"),
                                reason="needs bash and jq")

FAKE_GH = r'''#!/usr/bin/env bash
echo "gh $*" >> "$FAKE_LOG"
case "$*" in
  *"--jq .draft"*) echo "${FAKE_DRAFT:-true}" ;;
  *"-X POST"*) echo 99 ;;
  *"-X DELETE"*) ;;
  *"/assets?per_page"*) cat "$FAKE_ASSETS" ;;
  *"releases?per_page"*) cat "$FAKE_RELEASES" ;;
esac
'''
FAKE_CURL = '#!/usr/bin/env bash\necho "curl $*" >> "$FAKE_LOG"\n'


def run(tmp_path, tag, releases, assets=(), draft_now="true"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("gh", FAKE_GH), ("curl", FAKE_CURL)):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    (tmp_path / "releases.json").write_text(json.dumps(releases))
    (tmp_path / "assets.json").write_text(json.dumps(list(assets)))
    exe = tmp_path / "moum_player-9.9.9-Setup.exe"
    exe.write_bytes(b"setup")
    log = tmp_path / "log.txt"
    log.write_text("")
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GH_TOKEN": "t", "GH_REPO": "o/r",
           "FAKE_LOG": str(log), "FAKE_RELEASES": str(tmp_path / "releases.json"),
           "FAKE_ASSETS": str(tmp_path / "assets.json"), "FAKE_DRAFT": draft_now}
    res = subprocess.run(["bash", str(SCRIPT), tag, str(exe)], env=env, capture_output=True, text=True)
    return res, log.read_text().splitlines()


def test_a_published_release_is_left_alone(tmp_path):
    res, log = run(tmp_path, "v9.9.9", [{"id": 5, "tag_name": "v9.9.9", "draft": False}],
                   [{"id": 7, "name": "moum_player-9.9.9-Setup.exe"}])
    assert res.returncode != 0 and "already published" in res.stderr
    assert not [x for x in log if "DELETE" in x or "POST" in x or x.startswith("curl")]


def test_the_draft_of_the_tag_gets_the_file_in_place_of_the_old_one(tmp_path):
    res, log = run(tmp_path, "v9.9.9", [{"id": 4, "tag_name": "v9.9.8", "draft": False},
                                        {"id": 5, "tag_name": "v9.9.9", "draft": True}],
                   [{"id": 7, "name": "moum_player-9.9.9-Setup.exe"}, {"id": 8, "name": "other.zip"}])
    assert res.returncode == 0, res.stderr
    assert "release id: 5" in res.stdout
    assert any("-X DELETE repos/o/r/releases/assets/7" in x for x in log)
    assert not any("assets/8" in x for x in log)
    assert any(x.startswith("curl") and "releases/5/assets?name=moum_player-9.9.9-Setup.exe" in x for x in log)


def test_without_a_release_a_draft_is_created(tmp_path):
    res, log = run(tmp_path, "v9.9.9", [{"id": 4, "tag_name": "v9.9.8", "draft": True}])
    assert res.returncode == 0, res.stderr
    assert any("-X POST repos/o/r/releases" in x and "draft=true" in x for x in log)
    assert "release id: 99" in res.stdout and any("releases/99/assets" in x for x in log)


def test_the_tag_is_data_to_jq_not_part_of_the_filter(tmp_path):
    tag = 'v1" or true or "'                    # would match every release if pasted into the filter
    res, log = run(tmp_path, tag, [{"id": 5, "tag_name": "v9.9.9", "draft": False}])
    assert res.returncode == 0, res.stderr       # no match: a new draft, the published release untouched
    assert "release id: 99" in res.stdout and not any("releases/5/" in x for x in log)


def test_a_draft_published_by_hand_meanwhile_keeps_its_files(tmp_path):
    """Review R1: the draft flag is read again just before a file is replaced or added."""
    res, log = run(tmp_path, "v9.9.9", [{"id": 5, "tag_name": "v9.9.9", "draft": True}],
                   [{"id": 7, "name": "moum_player-9.9.9-Setup.exe"}], draft_now="false")
    assert res.returncode != 0 and "published meanwhile" in res.stderr
    assert any("releases/5 --jq .draft" in x for x in log)
    assert not [x for x in log if "DELETE" in x or x.startswith("curl")]
