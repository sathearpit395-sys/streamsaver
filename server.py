
import os
import re
import json
from urllib.parse import urlparse, parse_qs
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

from flask import Flask, request, jsonify, send_file
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HTML_FILE = os.path.join(BASE_DIR, "youtube-downloader.html")

API_KEY = os.environ.get("YOUTUBE_API_KEY", "")

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
PLAYLIST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{10,100}$")


def api_request(endpoint, params):
    if not API_KEY:
        raise ValueError("YouTube API key missing. Render Environment Variables check karo.")

    params["key"] = API_KEY

    query = "&".join(
        f"{k}={__import__('urllib.parse').parse.quote(str(v))}"
        for k, v in params.items()
    )

    url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{query}"

    req = Request(
        url,
        headers={"User-Agent": "StreamSaver/1.0"}
    )

    try:
        with urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))

    except HTTPError as e:
        try:
            error_data = json.loads(e.read().decode("utf-8"))
            message = error_data.get("error", {}).get(
                "message", "YouTube API request failed."
            )
        except Exception:
            message = "YouTube API request failed."

        raise ValueError(f"YouTube API error: {message}")

    except URLError:
        raise ValueError("YouTube server se connection nahi ho paya.")


def parse_duration(value):
    if not value:
        return None

    match = re.match(
        r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?",
        value
    )

    if not match:
        return None

    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)

    return hours * 3600 + minutes * 60 + seconds


def validate_url(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.strip("/")
        params = parse_qs(parsed.query)

        allowed_hosts = (
            host == "youtube.com"
            or host.endswith(".youtube.com")
            or host == "youtu.be"
        )

        if parsed.scheme not in ("http", "https") or not allowed_hosts:
            return None, "Valid YouTube URL paste karo."

        playlist_id = params.get("list", [""])[0]

        if playlist_id:
            if not PLAYLIST_ID_PATTERN.fullmatch(playlist_id):
                return None, "Playlist ID invalid hai."

            return {
                "type": "playlist",
                "id": playlist_id
            }, None

        video_id = None

        if host == "youtu.be":
            video_id = path.split("/")[0]

        elif path == "watch":
            video_id = params.get("v", [""])[0]

        elif path.startswith(("shorts/", "embed/", "live/")):
            video_id = path.split("/")[1]

        if not video_id or not VIDEO_ID_PATTERN.fullmatch(video_id):
            return None, "Video ID missing ya invalid hai."

        return {
            "type": "video",
            "id": video_id
        }, None

    except Exception:
        return None, "URL format invalid hai."


def get_thumbnail(thumbnails):
    for quality in ("maxres", "standard", "high", "medium", "default"):
        item = thumbnails.get(quality)
        if item and item.get("url"):
            return item["url"]

    return ""


def format_video(video):
    snippet = video.get("snippet", {})
    video_id = video.get("id", "")

    if isinstance(video_id, dict):
        video_id = video_id.get("videoId", "")

    if not video_id:
        return None

    thumbnails = snippet.get("thumbnails", {})
    details = video.get("contentDetails", {})

    return {
        "id": video_id,
        "title": snippet.get("title", "Untitled Video"),
        "description": snippet.get("description", ""),
        "channel": snippet.get("channelTitle", ""),
        "duration": parse_duration(details.get("duration")),
        "thumbnail": get_thumbnail(thumbnails)
            or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "embed_url": f"https://www.youtube-nocookie.com/embed/{video_id}"
    }


def get_video(video_id):
    data = api_request(
        "videos",
        {
            "part": "snippet,contentDetails",
            "id": video_id
        }
    )

    items = data.get("items", [])

    if not items:
        raise ValueError("Video nahi mila, private hai ya unavailable hai.")

    return format_video(items[0])


def get_playlist(playlist_id):
    playlist_data = api_request(
        "playlists",
        {
            "part": "snippet",
            "id": playlist_id
        }
    )

    playlist_items = playlist_data.get("items", [])

    if not playlist_items:
        raise ValueError("Playlist nahi mili ya private hai.")

    playlist_title = playlist_items[0]["snippet"]["title"]

    entries = []
    page_token = None

    # Fetch up to 200 playlist entries.
    while len(entries) < 200:
        params = {
            "part": "snippet,contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50
        }

        if page_token:
            params["pageToken"] = page_token

        data = api_request("playlistItems", params)

        for item in data.get("items", []):
            snippet = item.get("snippet", {})
            video_id = (
                item.get("contentDetails", {}).get("videoId")
                or snippet.get("resourceId", {}).get("videoId")
            )

            if video_id and VIDEO_ID_PATTERN.fullmatch(video_id):
                entries.append({
                    "id": video_id,
                    "snippet": snippet
                })

            if len(entries) >= 200:
                break

        page_token = data.get("nextPageToken")

        if not page_token:
            break

    if not entries:
        raise ValueError("Playlist mein available videos nahi mile.")

    videos = []
    ids = [entry["id"] for entry in entries]

    # Fetch duration and complete metadata in batches.
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]

        data = api_request(
            "videos",
            {
                "part": "snippet,contentDetails",
                "id": ",".join(batch)
            }
        )

        video_map = {
            item["id"]: item
            for item in data.get("items", [])
        }

        for entry in entries[start:start + 50]:
            video_id = entry["id"]
            video = video_map.get(video_id)

            if video:
                formatted = format_video(video)
            else:
                snippet = entry["snippet"]
                formatted = {
                    "id": video_id,
                    "title": snippet.get("title", "Unavailable video"),
                    "duration": None,
                    "thumbnail": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "embed_url": f"https://www.youtube-nocookie.com/embed/{video_id}",
                    "unavailable": True
                }

            if formatted:
                videos.append(formatted)

    return {
        "type": "playlist",
        "title": playlist_title,
        "videos": videos,
        "count": len(videos)
    }


