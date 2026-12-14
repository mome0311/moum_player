"""packaging/windows/build_installer.py: the installer keeps the installed app's identity (the
AppId, shortcut names and taskbar ID of the v1.0.0-v1.3.0 installers), so it updates them in place."""
import importlib.util
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packaging" / "windows" / "build_installer.py"


def _load():
    spec = importlib.util.spec_from_file_location("build_installer", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bi = _load()
CFG = bi.load_config(ROOT / "packaging" / "windows" / "installer.toml")
UNPINNED = {**CFG, "python": {**CFG["python"], "md5": "", "sha256": ""}}   # a stand-in zip has neither


def _iss(tmp_path, cfg=CFG):
    return bi.render_iss(cfg, "9.8.7", tmp_path / "stage", tmp_path / "dist")


def test_the_installer_keeps_the_installed_apps_id_and_per_user_folder(tmp_path):
    iss = _iss(tmp_path)
    assert "AppId={{BAF5C376-A1F2-5EED-861E-ED0119CE0FE5}\n" in iss   # the v1.3.0 AppId: updates in place
    assert "AppName=moum_player\n" in iss
    assert "DefaultDirName={localappdata}\\Programs\\moum_player\n" in iss
    assert "PrivilegesRequired=lowest\n" in iss
    assert "OutputBaseFilename=moum_player-9.8.7-Setup\n" in iss


def test_a_silent_update_starts_the_app_again(tmp_path):
    run = _iss(tmp_path).split("[Run]\n", 1)[1].split("\n\n", 1)[0]
    assert 'Filename: "{app}\\python\\pythonw.exe"; Parameters: "-m moum_player.main"' in run
    assert "postinstall" in run and "skipifsilent" not in run


def test_shortcuts_keep_the_v130_names_and_the_apps_taskbar_id(tmp_path):
    from moum_player import APP_USER_MODEL_ID
    icons = _iss(tmp_path).split("[Icons]\n", 1)[1].split("\n\n", 1)[0]
    assert '"{autoprograms}\\moum_player"' in icons          # v1.3.0's name: replaced, not doubled
    assert '"{autodesktop}\\moum_player"' in icons and "Tasks: desktopicon" in icons
    assert f'AppUserModelID: "{APP_USER_MODEL_ID}"' in icons
    assert 'IconFilename: "{app}\\app\\moum_player\\ui\\assets\\app_icon.ico"' in icons


def test_without_a_shortcut_name_the_display_name_is_used(tmp_path):
    app = {k: v for k, v in CFG["app"].items() if k != "shortcut_name"}
    icons = _iss(tmp_path, {**CFG, "app": app}).split("[Icons]\n", 1)[1].split("\n\n", 1)[0]
    assert '"{autoprograms}\\moum player"' in icons


def test_an_update_replaces_the_python_and_app_folders(tmp_path):
    deletes = _iss(tmp_path).split("[InstallDelete]\n", 1)[1].split("\n\n", 1)[0]
    assert 'Name: "{app}\\python"' in deletes and 'Name: "{app}\\app"' in deletes   # v1.3.0's app\src goes too


def test_the_version_comes_from_the_package_and_must_match_the_tag():
    from moum_player import __version__
    assert bi.read_version(CFG) == __version__
    bi.check_tag(__version__, f"v{__version__}")
    with pytest.raises(bi.BuildError):
        bi.check_tag(__version__, "v0.0.0")


def test_test_only_packages_stay_out_of_the_installer(tmp_path):
    text = bi.filtered_requirements(CFG, tmp_path / "req.txt").read_text(encoding="utf-8")
    names = {line.split("==")[0].split(";")[0].strip().lower() for line in text.splitlines()
             if line.strip() and not line.lstrip().startswith("#")}
    assert "pytest" not in names and "pytest-qt" not in names
    assert {"pyside6_essentials", "numpy", "soundfile", "sounddevice", "mutagen", "truststore"} <= names
    assert "pyside6" not in names                # Addons (WebEngine, 3D, ...) stay out
    assert 'PySide6_Essentials==6.11.2; sys_platform != "darwin"' in text   # same version and marker


def test_staging_puts_the_app_on_the_bundled_pythons_path(tmp_path):
    zpath = tmp_path / "embed.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("python314._pth", "python314.zip\n.\n#import site\n")
        z.writestr("python314.zip", "")
        z.writestr("pythonw.exe", "")
    work = tmp_path / "work"
    assert bi.build(UNPINNED, "9.8.7", stage_only=True, skip_deps=True, python_zip=zpath,
                    work=work, out_dir=tmp_path / "dist") is None
    pth = (work / "stage" / "python" / "python314._pth").read_text(encoding="utf-8").splitlines()
    assert pth == ["python314.zip", ".", r"Lib\site-packages", r"..\app", "import site"]
    app = work / "stage" / "app" / "moum_player"
    assert (app / "main.py").exists() and (app / "ui" / "assets" / "app_icon.ico").exists()
    assert not list(app.rglob("__pycache__"))
    assert (work / "moum_player.iss").exists()


def test_the_bundled_python_is_pinned_to_python_orgs_sha256(tmp_path):
    assert CFG["python"]["version"].startswith("3.14.")              # v1.3.0 bundled 3.14 too
    # python-3.14.11-embed-amd64.zip, as python.org's release page lists it
    assert CFG["python"]["sha256"] == "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
    zpath = tmp_path / "embed.zip"
    zpath.write_bytes(b"not the real python")
    with pytest.raises(bi.BuildError, match="sha256"):
        bi.fetch_python(CFG, tmp_path / "cache", zpath)
    assert zpath.exists()                      # a file the caller gave is never deleted
    cfg = {**UNPINNED, "python": {**UNPINNED["python"], "sha256": bi.sha256_of(zpath)}}
    assert bi.fetch_python(cfg, tmp_path / "cache", zpath, require_pin=True) == zpath


def test_a_release_build_needs_the_python_sha256_pinned(tmp_path, capsys):
    zpath = tmp_path / "embed.zip"
    zpath.write_bytes(b"stand-in")
    with pytest.raises(bi.BuildError, match="release build"):
        bi.fetch_python(UNPINNED, tmp_path / "cache", zpath, require_pin=True)
    assert bi.fetch_python(UNPINNED, tmp_path / "cache", zpath) == zpath   # a test build only warns
    assert "WARNING" in capsys.readouterr().out


def test_the_tag_build_asks_for_the_pin(monkeypatch):
    seen = {}
    monkeypatch.setattr(bi, "check_build_python", lambda v: None)
    monkeypatch.setattr(bi, "build", lambda *a, **k: seen.update(k))
    version = bi.read_version(CFG)
    assert bi.main(["--tag", f"v{version}", "--stage-only"]) == 0 and seen["require_pin"] is True
    assert bi.main(["--stage-only"]) == 0 and seen["require_pin"] is False


def test_the_license_and_the_notices_go_where_the_notices_page_reads_them(tmp_path):
    """Review I1: the installer bundles Qt, numpy and Python, so LICENSE and THIRD_PARTY_NOTICE.md go into the
    install folder, which is where ui/notices_panel.py looks (three folders above its own file)."""
    zpath = tmp_path / "embed.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("python314._pth", "python314.zip\n.\n#import site\n")
    work = tmp_path / "work"
    bi.build(UNPINNED, "9.8.7", stage_only=True, skip_deps=True, python_zip=zpath, work=work,
             out_dir=tmp_path / "dist")
    stage = work / "stage"
    for name in ("LICENSE", "THIRD_PARTY_NOTICE.md"):
        assert (stage / name).read_bytes() == (ROOT / name).read_bytes()
    # the notices page, as installed: <install>\app\moum_player\ui\notices_panel.py -> parents[3] == <install>
    panel = stage / "app" / "moum_player" / "ui" / "notices_panel.py"
    assert panel.resolve().parents[3] == stage.resolve()
    text = (stage / "THIRD_PARTY_NOTICE.md").read_text(encoding="utf-8")
    assert "Windows installer (Setup.exe) bundles them" in text
    for name in ("PySide6", "numpy", "Python", "soundfile", "sounddevice", "mutagen"):
        assert name in text
    # and Inno Setup takes everything under the stage folder
    assert f'Source: "{stage}\\*"' in (work / "moum_player.iss").read_text(encoding="utf-8-sig")


def test_a_file_entry_must_stay_inside_the_install_folder(tmp_path):
    with pytest.raises(bi.BuildError):
        bi.copy_files({"files": [{"src": "LICENSE", "dest": "../LICENSE"}]}, tmp_path)
    with pytest.raises(bi.BuildError):
        bi.copy_files({"files": [{"src": "no-such-file", "dest": "x"}]}, tmp_path)


def test_the_lock_pins_every_requirement_at_its_version_with_hashes(tmp_path):
    req = bi.filtered_requirements(CFG, tmp_path / "req.txt")
    lock = bi.check_lock(CFG, req)
    assert lock is not None and lock.name == "requirements-lock.txt"
    locked = bi.lock_pins(lock)
    assert bi.windows_pins(req).items() <= locked.items()            # the same versions as requirements.txt
    assert {"cffi", "pycparser"} <= set(locked)                       # the dependencies of the dependencies too
    assert "pytest" not in locked and "pyside6" not in locked         # exclude and swap applied
    assert locked["pyside6-essentials"] == "6.11.2"                   # the Windows line, not the macOS one


def test_a_lock_that_differs_from_the_requirements_stops_the_build(tmp_path, monkeypatch):
    req = tmp_path / "req.txt"
    req.write_text('numpy==2.5.3\nPySide6_Essentials==1.0; sys_platform == "darwin"\n', encoding="utf-8")
    lock = tmp_path / "lock.txt"
    lock.write_text("numpy==2.5.2 \\\n    --hash=sha256:aa\n", encoding="utf-8")
    monkeypatch.setattr(bi, "ROOT", tmp_path)
    cfg = {**CFG, "dependencies": {**CFG["dependencies"], "lock": "lock.txt"}}
    with pytest.raises(bi.BuildError, match="out of date: numpy==2.5.3"):
        bi.check_lock(cfg, req)
    lock.write_text("numpy==2.5.3\n", encoding="utf-8")
    with pytest.raises(bi.BuildError, match="no --hash for numpy"):
        bi.check_lock(cfg, req)
    lock.write_text("numpy==2.5.3 \\\n    --hash=sha256:aa\n", encoding="utf-8")
    assert bi.check_lock(cfg, req) == lock                            # the macOS-only line is not needed
    req.write_text("numpy>=2\n", encoding="utf-8")
    with pytest.raises(bi.BuildError, match="pin every requirement"):
        bi.check_lock(cfg, req)
    req.write_text('numpy==2.5.3; python_version >= "3.11"\n', encoding="utf-8")
    with pytest.raises(bi.BuildError, match="unsupported marker"):
        bi.check_lock(cfg, req)


def test_option_lines_and_repeated_packages_stop_the_check(tmp_path, monkeypatch):
    """Review L1-L3: what the check reads is what pip installs - no -r / index option in the requirements or the
    lock, no line it does not understand, and each package once in the lock."""
    req = tmp_path / "req.txt"
    lock = tmp_path / "lock.txt"
    monkeypatch.setattr(bi, "ROOT", tmp_path)
    cfg = {**CFG, "dependencies": {**CFG["dependencies"], "lock": "lock.txt"}}
    good = "numpy==2.5.3 \\\n    --hash=sha256:aa\n"
    lock.write_text(good, encoding="utf-8")
    req.write_text("numpy==2.5.3\n-r more.txt\n", encoding="utf-8")
    with pytest.raises(bi.BuildError, match="option lines are not supported"):
        bi.check_lock(cfg, req)
    req.write_text("numpy==2.5.3   # sample buffers\n", encoding="utf-8")
    assert bi.check_lock(cfg, req) == lock
    for bad, why in (("--extra-index-url https://example.invalid/simple\n", "unexpected line"),
                     ("-r more.txt\n", "unexpected line"),
                     ("--index-url https://example.invalid/simple\n", "unexpected line"),
                     ("numpy==2.5.3 \\\n    --hash=sha256:bb\n", "numpy is listed twice"),
                     ("numpy==2.5.3 --no-binary numpy\n", "unexpected line")):
        lock.write_text(good + bad, encoding="utf-8")
        with pytest.raises(bi.BuildError, match=why):
            bi.check_lock(cfg, req)
    lock.write_text('numpy==2.5.3 ; sys_platform == "win32" \\\n    --hash=sha256:aa\nmutagen==1 --hash=sha256:cc\n',
                    encoding="utf-8")
    assert bi.lock_pins(lock) == {"numpy": "2.5.3", "mutagen": "1"}   # a marker, a hash on the same line


def test_pip_installs_only_the_hashed_lock_and_a_release_needs_it(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(bi.subprocess, "run", lambda cmd, **k: calls.append(cmd))
    bi.install_dependencies(CFG, tmp_path / "site", tmp_path, require_lock=True)
    cmd = calls[-1]
    assert "--require-hashes" in cmd and "--only-binary=:all:" in cmd
    assert "--no-deps" not in cmd            # pip resolves the deps: one missing from the lock stops the build (H1)
    assert cmd[cmd.index("-r") + 1].endswith("requirements-lock.txt")
    no_lock = {**CFG, "dependencies": {k: v for k, v in CFG["dependencies"].items() if k != "lock"}}
    with pytest.raises(bi.BuildError, match="release build"):
        bi.install_dependencies(no_lock, tmp_path / "site", tmp_path, require_lock=True)
    bi.install_dependencies(no_lock, tmp_path / "site", tmp_path)       # a test build only warns
    assert "--require-hashes" not in calls[-1]


def test_the_requirements_for_the_lock_can_be_written_on_any_os(tmp_path):
    out = tmp_path / "req.txt"
    assert bi.main(["--write-requirements", str(out)]) == 0
    assert "PySide6_Essentials==6.11.2" in out.read_text(encoding="utf-8")
