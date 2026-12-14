"""(_tools/screenshots/mock, from U0; decision D17) Render the moum player mock offline with headless Chrome and save screenshots.

No network: Google Fonts links are stripped (Inter Tight comes from the repo's bundled TTFs),
support.js (React from unpkg) is replaced by dcmini.js, and host resolution is blocked.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(tempfile.mkdtemp(prefix="mockshoot_"))  # copies of the HTML + a throw-away Chrome profile
shutil.copy(HERE / "dcmini.js", WORK / "dcmini.js")
REPO = HERE.parent.parent.parent
MOCK = REPO / "mock" / "Moum deck UI mockups" / "design_handoff_moum_player"
OUT = REPO / "docs" / "screenshots" / "mock"
FONTS = REPO / "src" / "moum_player" / "ui" / "fonts"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

FACES = "".join(
    f"@font-face{{font-family:'Inter Tight';font-weight:{w};src:url('{(FONTS / f'InterTight-{n}.ttf').as_uri()}');}}"
    for w, n in [(400, "Regular"), (500, "Medium"), (600, "SemiBold"), (700, "Bold"), (800, "ExtraBold")]
)


def prepare(name: str) -> Path:
    src = (MOCK / name).read_text(encoding="utf-8")
    src = src.replace('<script src="./support.js"></script>',
                      f'<style>{FACES}</style><script src="dcmini.js"></script>')
    lines = [ln for ln in src.splitlines() if "fonts.googleapis.com" not in ln]
    dst = WORK / ("h_" + name.replace(" ", "_"))
    dst.write_text("\n".join(lines), encoding="utf-8")
    return dst


def shoot(page: Path, out: str, cfg: dict, size=(1536, 996)):
    url = page.as_uri() + "?cfg=" + urllib.parse.quote(json.dumps(cfg))
    target = OUT / out
    cmd = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
           "--force-device-scale-factor=1", f"--user-data-dir={WORK / 'chrome_profile'}",
           "--host-resolver-rules=MAP * ~NOTFOUND", "--allow-file-access-from-files",
           f"--window-size={size[0]},{size[1]}", "--virtual-time-budget=3000",
           f"--screenshot={target}", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    ok = target.exists()
    print(("OK  " if ok else "FAIL") + " " + out + ("" if ok else " " + r.stderr[-300:]))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ui = prepare("moum player UI.dc.html")
    sp = prepare("moum player Splash.dc.html")
    only = sys.argv[1:] or None

    jobs = []
    for th in ("light", "dark"):
        for lg in ("en", "ja"):
            p = {"theme": th, "lang": lg}
            tag = f"{th}_{lg}"
            for stt in ("normal", "empty", "noDb", "locked", "unplayable"):
                jobs.append((f"ui_{tag}_state-{stt}.png", {"props": {**p, "state": stt}}))
            jobs += [
                (f"ui_{tag}_albums-grid.png", {"props": p, "state": {"view": "albums"}}),
                (f"ui_{tag}_albums-list.png", {"props": p, "state": {"view": "albums", "gridMode": "list"}}),
                (f"ui_{tag}_artists.png", {"props": p, "state": {"view": "artists"}}),
                (f"ui_{tag}_playlists.png", {"props": p, "state": {"view": "playlists"}}),
                (f"ui_{tag}_album-detail.png", {"props": p, "state": {"view": "albums", "filter": {"type": "album", "val": 0}}}),
                (f"ui_{tag}_album-detail-menu.png", {"props": p, "state": {"view": "albums", "filter": {"type": "album", "val": 0},
                                                                             "menu": {"kind": "album", "ai": 0, "x": 520, "y": 330}}}),
                (f"ui_{tag}_playlist-songs.png", {"props": p, "state": {"view": "playlists", "filter": {"type": "pl", "val": 0}}}),
                (f"ui_{tag}_source-filter.png", {"props": p, "state": {"filter": {"type": "src", "val": "Bandcamp"}}}),
                (f"ui_{tag}_artist-filter.png", {"props": p, "state": {"filter": {"type": "artist", "val": "Neon Tidal"}}}),
                (f"ui_{tag}_search-noresults.png", {"props": p, "state": {"q": "zzzz"}}),
                (f"ui_{tag}_search-hit.png", {"props": p, "state": {"q": "tram", "sFocus": True}}),
                (f"ui_{tag}_columns-popover.png", {"props": p, "state": {"colsOpen": True}}),
                (f"ui_{tag}_context-menu.png", {"props": p, "state": {"menu": {"id": 3, "x": 560, "y": 300}}}),
                (f"ui_{tag}_queue-hidden.png", {"props": p, "state": {"queueOpen": False}}),
                (f"ui_{tag}_queue-empty.png", {"props": p, "state": {"queue": []}}),
                (f"ui_{tag}_edit-track.png", {"props": p, "eval": "L.openEdit('track', 2)"}),
                (f"ui_{tag}_edit-album.png", {"props": p, "eval": "L.openEdit('album', 0)"}),
                (f"ui_{tag}_export-setup.png", {"props": p, "eval": "L.openExport()"}),
                (f"ui_{tag}_export-running.png", {"props": p, "eval": "L.openExport(); L.setExp({step:'running', prog:0.42})"}),
                (f"ui_{tag}_export-done.png", {"props": p, "eval": "L.openExport(); L.setExp({step:'done', prog:1})"}),
                (f"ui_{tag}_mini.png", {"props": p, "state": {"mini": True}}),
                (f"ui_{tag}_zoom80.png", {"props": {**p, "uiScale": 80}}),
                (f"ui_{tag}_zoom125.png", {"props": {**p, "uiScale": 125}}),
            ]
            for mn, x in (("File", 30), ("Edit", 80), ("View", 128), ("Controls", 180), ("Help", 262)):
                jobs.append((f"ui_{tag}_menubar-{mn}.png", {"props": p, "state": {"mb": {"name": mn, "x": x}}}))
            for sec in ("general", "library", "deck", "playback", "export", "keys", "about"):
                jobs.append((f"ui_{tag}_settings-{sec}.png", {"props": p, "state": {"set": {"sec": sec}, "langOv": lg}}))
        for spv in (12, 55, 100):
            jobs.append((f"splash_{th}_{spv}.png", {"props": {"theme": th}, "state": {"sp": spv}}, sp))

    for job in jobs:
        name, cfg = job[0], job[1]
        page = job[2] if len(job) > 2 else ui
        if only and not any(o in name for o in only):
            continue
        size = (820, 840) if name.startswith("splash") else (1536, 996)
        shoot(page, name, cfg, size)


if __name__ == "__main__":
    main()
