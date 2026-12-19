"""Do not package a user's files, even when present next to sealed binaries."""
from pathlib import Path
import runpy
import zipfile
import pytest
from scripts import portable


@pytest.fixture
def sealed(tmp_path):
    root = tmp_path / "VivianAgent-M13.23_2026-12-14"
    entries = []
    for name in sorted(portable.REQUIRED | {"Rollback/tmp.zip", "Workspace/private.md", "VivianAgent/cache.pyc"}):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test")
        entries.append(portable.digest(path) + "  " + name)
    (root / "SHA256.txt").write_text("\n".join(entries), "utf8")
    return root


def test_portable_restore(sealed, tmp_path):
    (sealed / "VivianAgent/local.txt").write_text("ignore")
    out = tmp_path / "out"
    result = portable.build(sealed, out)
    checksum = result.with_suffix(".zip.sha256").read_text().split()[0]
    assert portable.verify(result, checksum) == len(portable.REQUIRED)
    with zipfile.ZipFile(result) as z:
        assert set(z.namelist()) == {sealed.name + "/" + f for f in portable.REQUIRED | {"Workspace/", "SHA256.txt"}}
    with pytest.raises(FileExistsError):
        portable.build(sealed, out)
    with pytest.raises(ValueError, match="checksum"):
        portable.verify(result, "f" * 64)
    with zipfile.ZipFile(result, "a") as z:
        z.writestr("extra.txt", b"unexpected")
    with pytest.raises(ValueError, match="entries"):
        portable.verify(result, portable.digest(result))


@pytest.mark.parametrize("name", ["../a", "a//b", "NUL.txt", "a.", "a:b", "a\\b", "a/./b", "/root"])
def test_portable_unsafe(name):
    assert not portable.safe(name)


def test_portable_tampering(sealed, tmp_path):
    (sealed / "start-vivian-agent.cmd").write_bytes(b"altered")
    with pytest.raises(ValueError, match="sealed"):
        portable.build(sealed, tmp_path / "output")
    lines = (sealed / "SHA256.txt").read_text("utf8").splitlines()
    for name in ("VivianAgent/credentials.json", "VivianAgent/a.zip", "README.MD", "VivianAgent/.env"):
        with pytest.raises(ValueError):
            portable.selected([*lines, "0" * 64 + "  " + name])


def test_portable_rollback_guard(tmp_path):
    verify = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/verify-snapshot.py"))
    bundle = tmp_path / "fixture.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("one.py", b"ok")
    import hashlib
    check = verify["check"]
    check.__globals__["resolve_snapshot"] = lambda folder: (bundle, {"one.py": hashlib.sha256(b"ok").hexdigest()})
    for part in ("UserData", "VivianAgent-M13.23_2026-12-14", "Workspace", "raven"):
        parent = tmp_path / part
        parent.mkdir()
        with pytest.raises(ValueError, match="independent"):
            check(tmp_path, parent / "restore")
        assert not (parent / "restore").exists()
