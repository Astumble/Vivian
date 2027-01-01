"""Synthetic IPC acceptance tests for current-state visualizations. No hardware."""
import time
import unittest

from stream import sanitize


def packet(channel, phase, **values):
    return dict(pid=271, run="aa02ee74dd11", time=time.time(), seq=12,
                channel=channel, phase=phase, values=values)


class CurrentState(unittest.TestCase):
    def test_audio_accepts_only_ordered_aggregate_quantiles_for_the_pulse(self):
        q = [0., .02, .05, .09, .17, .26, .39, .64]
        def read(channel, dist, phase="pulse"):
            raw = packet(channel, phase, steps=2, scores=[.1,.64], score=.21, dist=dist)
            return sanitize(raw,271)["values"]
        for channel in ("asr","vad","tts","cam"):
            self.assertEqual(read(channel,q).get("dist"),q)
            for invalid in ([],q[:-1],q+[1.],q[::-1],[-1]+q[1:],q[:-1]+[float("nan")],q[:-1]+[True]):
                self.assertNotIn("dist",read(channel,invalid))
            self.assertNotIn("dist",read(channel,q,"done"))
        self.assertNotIn("dist",read("whisper",q))
        self.assertNotIn("dist",read("agent",q))

    def test_expression_validity_is_modality_specific(self):
        raw = dict(opid=10, mask=5, arousal=.3, valence=-.2, confidence=.9,
                   text_val=.1, face_val=-.36, inputs=[.1,.2,.7,-.36,.3,.8],
                   hidden=[-.5,.5], probabilities=[.3,.7])
        def check(**replace):
            return sanitize(packet("affect", "update", **{**raw, **replace}), 271)
        self.assertEqual(check()["values"], raw)
        for change in [dict(opid=True), dict(mask=0),dict(mask=8),dict(mask=1),
                       dict(confidence=1.1), dict(arousal=float("inf")),dict(valence=-2),
                       dict(hidden=[0.]*65),dict(hidden=["raw"]),
                       dict(probabilities=[.1,.8]),dict(transcript="not allowed")]:
            with self.subTest(change=change):
                self.assertIsNone(check(**change))
        voice=packet("affect","update",opid=2,mask=2,arousal=.35,valence=0,confidence=.7)
        self.assertIsNotNone(sanitize(voice,271))
        self.assertEqual(sanitize(packet("affect","stopped"),271)["values"],{})
        self.assertIsNone(sanitize(packet("affect","stopped",message="no"),271))

    def test_generation_training_and_display_are_distinct(self):
        raw = dict(opid=2, parent=7, ms=2.0, progress=.4, inputs=[.1]*12, hidden=[.33]*32,
                   controls=[-.5,.2]+[.1]*8)
        self.assertEqual(sanitize(packet("motion","step",**raw),271)["values"],raw)
        self.assertIsNone(sanitize(packet("motion","step",**raw,rendered=1),271))
        self.assertIsNone(sanitize(packet("motion","step",opid=2,progress=1,controls=[]),271))
        for rendered in (0,1):
            saved=sanitize(packet("motion","result",opid=2,rendered=rendered),271)
            self.assertEqual(saved["values"],dict(opid=2,rendered=rendered))
        for invalid in (True, -1, 3, "yes", 1.0):
            self.assertIsNone(sanitize(packet("motion","result",opid=2,rendered=invalid),271))
        train=dict(opid=4,steps=11,grad=.003,loss=.15,progress=.55)
        self.assertEqual(sanitize(packet("motion","train",**train),271)["values"],train)
        train["grad"]=-.003
        self.assertIsNone(sanitize(packet("motion","train",**train),271))

    def test_regression_update_carries_loss_layer_grads_and_step_norm(self):
        base = dict(opid=7,steps=1,loss=.215,grad=.5,progress=1/600)
        stats = dict(val=.175,delta=.13,layers=[.3,.4])
        def parsed(**overrides):
            return sanitize(packet("motion","train",**{**base,**overrides}),271)
        self.assertIsNotNone(parsed())
        self.assertEqual(parsed(**stats)["values"],{**base,**stats})
        for invalid in (dict(val=-1), dict(delta=True), dict(delta=-.1), dict(layers=[]),
                        dict(layers=[.5]),dict(layers=[.3,.4,0]),dict(layers=[-.3,.4]),
                        dict(layers=[.4,float("inf")]),dict(layers=[.4,.25])):
            self.assertIsNone(parsed(**invalid))

    def test_actual_angle_measurements_require_a_coherent_rendered_sample(self):
        def accept(**override):
            args = dict(opid=15, rendered=1, frames=6, xmin=-2.9, xmax=16.03)
            args.update(override)
            return sanitize(packet("motion","result",**args),271)
        self.assertIsNotNone(accept())
        for change in [dict(rendered=0), dict(frames=False), dict(frames=0), dict(frames=9),
                       dict(xmin=17), dict(xmin=-900), dict(xmax=190), dict(xmax=float('nan')),
                       dict(title="excluded")]:
            self.assertIsNone(accept(**change))
        self.assertIsNone(sanitize(packet("motion","result",opid=15,rendered=1,frames=3),271))

    def test_motion_curve_is_the_complete_enveloped_path(self):
        base = dict(opid=11, progress=.75, controls=[.6] * 10)
        def send(values):
            return sanitize(packet("motion","step",trace=values,**base),271)
        trace = [0]+[-.27]*15+[0]
        self.assertEqual(send(trace)["values"]["trace"],trace)
        for invalid in (trace[:-1], trace+[0], [1]*17, [0]*16+[True],
                        [0,1.1]+[0]*15,[0,"raw"]+[0]*15):
            self.assertIsNone(send(invalid))

    def test_space_allows_unencoded_chat_without_fabricating_a_vector(self):
        event = packet("vector", "snapshot", chats=[[1, 0]], nodes=[], active=1, epoch=1,
                       state=0, opid=0, point=[])
        normalized = sanitize(event, 271)
        self.assertIsNotNone(normalized, "new chat never reaches the running inspector")
        self.assertEqual(normalized["source"], "live")
        self.assertEqual(normalized["values"]["chats"], [[1, 0]])
        self.assertEqual(normalized["values"]["nodes"], [])
        self.assertIsNone(sanitize(event, 270))
        self.assertIsNone(sanitize(dict(event, preview=True), 271))
        event["values"]["message"] = "excluded"
        self.assertIsNone(sanitize(event, 271))


if __name__ == "__main__":
    unittest.main()
