"""Read only the metadata needed to synchronize already-open desktop notes."""
from vivian_agent.shared.errors import NoteNotFound
from vivian_agent.workbench.contract import valid_note_id


def window_metadata(store, note_ids):
    notes, missing = [], []
    for note_id in dict.fromkeys(note_ids):
        if not valid_note_id(note_id):
            continue
        try:
            meta = store.read_meta(note_id)
        except NoteNotFound:
            # An existing directory can temporarily lack a readable meta.json.
            try:
                (store.notes_dir / note_id).stat()
            except FileNotFoundError:
                missing.append(note_id)
            except OSError:
                pass
        except (OSError, ValueError):
            continue
        else:
            notes.append({key: meta[key] for key in ("id", "title", "hidden", "pinned")})
    return {"ok": True, "notes": notes, "missing": missing}
