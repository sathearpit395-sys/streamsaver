import os
import re
import uuid
import shutil
import threading
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
COOKIES_FILE = os.path.join(BASE_DIR, "cookies.txt")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

JOBS = {}


def find_ffmpeg():
    path = shutil.which("ffmpeg")
    if path:
        return path
    winget_link = os.path.join(
        os.environ.get("LOCALAPPDATA", ""),
        "Microsoft",
        "WinGet",
        "Links",
        "ffmpeg.exe",
    )
    if os.path.exists(winget_link):
        return winget_link
    return None


def clean_error(msg):
    return re.sub(r"\x1b\[[0-9;]*m", "", str(msg)).strip()


def apply_auth(opts):
    if os.path.exists(COOKIES_FILE):
        opts["cookiefile"] = COOKIES_FILE


@app.route("/")
def index():
    html_path = os.path.join(BASE_DIR, "youtube-downloader.html")
    return send_file(html_path)


@app.route("/api/info", methods=["POST"])
def get_info():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()

    if not url:
        return jsonify({"error": "No URL provided."}), 400

    ydl_opts = {
        "extract_flat": "in_playlist",
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "skip_download": True,
    }
    apply_auth(ydl_opts)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        videos = []
        if "entries" in info and info["entries"] is not None:
            for entry in info["entries"]:
                if not entry or not entry.get("id"):
                    continue
                vid_id = entry["id"]
                title = entry.get("title") or "Untitled Video"
                if title in ("[Deleted video]", "[Private video]"):
                    continue
                videos.append({
                    "id": vid_id,
                    "title": title,
                    "duration": entry.get("duration"),
                    "thumbnail": f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg",
                    "url": f"https://www.youtube.com/watch?v={vid_id}",
                })

            if not videos:
                return jsonify({"error": "Playlist khali hai ya private hai."}), 404

            return jsonify({
                "type": "playlist",
                "title": info.get("title") or "YouTube Playlist",
                "videos": videos,
            })
        else:
            vid_id = info.get("id")
            thumb = info.get("thumbnail") or f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg"
            videos.append({
                "id": vid_id,
                "title": info.get("title") or "YouTube Video",
                "duration": info.get("duration"),
                "thumbnail": thumb,
                "url": info.get("webpage_url") or f"https://www.youtube.com/watch?v={vid_id}",
            })
            return jsonify({
                "type": "video",
                "title": "Video Found",
                "videos": videos,
            })

    except Exception as e:
        return jsonify({"error": f"Video fetch nahi ho paya: {clean_error(e)}"}), 500


def run_download(job_id, url, quality):
    job_dir = os.path.join(DOWNLOAD_DIR, job_id)
    os.makedirs(job_dir, exist_ok=True)
    ffmpeg_path = find_ffmpeg()
    has_ffmpeg = ffmpeg_path is not None

    def progress_hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            pct = (downloaded / total * 100) if total > 0 else 50
            JOBS[job_id]["status"] = "downloading"
            JOBS[job_id]["progress"] = round(pct, 1)
        elif d["status"] == "finished":
            JOBS[job_id]["status"] = "converting"
            JOBS[job_id]["progress"] = 100

    height = int(quality) if str(quality).isdigit() else 720

    def build_opts(client_list=None, loose_format=False):
        opts = {
            "outtmpl": os.path.join(job_dir, "%(title).80s.%(ext)s"),
            "restrictfilenames": True,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "no_color": True,
            "progress_hooks": [progress_hook],
        }
        apply_auth(opts)

        if has_ffmpeg:
            opts["ffmpeg_location"] = os.path.dirname(ffmpeg_path)

        if client_list:
            opts["extractor_args"] = {"youtube": {"player_client": client_list}}

        if quality == "mp3":
            opts["format"] = "bestaudio/best"
            if has_ffmpeg:
                opts["postprocessors"] = [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }]
        else:
            if has_ffmpeg:
                if loose_format:
                    opts["format"] = "bestvideo+bestaudio/best"
                else:
                    opts["format"] = (
                        f"bestvideo[height<={height}]+bestaudio/"
                        f"best[height<={height}]/bestvideo+bestaudio/best"
                    )
                opts["merge_output_format"] = "mp4"
            else:
                if loose_format:
                    opts["format"] = "best/bestvideo"
                else:
                    opts["format"] = f"best[height<={height}]/best"

        return opts

    attempts = [
        (None, False),
        (["web", "mweb"], False),
        (["android_vr", "tv"], True),
    ]

    last_error = None
    JOBS[job_id]["status"] = "fetching"

    for clients, loose in attempts:
        try:
            for old_file in os.listdir(job_dir):
                try:
                    os.remove(os.path.join(job_dir, old_file))
                except OSError:
                    pass

            ydl_opts = build_opts(client_list=clients, loose_format=loose)
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])

            files = [
                f for f in os.listdir(job_dir)
                if not f.endswith((".part", ".ytdl"))
            ]
            if files:
                final_path = os.path.join(job_dir, files[0])
                JOBS[job_id]["filepath"] = final_path
                JOBS[job_id]["filename"] = files[0]
                JOBS[job_id]["status"] = "ready"
                return
        except Exception as e:
            last_error = e

    JOBS[job_id]["status"] = "error"
    JOBS[job_id]["error"] = clean_error(last_error or "Download failed.")


@app.route("/api/prepare", methods=["POST"])
def prepare_download():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    quality = str(data.get("quality") or "720")

    if not url:
        return jsonify({"error": "Missing video URL."}), 400

    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {"status": "fetching", "progress": 0}

    thread = threading.Thread(target=run_download, args=(job_id, url, quality), daemon=True)
    thread.start()

    return jsonify({"job_id": job_id})


@app.route("/api/status/<job_id>", methods=["GET"])
def check_status(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"status": "error", "error": "Invalid job ID."}), 404
    return jsonify({
        "status": job.get("status"),
        "progress": job.get("progress", 0),
        "error": job.get("error"),
    })


@app.route("/api/file/<job_id>", methods=["GET"])
def serve_file(job_id):
    job = JOBS.get(job_id)
    if not job or job.get("status") != "ready":
        return jsonify({"error": "File ready nahi hai."}), 404
    return send_file(job["filepath"], as_attachment=True, download_name=job["filename"])


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)