from contextlib import closing
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
import wave

from field_view import Relay
from inspector import Library
from stream import sanitize


class SessionIsolation(unittest.TestCase):
    client = dict(pid=7, run="a"*12, link=10, source="live")

    def row(self, channel, phase, seq=1, **values):
        return dict(self.client, channel=channel, phase=phase, seq=seq, values=values, time=time.time())

    def test_values(self):
        self.assertEqual(sanitize(self.row("capture","failed",mode=2,reason=7,count=3,raw="no"),7)["values"],
                         dict(mode=2,reason=7,count=3))
        self.assertIsNone(sanitize(self.row("capture","running",mode=3,count=0),7))
        self.assertIsNone(sanitize(self.row("capture","failed",mode=2,reason=123),7))
        self.assertEqual(sanitize(self.row("stage","result",action=0,rendered=1),7)["values"],dict(action=0,rendered=1))
        self.assertIsNone(sanitize(self.row("stage","result",action=8,rendered=1),7))
        self.assertEqual(sanitize(self.row("predict","done",hidden=[0.5],inputs=["no"]),7)["values"],dict(hidden=[0.5]))
        self.assertEqual(sanitize(self.row("tts","pulse",opid=2,score=0.1),7)["values"]["opid"],2)

    def test_flood_and_reset(self):
        relay=Relay(None)
        messages=[]
        relay.batch.connect(lambda s:messages.append(json.loads(s)))
        def send(rows, online=True):
            relay.accept(json.dumps(dict(clients=[self.client] if online else [],rows=rows)))
        send([self.row("bge","layer")]+[self.row("vad","pulse",n) for n in range(2,900)])
        relay.subscribe()
        kinds={x["channel"] for x in messages[-1]["rows"]}
        self.assertEqual(kinds,{"vad","bge"})
        send([self.row("agent","created",900)]+[self.row(k,"pulse",901+i) for i,k in enumerate(
              ["capture","asr","whisper","cam","tts"])])
        relay.subscribe()
        self.assertEqual([r["seq"] for r in messages[-1]["rows"]],list(range(900,906)))
        send([self.row("cam","pulse",906)],False)
        relay.subscribe()
        self.assertEqual(messages[-1]["rows"],[])

    def test_version_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            root=home/"src"
            root.mkdir()
            for name in ("proof/events.json","data/chat.json","reports/run.json","test/logs/run.txt",
                         "app/.env","qa/M01/vector_lab/example.jsonl"):
                path=root/name
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_text("PRIVATE")
            book=Library(home/"pair.sqlite",adjacent=True)
            for n in range(3):
                (root/"app.py").write_text(f"n={n}")
                book.capture(root)
            self.assertEqual(len(book.history()),2)
            self.assertEqual(list(book.read(3)["files"]),["app.py"])
            self.assertIn("+n=2",book.detail(2,3,"app.py"))
            with closing(book.connect()) as db:
                self.assertEqual(db.execute("select count(*) from texts").fetchone()[0],2)

    def test_wav(self):
        from desktop import selected_audio
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"a.wav"
            path.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                selected_audio(path)
            with wave.open(str(path),"wb") as f:
                f.setparams((1,2,16000,0,"NONE",""))
                f.writeframes(bytes(16000))
            self.assertTrue(selected_audio(path))

