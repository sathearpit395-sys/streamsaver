import os
import threading
import uuid
import json
import urllib.request
import urllib.parse
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import yt_dlp
import imageio_ffmpeg

app = Flask(__name__, static_folder='.')
CORS(app)

PORT = int(os.environ.get("PORT", 5000))
# Use /tmp for downloads on Render, as it's the only writable area
DOWNLOAD_FOLDER = os.environ.get("TEMP", "/tmp/downloads")
if not os.path.exists(DOWNLOAD_FOLDER):
    os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)

FFMPEG_PATH = imageio_ffmpeg.get_ffmpeg_exe()
download_jobs = {}

# yt-dlp options optimized for Render Free Tier (Memory efficiency)
YTDLP_COMMON_OPTS = {
    'quiet': True,
    'no_warnings': True,
    'nocheckcertificate': True,
    'ignoreerrors': True,
    'ffmpeg_location': FFMPEG_PATH,
    'no_cache_dir': True,
    'rm_cachedir': True,
    'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'extractor_args': {
        'youtube': {
            'player_client': ['android', 'ios'],
            'skip': ['hls', 'dash']
        }
    }
}

@app.route('/')
def serve_frontend():
    return send_from_directory('.', 'youtube-downloader.html')

@app.route('/api/info', methods=['POST'])
def api_info():
    data = request.json or {}
    url = data.get('url', '').strip()
    try:
        ydl_opts = {**YTDLP_COMMON_OPTS, 'noplaylist': True}
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info: raise Exception("No info found")
            return jsonify({'type': 'video', 'data': {
                'title': info.get('title', 'Video'),
                'thumbnail': info.get('thumbnail', ''),
                'duration': info.get('duration', 0)
            }})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def download_task(job_id, url, quality, audio_only):
    try:
        download_jobs[job_id]['status'] = 'downloading'
        opts = YTDLP_COMMON_OPTS.copy()
        opts['outtmpl'] = os.path.join(DOWNLOAD_FOLDER, f'{job_id}.%(ext)s')

        if audio_only:
            opts.update({'format': 'bestaudio/best', 'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '128'}]})
        else:
            opts.update({'format': f'bestvideo[height<={quality}][ext=mp4]+bestaudio[ext=m4a]/best[height<={quality}]', 'merge_output_format': 'mp4'})

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            if audio_only: filename = filename.rsplit('.', 1)[0] + '.mp3'

        download_jobs[job_id].update({'status': 'completed', 'filepath': filename, 'filename': os.path.basename(filename)})
    except Exception as e:
        download_jobs[job_id] = {'status': 'error', 'error': str(e)}

@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.json or {}
    job_id = str(uuid.uuid4())
    download_jobs[job_id] = {'status': 'processing'}
    threading.Thread(target=download_task, args=(job_id, data.get('url'), data.get('quality'), data.get('audio_only'))).start()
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
