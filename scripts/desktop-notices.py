"""Collect notices from exactly the local distributions used for this build."""
import importlib.metadata as metadata
import json
from pathlib import Path
import platform
import shutil
import sys


def collect(destination):
    destination.mkdir(parents=True, exist_ok=True)
    inventory = []
    for name in ("PySide6", "PySide6-Essentials", "PySide6-Addons", "PySide6-WebEngine",
                 "jsonschema", "jsonschema-specifications", "rpds-py", "referencing", "attrs",
                 "PySide6-PDF", "shiboken6", "PyInstaller", "pyinstaller-hooks-contrib"):
        dist = metadata.distribution(name)
        notices = []
        for item in dist.files or ():
            if ".dist-info/licenses/" in item.as_posix():
                relative = Path(name) / item.as_posix().split("/licenses/", 1)[1]
                path = destination / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(item), path)
                notices.append(relative.as_posix())
        inventory.append(dict(name=name, version=dist.version, notices=notices))
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    shutil.copyfile(python_license, destination / "CPython-LICENSE.txt")
    inventory.append(dict(name="CPython", version=platform.python_version(), notices=["CPython-LICENSE.txt"]))
    (destination / "inventory.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
