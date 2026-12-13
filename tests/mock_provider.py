"""Exécuté uniquement dans la sandbox de test hors ligne, après recréation."""
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Authorization") != "Bearer sk-factice-uniquement":
            self.send_error(401)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, reason in [({"role": "assistant", "content": "AUTH_OK"}, None), ({}, "stop")]:
            event = {"id": "chatcmpl-fixture", "object": "chat.completion.chunk",
                     "created": 1700000000, "model": "fixture",
                     "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config = {"providers": {"openai": {
        "package": "@opencode/ai/providers/openai-compatible",
        "settings": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1"},
        "models": {"fixture": {"name": "Fixture"}},
    }}}
    response = subprocess.run(
        ["opencode", "run", "--standalone", "--model", "openai/fixture", "Test local"],
        env={**os.environ, "OPENCODE_CONFIG_CONTENT": json.dumps(config)},
        stdout=subprocess.PIPE, text=True, timeout=30, check=True)
    assert "AUTH_OK" in response.stdout, "Réponse authentifiée manquante"
    print("OpenCode après recréation : HTTP Bearer vérifié par le fournisseur local, AUTH_OK")
