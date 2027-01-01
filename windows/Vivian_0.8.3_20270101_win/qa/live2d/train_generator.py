"""Rebuild the synthetic motion generator in memory and verify its gradients and shipped output."""
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path.cwd().resolve()
if ROOT.parent.name != "current_test_version" or ROOT.name != "Vivian_0.8.1_20261229_win":
    raise SystemExit("Use the isolated test copy")
work = ROOT / ".scratch/0111-03"
work.mkdir(parents=True, exist_ok=True)
temporary = Path(tempfile.mkdtemp(dir=work))
os.environ.update(VIVIAN_HOME=str(temporary / "data"), FUSION_WORKSPACE=str(temporary),
                  OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
sys.path[:0] = [str(ROOT / p) for p in (".", "app/src", "app", "harness/python/sdk/src")]

import numpy as np
from native_app.live2d import generator as g


def main() -> None:
    trained = g.fit(seed=311)
    model = g.load_weights(Path(g.__file__).parent / "seed/continuous-v1.json")
    print("synthetic", trained["info"])
    info = trained["info"]
    assert info["validation"] < .1 * info["initial_validation"]
    weights = [np.asarray(w).copy() for w in trained["weights"]]
    x, y = g._design(np.random.default_rng([9393, 11]), 128)
    analytic = g._loss_grad(weights, x, y)[1]
    eps, errors = 1e-5, []
    for j, grad in enumerate(analytic):
        pos = np.unravel_index(np.argmax(np.abs(grad)), grad.shape)
        old = weights[j][pos]
        losses = []
        for step in (eps, -eps):
            weights[j][pos] = old + step
            out = g._forward(weights, x)[2]
            losses.append(np.mean((out-y)**2))
        weights[j][pos] = old
        numerical = (losses[0]-losses[1]) / (2*eps)
        errors.append(abs(numerical-grad[pos]))
        print("gradient", j, tuple(map(int,pos)), round(float(grad[pos]), 10), round(float(numerical), 10))
    print("max_gradient_error", float(max(errors)))
    assert max(errors) < 1e-7
    gap = float(np.max(np.abs(g._forward(weights, x)[2] - g._forward(model["weights"], x)[2])))
    print("shipped_max_abs_difference", gap)
    assert gap < 1e-5
    signal = [.25, .6, .85, .2, .05, .1, .6, 0.]
    features = g._features(np.tile(signal, (17, 1)), g.PHASE)
    hidden, raw, _ = g._forward(model["weights"], features)
    frames = g.as_frames(g.predict(model, signal), 2.4, 1.)
    for i in (4, 8, 12):
        row = frames[i]["values"]
        print("phase,h0,h7,rawX,X,Y,eyeX", *(round(float(v), 7) for v in
              (g.PHASE[i], hidden[i, 0], hidden[i, 7], raw[i, 0], row["AngleX"], row["AngleY"], row["ParamEyeBallX"])))
    print("PASS")


if __name__ == "__main__":
    main()
