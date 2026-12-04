import os
import json
import urllib.request
import urllib.parse
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder='.')
CORS(app)

PORT = int(os.environ.get("PORT", 5000))

@app.route('/')
def serve_frontend():
    return send_from_directory('.', 'youtube-downloader.html')

@app.route('/favicon.ico')
def favicon():
    return '', 204

@app.route('/api/download', methods=['POST'])
def api_download():
    data = request.json or {}
    url = data.get('url', '').strip()
    download_mode = data.get('downloadMode', 'auto')

    if not url:
        return jsonify({'error': 'URL is required'}), 400

    try:
        # Call public Cobalt API securely from server-side (No CORS issues)
        cobalt_payload = json.dumps({
            'url': url,
            'downloadMode': download_mode
        }).encode('utf-8')

        req = urllib.request.Request(
            'https://co.wuk.sh/api/json',
            data=cobalt_payload,
            headers={
                'Accept': 'application/json',
                'Content-Type': 'application/json',
                'User-Agent': 'Mozilla/5.0'
            },
            method='POST'
        )

        with urllib.request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode('utf-8'))
            return jsonify(result)

    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT)
