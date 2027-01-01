"""Desktop entry for Vivian 0.8.3. Reuses the project SDK and packaged Node runtime."""
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / path) for path in (".", "app/src", "app", "harness/python/sdk/src")]


def registry(*, offline_test=False):
    from vivian_agent.application.memory_v7.semantic import LocalBGE, semantic_registry
    from vivian_agent.extensions.agents.review import endpoint, use_deepseek
    from vivian_settings import FILE

    if offline_test:
        if urlsplit(endpoint()).hostname not in {"127.0.0.1", "::1"} or not os.getenv("VIVIAN_HOME"):
            raise ValueError("LOOPBACK_TEST_ONLY")
    else:
        use_deepseek(FILE)
    return semantic_registry(LocalBGE(ROOT / "models/bge-small-zh-v1.5"))


def main():
    test = "--offline-test" in sys.argv
    if test:
        sys.argv.remove("--offline-test")
    area = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "VivianAgent" / "0.8"
    os.environ.setdefault("VIVIAN_HOME", str(area / "data"))
    os.environ.setdefault("FUSION_WORKSPACE", str(area / "workspace"))
    from native_app.commercial import run
    from native_app.inspector_feed import PIPE, install
    check_id = os.getenv("INSPECTOR_CHECK_ID", "")
    if not test:
        install()
    elif check_id.isdecimal() and len(check_id)<=12:
        install(f"{PIPE}-check-{check_id}")
    elif os.getenv("VIVIAN_LIVE2D_PREVIEW") == "1":
        install(preview=True)
    return run(memory_registry=registry(offline_test=test))


if __name__ == "__main__":
    raise SystemExit(main())
