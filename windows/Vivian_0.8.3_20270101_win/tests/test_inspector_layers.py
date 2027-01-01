"""同一 BGE 检查点。首段观测不重复执行原会话，不回传词元、原文或隐藏向量。"""
from pathlib import Path
import numpy as np
import pytest


def test_observer_inference_matches_normal_embedding() -> None:
    from vivian_agent.application.memory_v7.semantic import LocalBGE
    from native_app import inspector_layers as layers
    folder = Path(__file__).resolve().parents[1] / "models/bge-small-zh-v1.5"
    if not (folder / "model.onnx").is_file():
        pytest.skip("本机未安装 BGE")
    model = LocalBGE(folder)
    first = "手工记录的纸盒是什么颜色？"
    texts = [first, "星砂", "路径对照。" * 120]
    before = [model.encode([s],query=True)[0] for s in texts]
    rows = []
    model._on_layers = lambda model, feed, _: layers.observe(model.folder,feed,rows.append)
    regular = model.model

    class UnexpectedFallback:
        def run(self, *_):
            raise AssertionError("不应执行第二次前向计算")

    model.model = UnexpectedFallback()
    for text, original in zip(texts,before,strict=True):
        rows.clear()
        observed = model.encode([text],query=True)[0]
        assert float(original @ observed) > .999999
        assert float(np.max(np.abs(original-observed)))<1e-5
        assert len(rows)==4 and all(set(r)=={"layer","tokens","attn","hx","hy","cos"} for r in rows)
        assert all(len(r["hx"])<=16 and len(r["attn"])<=2048 for r in rows)
        print("token_count",rows[0]["tokens"],"max_abs_diff",float(np.max(np.abs(original-observed))))
    assert rows[-1]["tokens"]==512
    model._on_layers=lambda model,feed,_: layers.observe(model.folder,feed,lambda row:1/0)
    assert np.allclose(before[0],model.encode([first],query=True)[0],atol=1e-5)
    model.model=regular
    model._on_layers=lambda *args: None
    assert np.array_equal(before[0],model.encode([first],query=True)[0])
