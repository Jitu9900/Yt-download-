import os
import re
import json
import time
import shutil
import tempfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import yt_dlp

_CACHE = {}
CACHE_TTL = 900


def get_writable_cookies_path():
    tmp_cookie = Path(tempfile.gettempdir()) / "yt_vercel_cookies.txt"

    env_cookies = os.getenv("YT_COOKIES")
    if env_cookies:
        tmp_cookie.write_text(env_cookies, encoding="utf-8")
        return str(tmp_cookie)

    for src in [
        Path.cwd() / "cookies.txt",
        Path(__file__).resolve().parent.parent.parent / "cookies.txt",
    ]:
        if src.exists():
            shutil.copyfile(src, tmp_cookie)
            return str(tmp_cookie)

    return None


def extract_video_id(url_or_id: str) -> str:
    m = re.search(
        r"(?:youtube\.com\/(?:[^\/]+\/.+\/|(?:v|e(?:mbed)?)\/|.*[?&]v=)|youtu\.be\/)([^\"&?\/\s]{11})",
        url_or_id,
        re.IGNORECASE,
    )
    if m:
        return m.group(1)
    cleaned = url_or_id.strip()
    return cleaned[:11] if len(cleaned) >= 11 else cleaned


def format_media_list(info: dict) -> list:
    medias = []
    for f in info.get("formats") or []:
        stream_url = f.get("url")
        if not stream_url:
            continue

        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        has_video = vcodec != "none"
        has_audio = acodec != "none"
        if not has_video and not has_audio:
            continue

        media_type = "video" if has_video else "audio"
        height = int(f.get("height") or 0)
        ext = f.get("ext") or ("mp4" if has_video else "m4a")
        fps = int(f.get("fps") or 0)
        bitrate = int((f.get("tbr") or f.get("vbr") or f.get("abr") or 0) * 1000)
        filesize = int(f.get("filesize") or f.get("filesize_approx") or 0)

        medias.append({
            "formatId": str(f.get("format_id", "")),
            "type": media_type,
            "quality": f.get("format_note") or (f"{height}p" if height else "audio"),
            "height": height,
            "width": int(f.get("width") or 0),
            "ext": ext,
            "fps": fps,
            "bitrate": bitrate,
            "audioQuality": f.get("audio_ext") or (acodec if has_audio else None),
            "mimeType": f"{media_type}/{ext}",
            "contentLength": filesize,
            "url": stream_url,
        })
    return medias


class handler(BaseHTTPRequestHandler):
    def _send_json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "public, s-maxage=600, stale-while-revalidate=60")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        t0 = time.perf_counter()
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        raw_url = (params.get("url") or [""])[0].strip()

        if not raw_url:
            return self._send_json(400, {"status": "error", "message": "Missing url parameter"})

        vid_id = extract_video_id(raw_url)
        now = time.time()

        if vid_id in _CACHE and now < _CACHE[vid_id][0]:
            out = dict(_CACHE[vid_id][1])
            out["cached"] = True
            out["response_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            return self._send_json(200, out)

        target_url = f"https://www.youtube.com/watch?v={vid_id}"
        cookie_path = get_writable_cookies_path()

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "socket_timeout": 12,
        }
        if cookie_path:
            ydl_opts["cookiefile"] = cookie_path

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(target_url, download=False)
        except Exception as e:
            return self._send_json(502, {"status": "error", "message": str(e)})

        medias = format_media_list(info)
        if not medias:
            return self._send_json(404, {"status": "error", "message": "No streams found"})

        payload = {
            "status": "success",
            "cached": False,
            "response_ms": round((time.perf_counter() - t0) * 1000, 2),
            "data": {
                "id": info.get("id", vid_id),
                "title": info.get("title", ""),
                "duration": info.get("duration", 0),
                "thumbnail": info.get("thumbnail", ""),
                "medias": medias,
            },
        }
        _CACHE[vid_id] = (now + CACHE_TTL, payload)
        return self._send_json(200, payload)
        
