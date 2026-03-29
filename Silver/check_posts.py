"""Check if posts are visible via LinkedIn API."""
from pathlib import Path
from dotenv import load_dotenv
import os, requests, urllib.parse

load_dotenv(Path(__file__).parent / "config" / ".env")

token = os.getenv("LINKEDIN_ACCESS_TOKEN", "")
urn   = os.getenv("LINKEDIN_PERSON_URN", "")

headers = {
    "Authorization": f"Bearer {token}",
    "X-Restli-Protocol-Version": "2.0.0",
}

# Fetch own posts
encoded = urllib.parse.quote(urn, safe="")
resp = requests.get(
    "https://api.linkedin.com/v2/ugcPosts",
    headers=headers,
    params={"q": "authors", "authors": f"List({encoded})", "count": 5},
    timeout=15
)

print(f"Status: {resp.status_code}")
data = resp.json()

posts = data.get("elements", [])
print(f"Total posts found: {len(posts)}")

for p in posts:
    post_id = p.get("id", "")
    state   = p.get("lifecycleState", "")
    try:
        text = p["specificContent"]["com.linkedin.ugc.ShareContent"]["shareCommentary"]["text"]
    except:
        text = "(no text)"
    print(f"\n  ID    : {post_id}")
    print(f"  State : {state}")
    print(f"  Text  : {text[:80]}")
