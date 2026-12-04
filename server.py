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

def download_task(job_id, url, download_mode):
    try:
        download_jobs[job_id]['status'] = 'downloading'
        
        # yt-dlp configuration with mobile client bypass to avoid 403 / bot errors
        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'outtmpl': os.path.join(DOWNLOAD_FOLDER, f'{job_id}.%(ext)s'),
            'extractor_args': {'youtube': {'player_client': ['android', 'mweb']}}
        }

        if download_mode == 'audio':
            ydl_opts.update({
                'format': 'bestaudio/best',
                'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}],
            })
        else:
            ydl_opts.update({
                'format': 'best[ext=mp4]/best',
                'merge_output_format': 'mp4',
            })

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            if download_mode == 'audio':
                filename = filename.rsplit('.', 1)[0] + '.mp3'

        download_jobs[job_id].update({
            'status': 'completed',
            'filepath': filename,
            'filename': os.path.basename(filename)
        })
    except Exception as e:
        print(f"Download error [{job_id}]:", e)
        download_jobs[job_id] = {'status': 'error', 'error': str(e)}

@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.json or {}
    url = data.get('url', '').strip()
    download_mode = data.get('downloadMode', 'auto')

    if not url:
        return jsonify({'error': 'URL is required'}), 400

    job_id = str(uuid.uuid4())
    download_jobs[job_id] = {'status': 'processing'}

    thread = threading.Thread(target=download_task, args=(job_id, url, download_mode))
    thread.daemon = True
    thread.start()

    # Return download page or status URL
    return jsonify({
        'status': 'redirect',
        'url': f'/api/file/{job_id}'
    })

@app.route('/api/status/<job_id>')
def api_status(job_id):
    return jsonify(download_jobs.get(job_id, {'status': 'not_found'}))

@app.route('/api/file/<job_id>')
def api_file(job_id):
    job = download_jobs.get(job_id)
    if job and job.get('status') == 'completed' and os.path.exists(job.get('filepath', '')) :
        return send_file(job['filepath'], as_attachment=True)
    
    # If still processing, show simple waiting HTML or error
    return "<h3>Your video is being prepared and downloaded on the server... Please refresh this page in a few seconds!</h3>", 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT)
