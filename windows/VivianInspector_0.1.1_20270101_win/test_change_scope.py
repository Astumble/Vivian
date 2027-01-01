"""The comparison store accepts program sources only, never saved runs."""
from contextlib import closing
import tempfile
from pathlib import Path
import unittest
from zipfile import ZipFile
import zlib
from inspector import Library
from watch import Watch

class ChangeScope(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.library = Library(self.root/'pair.sqlite', adjacent=True)

    def test_directory_and_archive_keep_identical_sources(self):
        entries = {'app/main.py', 'docs/使用说明.md', 'app/style.css', 'app/v2/flow-map.js',
                   'package.json', 'requirements/desktop.lock', 'app/contracts/schema.json',
                   'app/native_app/live2d/seed/active.json', 'models/bge-small-zh-v1.5/model.onnx'}
        refuse = {'chat_history.json', 'observed.json', 'session/chat.json', 'artifacts/turns.ndjson',
                  'cache/runtime.csv', 'screenshots/capture.png', 'data/chat.json', 'results/model.py',
                  'out-lab-demo/attention_latest.json', 'device-cache/frame.png', '.env', '.npmrc',
                  'trace/ab.c', 'app/recordings/a.js', 'app/bench/session-007.html',
                  'run-20261231/events.json', 'qa/M01/vector_lab/tmp01234567/copied.py',
                  'qa/voice/recorded.ogg', 'my-profile.md', 'app/attachment/cache.sqlite-shm',
                  'VivianLive2D/training/personal.json', 'workspace/聊天记录.md', 'desktop.log'}
        project = self.root/'code'
        archive = self.root/'code.zip'
        with ZipFile(archive, 'w') as z:
            for name in sorted(entries|refuse):
                p = project/name
                p.parent.mkdir(exist_ok=True,parents=True)
                data = b'code' if name in entries else b'not-for-snapshot'
                p.write_bytes(data)
                z.writestr("package-dir/"+name, data)
        seen = []
        a,b=[self.library.capture(src,lambda i,n,name:seen.append(name)) for src in (project,archive)]
        for key in (a,b):
            self.assertEqual(set(self.library.read(key)['files']),entries)
        self.assertFalse(set(seen)&refuse)
        self.assertFalse(set(Watch(self.library.read(a),adjacent=True).current())&refuse)
        with closing(self.library.connect()) as db:
            self.assertNotIn(b'not-for-snapshot',{zlib.decompress(row[0]) for row in db.execute('select data from texts')})
        self.assertEqual(self.library.compare(a,b)['rows'],[])

    def test_unwrapping_an_archive_cannot_turn_runtime_data_into_code(self):
        for root in ('data','SessiOn','History','cache','proof','results','.Scratch','out-lab-t1','workspace'):
            with self.subTest(root=root):
                dest=self.root/'single.zip'
                with ZipFile(dest,'w') as z:
                    z.writestr(root+'/main.py','private data')
                with self.assertRaises(ValueError):
                    self.library.capture(dest)
        self.assertEqual(self.library.history(),[])

if __name__=='__main__':
    unittest.main()
