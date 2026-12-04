import os
import threading
import uuid
import json
import urllib.request
import urllib.parse
from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import yt_dlp

app = Flask(__name__, static_folder='.')
CORS(app)

PORT = int(os.environ.get("PORT", 5000))
DOWNLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'downloads')
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

download_jobs = {}

# yt-dlp options configured to bypass YouTube cloud IP block / player response errors
YTDLP_COMMON_OPTS = {
    'quiet': True,
    'no_warnings': True,
    'nocheckcertificate': True,
    'ignoreerrors': True,
    'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'headers': {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
    },
    'extractor_args': {
        'youtube': {
            'player_client': ['android', 'ios', 'mweb', 'web_creator'],
            'skip': ['hls', 'dash']
        }
    }
}

@app.route('/')
def serve_frontend():
    return send_from_directory('.', 'youtube-downloader.html')

@app.route('/favicon.ico')
def favicon():
    return '', 204

def fetch_oembed_info(url):
    """Fallback metadata extractor using YouTube's oEmbed API (100% reliable on Render)"""
    try:
        oembed_url = f"https://www.youtube.com/oembed?url={urllib.parse.quote(url)}&format=json"
        req = urllib.request.Request(
            oembed_url,
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
        )
        with urllib.request.urlopen(req, timeout=8) as response:
            data = json.loads(response.read().decode('utf-8'))
            return {
                'title': data.get('title', 'YouTube Video'),
                'thumbnail': data.get('thumbnail_url', ''),
                'duration': 0
            }
    except Exception as e:
        print("oEmbed fetch failed:", e)
        return None

def get_video_info(url):
    """Fetch video metadata: try yt-dlp first, fallback to oEmbed"""
    try:
        ydl_opts = {**YTDLP_COMMON_OPTS, 'noplaylist': True}
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info and 'title' in info:
                return {
                    'title': info.get('title', 'YouTube Video'),
                    'thumbnail': info.get('thumbnail', ''),
                    'duration': info.get('duration', 0)
                }
    except Exception as e:
        print("yt-dlp info extract failed, trying oEmbed fallback:", e)

    # Fallback to YouTube oEmbed API
    oembed_data = fetch_oembed_info(url)
    if oembed_data:
        return oembed_data

    raise Exception("Unable to extract video information from YouTube.")

def get_playlist_info(url):
    """Fetch playlist metadata"""
    ydl_opts = {**YTDLP_COMMON_OPTS, 'extract_flat': True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if not info:
            raise Exception("Unable to extract playlist information.")

        videos = []
        for entry in info.get('entries', []):
            if entry:
                v_id = entry.get('id')
                v_title = entry.get('title', 'YouTube Video')
                v_thumb = f"https://i.ytimg.com/vi/{v_id}/hqdefault.jpg" if v_id else ''
                videos.append({
                    'id': v_id,
                    'title': v_title,
                    'thumbnail': v_thumb,
                    'duration': entry.get('duration', 0),
                })
        return {
            'title': info.get('title', 'YouTube Playlist'),
            'video_count': len(videos),
            'videos': videos,
        }

def download_task(job_id, url, quality, audio_only):
    """Background task to download media using android/mweb client bypass"""
    try:
        download_jobs[job_id]['status'] = 'downloading'

        opts = YTDLP_COMMON_OPTS.copy()
        opts['outtmpl'] = os.path.join(DOWNLOAD_FOLDER, '%(title)s.%(ext)s')

        if audio_only:
            opts.update({
                'format': 'bestaudio/best',
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '192'
                }],
            })
        else:
            # Flexible quality format selection
            opts.update({
                'format': f'bestvideo[height<={quality}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={quality}]+bestaudio/best[height<={quality}]/best',
                'merge_output_format': 'mp4',
            })

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            if audio_only:
                filename = os.path.splitext(filename)[0] + '.mp3'

        download_jobs[job_id].update({
            'status': 'completed',
            'filepath': filename,
            'filename': os.path.basename(filename)
        })
    except Exception as e:
        print(f"Download task error [{job_id}]:", e)
        download_jobs[job_id] = {'status': 'error', 'error': str(e)}

@app.route('/api/info', methods=['POST'])
def api_info():
    data = request.json or {}
    url = data.get('url', '').strip()

    if not url:
        return jsonify({'error': 'URL is required'}), 400

    try:
        if 'playlist?list=' in url:
            info = get_playlist_info(url)
            return jsonify({'type': 'playlist', 'data': info})
        else:
            info = get_video_info(url)
            return jsonify({'type': 'video', 'data': info})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.json or {}
    url = data.get('url', '').strip()
    quality = data.get('quality', '720')
    audio_only = data.get('audio_only', False)

    if not url:
        return jsonify({'error': 'URL is required'}), 400

    job_id = str(uuid.uuid4())
    download_jobs[job_id] = {'status': 'processing'}

    thread = threading.Thread(target=download_task, args=(job_id, url, quality, audio_only))
    thread.daemon = True
    thread.start()

    return jsonify({'job_id': job_id})

@app.route('/api/status/<job_id>')
def api_status(job_id):
    return jsonify(download_jobs.get(job_id, {'status': 'not_found'}))

@app.route('/api/file/<job_id>')
def api_file(job_id):
    job = download_jobs.get(job_id)
    if job and job.get('status') == 'completed' and os.path.exists(job.get('filepath', '')):
        return send_file(job['filepath'], as_attachment=True)
    return jsonify({'error': 'File not ready or failed'}), 404

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT)
