# mcp_server.py
from flask import Flask, request
import subprocess
import json

app = Flask(__name__)

# Endpoint for LinkedIn posts
@app.route("/linkedin_post", methods=["POST"])
def linkedin_post():
    content = request.json.get("content")
    if not content:
        return {"status": "error", "message": "No content provided"}, 400

    # Save draft to a temp file
    with open("temp_post.txt", "w", encoding="utf-8") as f:
        f.write(content)

    # Call Playwright automation to post
    subprocess.Popen(["python", "linkedin_post_automation.py", "temp_post.txt"])

    return {"status": "ok", "message": "Post queued for LinkedIn"}

if __name__ == "__main__":
    app.run(port=5001)