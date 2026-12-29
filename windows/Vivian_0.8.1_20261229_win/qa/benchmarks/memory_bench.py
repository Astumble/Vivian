"""Local comparison. Uses no user data, API keys or production state."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "app/src")]
from vivian_agent.application.memory_lab import evaluate

if __name__ == "__main__":
    print(json.dumps(evaluate("quality"), ensure_ascii=False, indent=2))
