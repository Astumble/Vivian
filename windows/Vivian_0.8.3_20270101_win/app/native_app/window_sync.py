"""Read persisted note metadata without pausing the native event loop."""
import logging
from urllib.parse import urlencode

from native_app.service import fetch_json
from native_app.ui_tasks import UiTasks


def sync_notes(controller):
    if not controller.service_ready or not controller.note_windows or getattr(controller, "_syncing_notes", False):
        return
    if not hasattr(controller, "_note_tasks"):
        controller._note_tasks = UiTasks(controller, "note-metadata")
    controller._syncing_notes = True
    windows = controller.note_windows.copy()
    query = urlencode({"windows": ",".join(windows)})

    def apply(data):
        controller._syncing_notes = False
        if not data or not data.get("ok") or controller._closing_main:
            return
        notes = {str(note["id"]): note for note in data["notes"]}
        missing = set(data.get("missing", ()))
        for note_id, window in windows.items():
            if controller.note_windows.get(note_id) is not window:
                continue
            try:
                if note_id in missing or notes.get(note_id, {}).get("hidden"):
                    window.close()
                elif note_id in notes:
                    window.apply_meta(notes[note_id])
            except RuntimeError as error:
                logging.getLogger("pyside").debug("Note window update skipped: %s", error)

    controller._note_tasks.submit(lambda: fetch_json("/api/notes?" + query), apply)