@app.route("/")
def index():
    if not os.path.exists(HTML_FILE):
        return "StreamSaver HTML file missing.", 404

    return send_file(HTML_FILE)


@app.route("/api/health")
def health():
    return jsonify({
        "status": "online",
        "api_configured": bool(API_KEY),
        "app": "StreamSaver"
    })


@app.route("/api/info", methods=["POST"])
def get_info():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()

    if not url:
        return jsonify({"error": "YouTube URL paste karo."}), 400

    parsed, error = validate_url(url)

    if error:
        return jsonify({"error": error}), 400

    try:
        if parsed["type"] == "playlist":
            result = get_playlist(parsed["id"])
        else:
            video = get_video(parsed["id"])

            result = {
                "type": "video",
                "title": video["title"],
                "videos": [video],
                "count": 1
            }

        return jsonify(result)

    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    except Exception:
        app.logger.exception("Metadata request failed")
        return jsonify({
            "error": "Unexpected server error. Render logs check karo."
        }), 500


@app.route("/api/prepare", methods=["POST"])
def prepare_download():
    return jsonify({
        "error": (
            "YouTube API direct MP4/MP3 downloads provide nahi karti. "
            "Use the official YouTube player or authorized media files."
        )
    }), 501


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
import os
import re
import json
from urllib.parse import urlparse, parse_qs
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

from flask import Flask, request, jsonify, send_file
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HTML_FILE = os.path.join(BASE_DIR, "youtube-downloader.html")

API_KEY = os.environ.get("YOUTUBE_API_KEY", "")

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
PLAYLIST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{10,100}$")


def api_request(endpoint, params):
    if not API_KEY:
        raise ValueError("YouTube API key missing. Render Environment Variables check karo.")

    params["key"] = API_KEY

    query = "&".join(
        f"{k}={__import__('urllib.parse').parse.quote(str(v))}"
        for k, v in params.items()
    )

    url = f"https://www.googleapis.com/youtube/v3/{endpoint}?{query}"

    req = Request(
        url,
        headers={"User-Agent": "StreamSaver/1.0"}
    )

    try:
        with urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))

    except HTTPError as e:
        try:
            error_data = json.loads(e.read().decode("utf-8"))
            message = error_data.get("error", {}).get(
                "message", "YouTube API request failed."
            )
        except Exception:
            message = "YouTube API request failed."

        raise ValueError(f"YouTube API error: {message}")

    except URLError:
        raise ValueError("YouTube server se connection nahi ho paya.")


def parse_duration(value):
    if not value:
        return None

    match = re.match(
        r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?",
        value
    )

    if not match:
        return None

    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)

    return hours * 3600 + minutes * 60 + seconds


