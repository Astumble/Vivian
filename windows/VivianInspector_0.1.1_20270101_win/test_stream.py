"""实时数据契约测试，全部使用合成数据和独立命名管道。"""
import json
from pathlib import Path
import sys
import time
import unittest
from uuid import uuid4

from PySide6.QtCore import QCoreApplication
from stream import Receiver, sanitize
from runtime import ROOT

sys.path.extend(str(ROOT / folder) for folder in ('.','app','app/src','harness/python/sdk/src'))
from native_app.inspector_feed import Feed, project_candidates


class StreamTests(unittest.TestCase):
    def test_voice_metrics_are_stage_specific_and_only_accepted_on_an_optimizer_step(self):
        def live(part, d=4., a=.8, key="voicefit", tick=4):
            packet = dict(channel=key, phase="update", seq=1, run="a"*12, pid=2, time=time.time(),
                          values=dict(opid=1, worker=3, steps=tick, chunk=part, disc_loss=d, top3=a))
            values = sanitize(packet, 2)["values"]
            return {k: values[k] for k in ("disc_loss", "top3") if k in values}

        self.assertEqual(live(1), {"disc_loss": 4.})
        self.assertEqual(live(2), {"top3": .8})
        self.assertEqual(live(2, a=0.), {"top3": 0.})
        for value in [live(1, d=-1), live(1, d=float("nan")), live(2, a=True), live(2, a=1.5),
                      live(0), live(2, tick=0), live(1, key="predict")]:
            self.assertEqual(value, {})

    def test_projection_is_query_relative_and_never_sends_nodes_or_vectors(self) -> None:
        import numpy as np
        q,a,b=np.eye(128)[:3]
        before={"hidden-a":a, "hidden-b":b}
        after={"hidden-a":q, "hidden-b":b}
        fields=project_candidates(q,before,after,["hidden-a","hidden-b"])
        packet=dict(channel="memory",phase="done",seq=1,run="a"*12,pid=1,time=time.time(),
                    values=dict(scores=[1.,0.],**fields))
        clean=sanitize(packet,1)["values"]
        self.assertEqual(set(clean),{"scores","x0","y0","z0","x1","y1","z1"})
        self.assertNotIn("hidden",json.dumps(clean))
        for c in "xyz":
            self.assertEqual(clean[c+"1"][0],0)
            self.assertEqual(clean[c+"0"][1],clean[c+"1"][1])
        self.assertNotEqual(clean["x0"][0],0)
        packet["values"]["x1"]=[1.]
        self.assertEqual(sanitize(packet,1)["values"],{"scores":[1.,0.]})

    def test_private_fields_and_invalid_measurements_are_never_forwarded(self) -> None:
        packet = dict(channel="agent", phase="start", seq=1, run="a"*12,
                      pid=31, time=time.time(), text="不可出现的原文",
                      values={"input":3, "prompt":"私密", "secret":23, "score":float("nan")})
        clean = sanitize(packet, 31)
        self.assertEqual(clean["values"],{"input":3})
        self.assertNotIn("原文",json.dumps(clean, ensure_ascii=False))
        self.assertEqual(clean["source"],"live")
        self.assertEqual(sanitize(dict(packet,preview=True),31)["source"],"preview")
        self.assertEqual(sanitize(dict(packet,source="lab"),31)["source"],"live")
        self.assertIsNone(sanitize(dict(packet,pid=30),31))
        self.assertIsNone(sanitize(dict(packet,channel="untrusted"),31))

    def test_model_packets_only_expose_values_for_that_stage(self) -> None:
        packet = dict(channel="llm", phase="reply", seq=9, run="b"*12, pid=99, time=time.time(),
                      values=dict(inTokens=20, outTokens=10, output=5, cached=-1, ms=1.5,
                                  prompt="fixture", input=14, controls=[1], score=3))
        self.assertEqual(sanitize(packet,99)["values"], dict(inTokens=20,outTokens=10,output=5,ms=1.5))
        self.assertEqual(sanitize(dict(packet,phase="boot"),99)["values"], {})
        self.assertIsNone(sanitize(dict(packet,phase="layer"),99))

    def test_real_pipe_reconnects_and_discards_offline_events(self) -> None:
        app = QCoreApplication.instance() or QCoreApplication([])
        name = "VivianTest-"+uuid4().hex
        feed = Feed(name)
        receiver = Receiver(name)
        captured = []
        receiver.batch.connect(lambda s:captured.extend(json.loads(s)["rows"]))
        def until(ok):
            deadline=time.monotonic()+5
            while not ok() and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(.01)
            self.assertTrue(ok())
        try:
            feed.start()
            feed.send("agent","start",input=99)
            receiver.start()
            until(lambda: bool(receiver.clients) and feed.online)
            feed.send("agent","start",input=8)
            until(lambda:len(captured)>0)
            self.assertEqual([r["values"]["input"] for r in captured],[8])
            receiver.close()
            until(lambda:not feed.online)
            receiver.start()
            until(lambda: bool(receiver.clients) and feed.online)
            feed.send("bge","done",ms=12.5)
            until(lambda: len(captured)==2)
            self.assertEqual(captured[-1]["channel"],"bge")
        finally:
            feed.close()
            receiver.close()
