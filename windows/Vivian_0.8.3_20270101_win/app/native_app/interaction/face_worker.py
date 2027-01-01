"""Isolated CPU inference. The parent receives events only, never frames."""

import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).parent))
from face_signal import Tracker
from affect_model import face_expression

MODEL = Path(__file__).resolve().parents[3] / "models/face-landmarker/face_landmarker.task"
DIGEST = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"


def devices() -> list:
    from cv2_enumerate_cameras import enumerate_cameras

    return [
        dict(id=c.index, name=c.name, stamp=hashlib.sha256(str(c.path).encode()).hexdigest())
        for c in enumerate_cameras(700)
        if c.name
        and not re.search(r"infrared|红外|(?<![a-z])ir(?![a-z])|depth|windows hello", c.name, re.I)
    ]


def main() -> None:
    action = sys.argv[1]
    if action == "list":
        print(json.dumps(devices()), flush=True)
        return
    stop, calibrate = threading.Event(), threading.Event()

    def commands():
        for line in sys.stdin:
            if line.strip() == "calibrate":
                calibrate.set()
            elif line.strip() == "stop":
                stop.set()
                return
        os._exit(0)

    def stage(step: int) -> None:
        if action != "check":
            print(json.dumps(dict(stage=step)), flush=True)

    stage(2)
    import cv2
    # The vision worker has no reason to initialize PortAudio via MediaPipe.
    sys.modules["sounddevice"] = None
    stage(3)
    import mediapipe as mp
    import numpy as np

    vision = mp.tasks.vision
    stage(4)
    payload = MODEL.read_bytes()
    if hashlib.sha256(payload).hexdigest() != DIGEST:
        raise ValueError("model mismatch")
    opts = vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=payload),
        num_faces=2,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
        running_mode=vision.RunningMode.VIDEO,
        min_face_detection_confidence=0.65,
        min_face_presence_confidence=0.65,
        min_tracking_confidence=0.65,
    )
    stage(5)
    with vision.FaceLandmarker.create_from_options(opts) as detect:
        if action == "check":
            r = detect.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=np.zeros((480, 640, 3), np.uint8)), 1
            )
            print(
                json.dumps(
                    dict(version=mp.__version__, model=DIGEST, blank_faces=len(r.face_landmarks))
                )
            )
            return
        chosen = json.loads(action)
        stage(6)
        # Reject invalid indices without even invoking the system enumerator.
        if (not isinstance(chosen, dict) or type(chosen.get("id")) is not int
                or chosen["id"] < 0 or chosen not in devices()):
            print(json.dumps(dict(failure=1)), flush=True)
            return
        # Reading stdin can hold a Windows CRT lock needed by native imports.
        # Finish loading OpenCV, MediaPipe, the model and the enumerator first.
        threading.Thread(target=commands, daemon=True).start()
        if stop.is_set():
            return
        stage(7)
        stream = cv2.VideoCapture(chosen["id"], cv2.CAP_DSHOW)
        try:
            if not stream.isOpened():
                print(json.dumps(dict(failure=4)), flush=True)
                return
            for step, prop, value in (
                (8, cv2.CAP_PROP_FRAME_WIDTH, 640),
                (9, cv2.CAP_PROP_FRAME_HEIGHT, 480),
                (10, cv2.CAP_PROP_FPS, 15),
            ):
                if stop.is_set():
                    return
                stage(step)
                stream.set(prop, value)
            tracker = Tracker()
            received = False
            while not stop.is_set():
                start = time.monotonic()
                if not received:
                    stage(11)
                ok, frame = stream.read()
                captured = time.perf_counter()
                if not ok or frame is None:
                    print(json.dumps(dict(failure=7 if received else 6)), flush=True)
                    return
                if not received:
                    stage(12)
                image = mp.Image(
                    image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                )
                if not received:
                    stage(13)
                tick = time.perf_counter()
                r = detect.detect_for_video(image, int(start * 1000))
                elapsed = (time.perf_counter() - tick) * 1000
                if not received:
                    stage(14)
                    received = True
                count = len(r.face_landmarks)
                metrics = dict(ms=elapsed, hits=count)
                if count == 1 and r.face_blendshapes and r.face_blendshapes[0]:
                    scores = [float(c.score) for c in r.face_blendshapes[0]]
                    if all(math.isfinite(x) and 0 <= x <= 1 for x in scores):
                        metrics.update(dimension=len(scores),
                                       score=math.sqrt(sum(x*x for x in scores) / len(scores)))
                weights = {}
                args = dict(count=count, light=float(frame[::8, ::8].mean()), quality=0.0)
                if count == 1 and r.facial_transformation_matrixes and r.face_blendshapes:
                    m = r.facial_transformation_matrixes[0]
                    weights = {b.category_name: b.score for b in r.face_blendshapes[0]}
                    pts = r.face_landmarks[0]
                    size = abs(pts[33].x - pts[263].x)
                    quality = (
                        min(1.0, size / 0.10)
                        if all(0.01 < p.x < 0.99 and 0.01 < p.y < 0.99 for p in pts[:200])
                        else 0.35
                    )
                    args.update(
                        quality=quality,
                        yaw=math.degrees(math.atan2(m[0, 2], m[2, 2])),
                        pitch=math.degrees(math.atan2(-m[1, 2], m[2, 2])),
                        smile=(weights["mouthSmileLeft"] + weights["mouthSmileRight"]) / 2,
                        mouth=weights["jawOpen"],
                        calibrate=calibrate.is_set(),
                    )
                    calibrate.clear()
                # Python 3.12 monotonic() uses GetTickCount64 on Windows. The
                # 3.14 host uses QPC. Only perf_counter shares QPC across both.
                row = tracker.feed(**args)
                row.update(at=captured, expression=face_expression(row, weights), **metrics)
                print(json.dumps(row), flush=True)
                stop.wait(max(0, 1 / 15 - (time.monotonic() - start)))
        finally:
            stream.release()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if sys.argv[1] in ("list", "check"):
            raise
        # No paths, device names or frames cross the worker boundary on failure.
        print(json.dumps(dict(failure=3 if isinstance(exc, PermissionError) else 11)), flush=True)
