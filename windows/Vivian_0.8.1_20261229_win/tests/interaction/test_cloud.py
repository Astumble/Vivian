import json
import threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest

from native_app.interaction.library import Cloud
from native_app.interaction.audio import read_wav


def test_text_only_same_voice_and_single_consent(tmp_path):
    captured = []
    fixture = Path("reports/gsv_training/samples/fixture-01.wav").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            captured.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(fixture)))
            self.end_headers()
            self.wfile.write(fixture)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            destination = tmp_path / "out.wav"
            url = f"http://127.0.0.1:{server.server_port}/tts"
            with pytest.raises(ValueError):
                Cloud(url, "fixture", "actor")
            backend = Cloud(url, "fixture", "actor", test=True)
            for role, text, consent in [
                ("actor", "好", False),
                ("wrong", "好", True),
                ("actor", "仅限本地", True),
            ]:
                with pytest.raises(PermissionError):
                    backend.synthesize(role, text, destination, consent)
            assert not captured
            backend.synthesize("actor", "测试", destination, True)
            assert captured == [{"text": "测试", "voice": "fixture", "format": "wav"}]
            assert read_wav(destination)[0] == 22050
        finally:
            server.shutdown()
            thread.join(2)
