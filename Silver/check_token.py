"""Check if the LinkedIn token is loaded correctly."""
from pathlib import Path
from dotenv import load_dotenv
import os

load_dotenv(Path(__file__).parent / "config" / ".env")

token = os.getenv("LINKEDIN_ACCESS_TOKEN", "")
urn   = os.getenv("LINKEDIN_PERSON_URN", "")

print(f"Token length : {len(token)}")
print(f"Token start  : {token[:10]}...")
print(f"Token end    : ...{token[-10:]}")
print(f"Has spaces   : {' ' in token}")
print(f"Has newline  : {chr(10) in token or chr(13) in token}")
print(f"URN          : {urn}")
print()

if len(token) < 100:
    print("❌ Token looks too short — LinkedIn tokens are usually 200+ characters")
elif token == "your-linkedin-access-token-here":
    print("❌ Still placeholder — token was not saved")
elif " " in token:
    print("❌ Token has spaces — copy it again without spaces")
else:
    print("✅ Token looks valid — testing API...")
    import requests
    resp = requests.get(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10
    )
    print(f"API response : {resp.status_code}")
    print(resp.json())