def validate_url(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.strip("/")
        params = parse_qs(parsed.query)

        allowed_hosts = (
            host == "youtube.com"
            or host.endswith(".youtube.com")
            or host == "youtu.be"
        )

        if parsed.scheme not in ("http", "https") or not allowed_hosts:
            return None, "Valid YouTube URL paste karo."

        playlist_id = params.get("list", [""])[0]

        if playlist_id:
            if not PLAYLIST_ID_PATTERN.fullmatch(playlist_id):
                return None, "Playlist ID invalid hai."

            return {
                "type": "playlist",
                "id": playlist_id
            }, None

        video_id = None

        if host == "youtu.be":
            video_id = path.split("/")[0]

        elif path == "watch":
            video_id = params.get("v", [""])[0]

        elif path.startswith(("shorts/", "embed/", "live/")):
            video_id = path.split("/")[1]

        if not video_id or not VIDEO_ID_PATTERN.fullmatch(video_id):
            return None, "Video ID missing ya invalid hai."

        return {
            "type": "video",
            "id": video_id
        }, None

    except Exception:
        return None, "URL format invalid hai."


def get_thumbnail(thumbnails):
    for quality in ("maxres", "standard", "high", "medium", "default"):
        item = thumbnails.get(quality)
        if item and item.get("url"):
            return item["url"]

    return ""


def format_video(video):
    snippet = video.get("snippet", {})
    video_id = video.get("id", "")

    if isinstance(video_id, dict):
        video_id = video_id.get("videoId", "")

    if not video_id:
        return None

    thumbnails = snippet.get("thumbnails", {})
    details = video.get("contentDetails", {})

    return {
        "id": video_id,
        "title": snippet.get("title", "Untitled Video"),
        "description": snippet.get("description", ""),
        "channel": snippet.get("channelTitle", ""),
        "duration": parse_duration(details.get("duration")),
        "thumbnail": get_thumbnail(thumbnails)
            or f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "embed_url": f"https://www.youtube-nocookie.com/embed/{video_id}"
    }


def get_video(video_id):
    data = api_request(
        "videos",
        {
            "part": "snippet,contentDetails",
            "id": video_id
        }
    )

    items = data.get("items", [])

    if not items:
        raise ValueError("Video nahi mila, private hai ya unavailable hai.")

    return format_video(items[0])


def get_playlist(playlist_id):
    playlist_data = api_request(
        "playlists",
        {
            "part": "snippet",
            "id": playlist_id
        }
    )

    playlist_items = playlist_data.get("items", [])

    if not playlist_items:
        raise ValueError("Playlist nahi mili ya private hai.")

    playlist_title = playlist_items[0]["snippet"]["title"]

    entries = []
    page_token = None

    # Fetch up to 200 playlist entries.
    while len(entries) < 200:
        params = {
            "part": "snippet,contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50
        }

        if page_token:
            params["pageToken"] = page_token

        data = api_request("playlistItems", params)

        for item in data.get("items", []):
            snippet = item.get("snippet", {})
            video_id = (
                item.get("contentDetails", {}).get("videoId")
                or snippet.get("resourceId", {}).get("videoId")
            )

            if video_id and VIDEO_ID_PATTERN.fullmatch(video_id):
                entries.append({
                    "id": video_id,
                    "snippet": snippet
                })

            if len(entries) >= 200:
                break

        page_token = data.get("nextPageToken")

        if not page_token:
            break

    if not entries:
        raise ValueError("Playlist mein available videos nahi mile.")

    videos = []
    ids = [entry["id"] for entry in entries]

    # Fetch duration and complete metadata in batches.
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]

        data = api_request(
            "videos",
            {
                "part": "snippet,contentDetails",
                "id": ",".join(batch)
            }
        )

        video_map = {
            item["id"]: item
            for item in data.get("items", [])
        }

        for entry in entries[start:start + 50]:
            video_id = entry["id"]
            video = video_map.get(video_id)

            if video:
                formatted = format_video(video)
            else:
                snippet = entry["snippet"]
                formatted = {
                    "id": video_id,
                    "title": snippet.get("title", "Unavailable video"),
                    "duration": None,
                    "thumbnail": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "embed_url": f"https://www.youtube-nocookie.com/embed/{video_id}",
                    "unavailable": True
                }

            if formatted:
                videos.append(formatted)

    return {
        "type": "playlist",
        "title": playlist_title,
        "videos": videos,
        "count": len(videos)
    }


@app.route("/")
def index():
    if not os.path.exists(HTML_FILE):
        return "StreamSaver HTML file missing.", 404

    return send_file(HTML_FILE)


@app.route("/api/health")
def health():
    return jsonify({
        "status": "online",
        "api_configured": bool(API_KEY),
        "app": "StreamSaver"
    })


@app.route("/api/info", methods=["POST"])
def get_info():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()

    if not url:
        return jsonify({"error": "YouTube URL paste karo."}), 400

    parsed, error = validate_url(url)

    if error:
        return jsonify({"error": error}), 400

    try:
        if parsed["type"] == "playlist":
            result = get_playlist(parsed["id"])
        else:
            video = get_video(parsed["id"])

            result = {
                "type": "video",
                "title": video["title"],
                "videos": [video],
                "count": 1
            }

        return jsonify(result)

    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    except Exception:
        app.logger.exception("Metadata request failed")
        return jsonify({
            "error": "Unexpected server error. Render logs check karo."
        }), 500


@app.route("/api/prepare", methods=["POST"])
def prepare_download():
    return jsonify({
        "error": (
            "YouTube API direct MP4/MP3 downloads provide nahi karti. "
            "Use the official YouTube player or authorized media files."
        )
    }), 501


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
