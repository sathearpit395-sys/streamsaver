import os
import threading
import uuid
from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import yt_dlp

app = Flask(__name__, static_folder='.')
CORS(app)

PORT = int(os.environ.get("PORT", 5000))
DOWNLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'downloads')
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

download_jobs = {}

# yt-dlp common options to bypass 403 Forbidden
YTDLP_COMMON_OPTS = {
    'quiet': True,
    'no_warnings': True,
    'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'headers': {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
    }
}

@app.route('/')
def serve_frontend():
    return send_from_directory('.', 'youtube-downloader.html')

@app.route('/favicon.ico')
def favicon():
    return '', 204

def get_video_info(url):
    ydl_opts = {**YTDLP_COMMON_OPTS, 'noplaylist': True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        return {
            'title': info.get('title', 'YouTube Video'),
            'thumbnail': info.get('thumbnail', ''),
            'duration': info.get('duration', 0)
        }

def get_playlist_info(url):
    ydl_opts = {**YTDLP_COMMON_OPTS, 'extract_flat': True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        videos = []
        for entry in info.get('entries', []):
            if entry:
                videos.append({
                    'id': entry.get('id'),
                    'title': entry.get('title', 'Unknown'),
                    'thumbnail': f"https://i.ytimg.com/vi/{entry.get('id')}/hqdefault.jpg",
                    'duration': entry.get('duration', 0),
                })
        return {
            'title': info.get('title', 'YouTube Playlist'),
            'video_count': len(videos),
            'videos': videos,
        }

def download_task(job_id, url, quality, audio_only):
    try:
        download_jobs[job_id]['status'] = 'downloading'

        opts = YTDLP_COMMON_OPTS.copy()
        opts['outtmpl'] = os.path.join(DOWNLOAD_FOLDER, '%(title)s.%(ext)s')

        if audio_only:
            opts.update({
                'format': 'bestaudio/best',
                'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}],
            })
        else:
            opts.update({
                'format': f'bestvideo[height<={quality}]+bestaudio/best',
                'merge_output_format': 'mp4',
            })

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            if audio_only:
                filename = os.path.splitext(filename)[0] + '.mp3'

        download_jobs[job_id].update({'status': 'completed', 'filepath': filename, 'filename': os.path.basename(filename)})
    except Exception as e:
        download_jobs[job_id] = {'status': 'error', 'error': str(e)}

@app.route('/api/info', methods=['POST'])
def api_info():
    data = request.json or {}
    url = data.get('url', '')
    try:
        if 'playlist?list=' in url:
            return jsonify({'type': 'playlist', 'data': get_playlist_info(url)})
        return jsonify({'type': 'video', 'data': get_video_info(url)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.json or {}
    url = data.get('url')
    quality = data.get('quality', '720')
    audio_only = data.get('audio_only', False)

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
    if job and job.get('status') == 'completed':
        return send_file(job['filepath'], as_attachment=True)
    return "Error", 404

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT)
