"""用独立的一层三头 PyTorch 模块复验采集器。只写本目录内的临时记录。"""
import os
from pathlib import Path
import sys
import tempfile


def check():
    base = Path(__file__).resolve().parent
    sys.path.insert(0, str(base))
    with tempfile.TemporaryDirectory(dir=base) as folder:
        for key in ("TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME"):
            os.environ[key] = folder
        tempfile.tempdir = folder
        import torch
        from trace_hook import TrainingTrace
        from telemetry import TraceReader

        path = Path(folder) / "probe.jsonl"
        trace = TrainingTrace(path, "External MHA")
        module = torch.nn.MultiheadAttention(12, 3, batch_first=True).eval()
        torch.manual_seed(81)
        with torch.no_grad():
            for n in (1, 5):
                x = torch.randn(1, n, 12)
                z, weights = module(x, x, x, average_attn_weights=False)
                trace.capture(n, list("小船去北方"[:n]), [weights], hidden_states=[z])

        rows = TraceReader(path).read()
        assert [row["step"] for row in rows] == [1, 5]
        for row in rows:
            assert len(row["attention"][0]) == 3
            assert all(len(point) == 2 for point in row["hidden"][0])
            assert not row["lens"] and not row["next_token_topk"]
        print("external single-layer MHA PASS")


if __name__ == "__main__":
    check()
