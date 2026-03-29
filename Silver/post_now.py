"""
Quick test: draft a LinkedIn post and publish it immediately.
Run from Silver/ directory:  python post_now.py
"""
import json
import sys
from pathlib import Path
from dotenv import load_dotenv

_root = Path(__file__).resolve().parent
load_dotenv(_root / "config" / ".env")

sys.path.insert(0, str(_root / "mcp_servers"))

from linkedin_server import draft_linkedin_post, post_linkedin_update

from datetime import datetime
CONTENT = f"Digital FTE Silver Tier is live! Automation running as of {datetime.now().strftime('%Y-%m-%d %H:%M')}. #AI #Automation #DigitalFTE"

print("Step 1 — Posting directly to LinkedIn...")
result = post_linkedin_update(CONTENT)
print(json.dumps(result, indent=2))

if result.get("success"):
    print("\nSUCCESS - post is live on LinkedIn!")
    print(f"   Post ID: {result.get('post_id')}")
else:
    print("\nFAILED - see error above")
    print("\nStep 2 — Saving as draft to Pending_Approval instead...")
    draft = draft_linkedin_post(CONTENT)
    print(json.dumps(draft, indent=2))
