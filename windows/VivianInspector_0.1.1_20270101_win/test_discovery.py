"""Exercise the public Windows probe, negotiation and heartbeat without a running Agent."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from uuid import uuid4


@unittest.skipUnless(os.name == 'nt', 'Windows local IPC')
class DiscoveryTests(unittest.TestCase):
    def test_probe_before_subscribe_and_reject_unknown_protocol(self) -> None:
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()), '--fixture'],
                       env=dict(os.environ, VIVIAN_INSPECTOR_TEST=uuid4().hex), timeout=20, check=True)


def verify() -> None:
    import _winapi as win
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtNetwork import QLocalSocket
    from stream import Receiver
    app = QCoreApplication([])
    name = 'VivianAgent-Observations-test-' + os.environ['VIVIAN_INSPECTOR_TEST']
    slot = win.CreateEventW(0, False, False, 'Local\\' + name + '-probe-19')
    receiver = Receiver()
    batches = []
    receiver.batch.connect(lambda raw:batches.append(json.loads(raw)))

    def wait(condition):
        limit = time.monotonic()+4
        while not condition():
            assert time.monotonic()<limit
            app.processEvents()
            time.sleep(.005)

    def send(seq, channel, phase, **values):
        data = dict(channel=channel, phase=phase, values=values, seq=seq, run='0123456789ab',
                    pid=os.getpid(), time=time.time())
        assert client.write(json.dumps(data).encode()+b'\n') > 0

    try:
        receiver.start()
        for protocol in (8, 1):
            wait(lambda:win.WaitForSingleObject(slot,0)==0)
            client = QLocalSocket()
            client.connectToServer(name)
            wait(lambda:client.state()==QLocalSocket.ConnectedState)
            send(1,'system','start',protocol=protocol,slot=19,capabilities=['metrics','unknown'],
                 version='DO-NOT-FORWARD',edition='other')
            if protocol==8:
                wait(lambda:any('不兼容' in b['error'] for b in batches))
                assert all(not b['clients'] and not b['rows'] for b in batches)
                client.abort()
                continue
            wait(client.canReadLine)
            assert bytes(client.readLine())==b'Vivian/1\n'
            assert not batches[-1]['clients']
            send(2,'system','pulse')
            wait(lambda:bool(batches[-1]['clients']))
            source, = batches[-1]['clients']
            assert source['protocol']==1 and source['capabilities']==['metrics'] and not source['version']
            send(3,'agent','start',input=4,record='DO-NOT-FORWARD')
            wait(lambda:bool(batches[-1]['rows']))
            assert batches[-1]['rows'][0]['values']=={'input':4}
            assert 'DO-NOT-FORWARD' not in str(batches)
            client.abort()
            wait(lambda:not batches[-1]['clients'])
    finally:
        receiver.close()
        win.CloseHandle(slot)


if __name__=='__main__':
    if sys.argv[1:]==['--fixture']:
        verify()
    else:
        unittest.main()
