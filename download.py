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

# Warm-instance in-memory cache (persists across warm Vercel invocations)
_CACHE = {}
CACHE_TTL = 900  # 15 minutes


def get_writable_cookies_path():
    """
    Vercel filesystem is read-only except /tmp.
    Copy bundled cookies.txt (or env YT_COOKIES) into /tmp so yt-dlp can read/update it.
    """
    tmp_cookie = Path(tempfile.gettempdir()) / "yt_vercel_cookies.txt"

    env_cookies = os.getenv("YT_COOKIES")
    if env_cookies:
        tmp_cookie.write_text(env_cookies, encoding="utf-8")
        return str(tmp_cookie)

    candidates = [
        Path.cwd() / "cookies.txt",
        Path(__file__).resolve().parent.parent.parent / "cookies.txt",
    ]
    for src in candidates:
        if src.exists():
            if not tmp_cookie.exists() or tmp_cookie.stat().st_size == 0:
                shutil.copyfile(src, tmp_cookie)
            return str(tmp_cookie)

    return None


def extract_video_id(url_or_id: str) -> str:
    pattern = r"(?:youtube\.com\/(?:[^\/]+\/.+\/|(?:v|e(?:mbed)?)\/|.*[?&]v=)|youtu\.be\/)([^\"&?\/\s]{11})"
    match = re.search(pattern, url_or_id, re.IGNORECASE)
    if match:
        return match.group(1)
    cleaned = url_or_id.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", cleaned):
        return cleaned
    return cleaned


def build_target_url(raw_url: str) -> str:
    raw_url = raw_url.strip()
    if raw_url.startswith("http://") or raw_url.startswith("https://"):
        return raw_url
    return f"https://www.youtube.com/watch?v={extract_video_id(raw_url)}"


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
        height = f.get("height") or 0
        ext = f.get("ext") or ("mp4" if has_video else "m4a")
        fps = f.get("fps") or 0
        bitrate = int((f.get("tbr") or f.get("vbr") or f.get("abr") or 0) * 1000)
        filesize = f.get("filesize") or f.get("filesize_approx") or 0

        mime_base = f"{media_type}/{ext}"
        codecs = []
        if has_video:
            codecs.append(vcodec)
        if has_audio:
            codecs.append(acodec)
        mime_type = f'{mime_base}; codecs="{", ".join(codecs)}"' if codecs else mime_base

        medias.append({
            "formatId": str(f.get("format_id", "")),
            "type": media_type,
            "quality": f.get("format_note") or (f"{height}p" if height else "audio"),
            "height": int(height) if height else 0,
            "width": int(f.get("width") or 0),
            "ext": ext,
            "fps": int(fps) if fps else 0,
            "bitrate": bitrate,
            "audioQuality": f.get("audio_ext") or (acodec if has_audio else None),
            "mimeType": mime_type,
            "contentLength": int(filesize) if filesize else 0,
            "url": stream_url,
        })

    return medias


class handler(BaseHTTPRequestHandler):
    def _send_json(self, status_code: int, payload: dict, cache_seconds: int = 0):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        if cache_seconds > 0:
            # Vercel Edge CDN cache for ultra-fast responses across all users
            self.send_header(
                "Cache-Control",
                f"public, s-maxage={cache_seconds}, stale-while-revalidate=60",
            )
        else:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def do_GET(self):
        start_time = time.perf_counter()
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        url = (params.get("url") or [""])[0].strip()
        nocache = (params.get("nocache") or ["false"])[0].lower() in ("1", "true", "yes")

        if not url:
            return self._send_json(
                400,
                {"status": "error", "message": "Missing 'url' query parameter"},
            )

        vid_id = extract_video_id(url)
        now = time.time()

        if not nocache and vid_id in _CACHE:
            exp, cached_data = _CACHE[vid_id]
            if now < exp:
                resp = dict(cached_data)
                resp["cached"] = True
                resp["response_ms"] = round((time.perf_counter() - start_time) * 1000, 2)
                return self._send_json(200, resp, cache_seconds=600)

        target_url = build_target_url(url)
        cookie_path = get_writable_cookies_path()

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "extract_flat": False,
            "geo_bypass": True,
            "socket_timeout": 12,
        }
        if cookie_path:
            ydl_opts["cookiefile"] = cookie_path

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(target_url, download=False)
        except Exception as exc:
            return self._send_json(
                502,
                {"status": "error", "message": "Extraction failed", "error": str(exc)},
            )

        medias = format_media_list(info)
        if not medias:
            return self._send_json(
                404,
                {"status": "error", "message": "No playable streams found"},
            )

        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        payload = {
            "status": "success",
            "cached": False,
            "response_ms": elapsed_ms,
            "data": {
                "id": info.get("id", vid_id),
                "title": info.get("title", ""),
                "duration": info.get("duration", 0),
                "thumbnail": info.get("thumbnail", ""),
                "author": info.get("uploader", ""),
                "medias": medias,
            },
        }

        _CACHE[vid_id] = (now + CACHE_TTL, payload)
        return self._send_json(200, payload, cache_seconds=600)
