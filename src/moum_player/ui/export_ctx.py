"""The Export panel's view of the main window (ExportContext): the library as shown, deck's playlists, the
selection, the folders, the player's own files, and the hooks (dialogs, reading deck's library again,
remembering the last choices in settings.json "export_last")."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog

from .. import paths
from .export_panel import ExportContext, eject_drive
from .i18n import tr


def build_context(win) -> ExportContext:
    s = win.settings

    def recall(key: str) -> str:
        v = (s.get("export_last") or {}).get(key, "")
        return v if isinstance(v, str) else ""

    def remember(key: str, value: str) -> None:
        d = dict(s.get("export_last") or {})
        d[key] = value
        s.set("export_last", d)
        s.save()

    def remember_run(run: dict) -> None:
        s.set("export_last_run", dict(run))
        s.save()
        win.refresh_export_again()

    def choose_dir(cur: str) -> str:
        return QFileDialog.getExistingDirectory(win, tr("Export to folder"), cur or str(Path.home()))

    def choose_file(fmt: str, cur: str) -> str:
        filt = "rekordbox XML (*.xml)" if fmt == "rekordbox" else tr("Traktor collection") + " (*.nml)"
        start = cur if Path(cur).is_absolute() else str(Path.home() / "Documents" / cur)
        path, _ = QFileDialog.getSaveFileName(win, tr("Save export as"), start, filt)
        return path

    def before_deck_write() -> None:
        w = getattr(win, "_deck_watch", None)          # the player's own read connection to deck's library
        if w is not None:
            w.close()

    def after_deck_write() -> None:
        win.load_library(force=True)

    def reveal(path: str):
        from ..platform.reveal import reveal as _reveal

        return _reveal(path)

    def moves_done(old_paths: list[str]) -> None:
        try:
            win.pdb.forget_moves(old_paths)
        except Exception:  # noqa: BLE001 - the records stay and are looked at again next time
            pass

    try:
        moves = win.pdb.pending_moves()
    except Exception:  # noqa: BLE001
        moves = []
    roots: list[str] = []
    try:
        roots = [win.import_dest(), *win.library_folders(), *(f for f, _k in win.music_folders())]
    except Exception:  # noqa: BLE001 - FOLDERS "Same as library" then falls back to the drive path
        pass
    app = paths.app_data_dir()
    player_files = [str(p) for p in (getattr(win.pdb, "path", None), paths.settings_path()) if p]
    from ..library import skip_folders

    def kept(ts):                                  # nothing from a skipped folder ("_original") leaves moum player
        return skip_folders.keep(ts, lambda t: t.path)

    return ExportContext(
        tracks=kept(win.cache.tracks), playlists=list(win.playlists()), selection=kept(win._selected_tracks()),
        deck_db=win.deck_db_path(), roots=[r for r in roots if r], player_files=player_files,
        artwork_dir=str(app / "artwork"), before_deck_write=before_deck_write, after_deck_write=after_deck_write,
        remember=remember, recall=recall, remember_run=remember_run, last_run=dict(s.get("export_last_run") or {}), choose_dir=choose_dir, choose_file=choose_file, reveal=reveal,
        eject=eject_drive, moves=moves, moves_done=moves_done, toast=lambda text: win.show_toast(text, 9000),
        defaults={"dest": s.get("export_default_dest"), "purpose": s.get("export_default_purpose"),
                  "verify": bool(s.get("export_verify")), "eject": bool(s.get("export_eject"))})
