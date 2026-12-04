import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path


def find_cookies():
    candidates = [
        Path.cwd() / "cookies.txt",
        Path(__file__).resolve().parent.parent / "cookies.txt",
    ]
    for p in candidates:
        if p.exists():
            return True
    return False


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({
            "status": "ok",
            "runtime": "vercel-python",
            "cookies_loaded": find_cookies(),
            "endpoint": "/api/video/download?url=<YOUTUBE_URL>"
        }).encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)
