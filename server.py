import os
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import yt_dlp

app = Flask(__name__, static_folder='.')
CORS(app)

# Render hosting ke liye dynamic port
PORT = int(os.environ.get("PORT", 5000))
# API Key environment variable se
API_KEY = os.environ.get("YOUTUBE_API_KEY")

@app.route('/')
def serve_frontend():
    return send_from_directory('.', 'youtube-downloader.html')

@app.route('/api/info', methods=['POST'])
def get_info():
    url = request.json.get('url')
    # Yahan yt-dlp ke saath API_KEY ka use kar sakte hain agar zaroorat ho
    # yt_dlp options mein ye pass ho sakta hai
    return jsonify({"status": "ready", "key_present": API_KEY is not None})

# ... (baaki functions)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=PORT)
