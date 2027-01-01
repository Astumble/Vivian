"""Repeated launches must not create a competing live receiver. Private Win32 event only."""
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from uuid import uuid4


@unittest.skipUnless(os.name=="nt","Windows desktop")
class TestWindowInstance(unittest.TestCase):
    def test_repeat_launch_and_release(self):
        from desktop import MonitorInstance
        from PySide6.QtCore import QCoreApplication
        app=QCoreApplication.instance() or QCoreApplication([])
        name="Vivian-Isolated-"+uuid4().hex
        activations=[]
        with MonitorInstance(name) as first:
            self.assertTrue(first.primary)
            first.listen(lambda:activations.append("wake"))
            for n in (1,2):
                probe=subprocess.run([sys.executable,"-I","-B","-X","utf8",__file__,name],
                    cwd=Path(__file__).parent,creationflags=subprocess.CREATE_NO_WINDOW,timeout=25)
                self.assertEqual(probe.returncode,0)
                end=time.monotonic()+2
                while len(activations)<n and time.monotonic()<end:
                    app.processEvents()
                    time.sleep(.01)
                self.assertEqual(len(activations),n)
        with MonitorInstance(name) as reopened:
            self.assertTrue(reopened.primary)


if __name__=="__main__":
    if len(sys.argv)==2 and sys.argv[1].startswith("Vivian-Isolated-"):
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from desktop import MonitorInstance
        with MonitorInstance(sys.argv[1]) as other:
            raise SystemExit(2 if other.primary else 0)
    unittest.main()
