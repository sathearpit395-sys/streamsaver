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

@app.route('/')
def serve_frontend():
    return send_from_directory('.', 'youtube-downloader.html')

@app.route('/favicon.ico')
def favicon():
    return '', 204

@app.route('/api/info', methods=['POST'])
def api_info():
    try:
        data = request.json or {}
        url = data.get('url', '').strip()
        if not url:
            return jsonify({'error': 'URL is required'}), 400

        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'noplaylist': True,
            'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return jsonify({
                'type': 'video',
                'data': {
                    'title': info.get('title', 'YouTube Video'),
                    'thumbnail': info.get('thumbnail', ''),
                    'duration': info.get('duration', 0)
                }
            })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def download_task(job_id, url, quality, audio_only):
    try:
        download_jobs[job_id]['status'] = 'downloading'
        
        opts = {
            'quiet': True,
            'no_warnings': True,
            'outtmpl': os.path.join(DOWNLOAD_FOLDER, f'{job_id}.%(ext)s'),
        }

        if audio_only:
            opts.update({
                'format': 'bestaudio/best',
                'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}],
            })
        else:
            opts.update({
                'format': f'best[height<={quality}]/best',
                'merge_output_format': 'mp4',
            })

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            if audio_only:
                filename = filename.rsplit('.', 1)[0] + '.mp3'

        download_jobs[job_id].update({
            'status': 'completed',
            'filepath': filename,
            'filename': os.path.basename(filename)
        })
    except Exception as e:
        download_jobs[job_id] = {'status': 'error', 'error': str(e)}

@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.json or {}
    url = data.get('url', '').strip()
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
    if job and job.get('status') == 'completed' and os.path.exists(job.get('filepath', '')):
        return send_file(job['filepath'], as_attachment=True)
    return jsonify({'error': 'File not ready'}), 404

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT)
