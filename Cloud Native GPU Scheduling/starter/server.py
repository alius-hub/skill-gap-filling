"""仅供本地学习的 HTTP 服务。"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from model import predict


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/health":
            self.reply(200, {"status": "ready"})
        elif url.path == "/predict":
            values = parse_qs(url.query, keep_blank_values=True).get("batch", [])
            try:
                if len(values) != 1:
                    raise ValueError
                batch = int(values[0])
                if not 1 <= batch <= 32:
                    raise ValueError
            except ValueError:
                self.reply(400, {"error": "send one integer batch from 1 to 32"})
                return
            self.reply(200, {"batch": batch, "predicted_ms": predict(batch)})
        else:
            self.reply(404, {"error": "try /health or /predict?batch=5"})


if __name__ == "__main__":
    host = os.getenv("LAB_HOST", "127.0.0.1")
    port = int(os.getenv("LAB_PORT", "18090"))
    with ThreadingHTTPServer((host, port), Handler) as server:
        print(f"Listening on {host}:{port}  (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Stopped")
