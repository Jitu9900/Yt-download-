# YT Stream Extractor API (Vercel Ready)

## Structure
- `vercel.json` — Bundles `cookies.txt` into the Python Serverless Function and routes `/api/video/download`
- `api/video/download.py` — Native Vercel Python handler using `yt-dlp` + `/tmp` writable cookies + Edge CDN (`s-maxage=600`) & warm RAM cache
- `api/index.py` — Health check endpoint (`/`)
- `cookies.txt` — Pre-loaded with your YouTube cookies
- `requirements.txt` — Minimal dependencies (`yt-dlp`) for fast Vercel cold starts

## Deploy to Vercel
1. Push this folder to a **Private** GitHub repository (keep private since `cookies.txt` is inside).
2. Import the repository in Vercel and click **Deploy** (Framework Preset: `Other`).
3. Test your live URL:
   `https://<your-project>.vercel.app/api/video/download?url=https://youtu.be/dQw4w9WgXcQ`
