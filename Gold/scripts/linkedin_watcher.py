"""
LinkedIn Watcher — Gold Tier Digital FTE
Uses LinkedIn API v2 to monitor own posts for new comments and reactions.
Extends Silver with CRM contact lookup and autonomous routing.

What the standard LinkedIn API CAN monitor:
  - Your own UGC posts and their comments (via socialActions)
  - Likes/reactions on your own posts

What requires LinkedIn Partner access (NOT included):
  - Incoming DMs  - Notifications feed  - Connection request list

Required env vars:
  LINKEDIN_ACCESS_TOKEN  — OAuth 2.0 Bearer token
  LINKEDIN_PERSON_URN    — e.g. urn:li:person:XXXXXXXXXX
"""

import json
import hashlib
import logging
import os
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

_root = Path(__file__).resolve().parent.parent

LINKEDIN_API_BASE = "https://api.linkedin.com/v2"


# ── Auth helpers ──────────────────────────────────────────────────────────────

def _token() -> str:
    t = os.getenv("LINKEDIN_ACCESS_TOKEN", "")
    if not t:
        raise EnvironmentError("LINKEDIN_ACCESS_TOKEN not set in .env")
    return t


def _person_urn() -> str:
    urn = os.getenv("LINKEDIN_PERSON_URN", "")
    if not urn:
        raise EnvironmentError(
            "LINKEDIN_PERSON_URN not set in .env — "
            "run: python mcp_servers/linkedin_server.py --get-urn"
        )
    return urn


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {_token()}",
        "X-Restli-Protocol-Version": "2.0.0",
    }


def _api_get(path: str, params: dict = None) -> dict:
    url = f"{LINKEDIN_API_BASE}{path}"
    resp = requests.get(url, headers=_headers(), params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


# ── CRM lookup ────────────────────────────────────────────────────────────────

def lookup_crm_contact(name: str, settings: dict) -> Optional[dict]:
    """Search CRM vault for a contact matching name."""
    crm_path = Path(settings["vault"].get("crm", "./vault/CRM"))
    if not crm_path.exists():
        return None
    name_lower = name.lower()
    for md_file in crm_path.glob("*.md"):
        content = md_file.read_text(encoding="utf-8")
        if name_lower in content.lower():
            return {"name": name, "file": str(md_file), "known": True}
    return None


def call_crm_log_interaction(contact_name: str, note: str):
    """Log a LinkedIn interaction to CRM via crm_server.py."""
    request = {
        "jsonrpc": "2.0", "id": 1,
        "method": "tools/call",
        "params": {
            "name": "log_interaction",
            "arguments": {"contact_id": 0, "note": f"[LinkedIn] {note}", "contact_name": contact_name}
        }
    }
    crm_path = _root / "mcp_servers" / "crm_server.py"
    try:
        subprocess.run(
            [sys.executable, str(crm_path), "--mcp"],
            input=json.dumps(request),
            capture_output=True, text=True, timeout=30,
            cwd=str(_root)
        )
    except Exception as e:
        log.warning("CRM log_interaction failed: %s", e)


# ── LinkedIn API pollers ───────────────────────────────────────────────────────

def fetch_own_posts() -> list[dict]:
    """Fetch recent UGC posts by this user."""
    try:
        urn = _person_urn()
        encoded = urllib.parse.quote(urn, safe="")
        data = _api_get(
            "/ugcPosts",
            params={"q": "authors", "authors": f"List({encoded})", "count": 10}
        )
        return data.get("elements", [])
    except requests.HTTPError as e:
        log.error("LinkedIn API error fetching posts: %s %s", e.response.status_code, e.response.text)
        return []
    except Exception as e:
        log.error("Failed to fetch own posts: %s", e)
        return []


def fetch_comments_on_post(post_urn: str) -> list[dict]:
    """Fetch comments for a single post."""
    try:
        encoded = urllib.parse.quote(post_urn, safe="")
        data = _api_get(f"/socialActions/{encoded}/comments", params={"count": 20})
        return data.get("elements", [])
    except requests.HTTPError as e:
        if e.response.status_code != 403:
            log.warning("Error fetching comments for %s: %s", post_urn, e)
        return []
    except Exception as e:
        log.warning("Failed to fetch comments for %s: %s", post_urn, e)
        return []


def fetch_likes_on_post(post_urn: str) -> list[dict]:
    """Fetch likes/reactions for a single post."""
    try:
        encoded = urllib.parse.quote(post_urn, safe="")
        data = _api_get(f"/socialActions/{encoded}/likes", params={"count": 50})
        return data.get("elements", [])
    except requests.HTTPError as e:
        if e.response.status_code != 403:
            log.warning("Error fetching likes for %s: %s", post_urn, e)
        return []
    except Exception as e:
        log.warning("Failed to fetch likes for %s: %s", post_urn, e)
        return []


# ── Task file builders (Gold: includes autonomous flag + CRM info) ─────────────

def build_comment_task(post_urn: str, post_preview: str, comment: dict,
                        crm_contact: Optional[dict]) -> str:
    created = datetime.now(timezone.utc).isoformat()
    commenter_urn = comment.get("actor", "unknown")
    if isinstance(commenter_urn, dict):
        commenter_urn = str(commenter_urn)
    comment_text = ""
    try:
        comment_text = comment["message"]["text"]
    except (KeyError, TypeError):
        comment_text = str(comment.get("message", ""))

    item_id = hashlib.md5(f"{post_urn}{commenter_urn}{comment_text}".encode()).hexdigest()[:16]
    known = crm_contact is not None
    # Gold: known commenters eligible for autonomous reply
    autonomous = known
    priority = "HIGH" if known else "MEDIUM"
    confidence = 0.92 if known else 0.78

    return f"""---
id: li_comment_{item_id}
source: linkedin
channel: linkedin
type: comment
post_urn: {post_urn}
commenter_urn: {commenter_urn}
priority: {priority}
confidence: {confidence:.2f}
status: {"needs_action" if autonomous else "inbox"}
autonomous: {str(autonomous).lower()}
action_type: send_linkedin_reply
agent: LINKEDIN
crm_contact_known: {str(known).lower()}
crm_contact_name: {crm_contact.get('name', '') if known else ''}
created: {created}
approved: false
tags: [linkedin, comment, {priority.lower()}]
---

## LinkedIn Comment on Your Post

**Post:** {post_preview[:100]}

**Comment:** {comment_text}

**Commenter URN:** {commenter_urn}
**CRM Status:** {"✅ Known contact — eligible for autonomous reply" if known else "⚠️ Unknown commenter — human review required"}

## Gold Tier Action

{"**Ralph Wiggum will draft a reply** via linkedin_server.py through guardrails." if autonomous else "Review the comment and draft a reply if relevant. Use approval workflow before posting."}
"""


def build_engagement_summary_task(post_urn: str, post_preview: str,
                                   comment_count: int, like_count: int) -> str:
    created = datetime.now(timezone.utc).isoformat()
    item_id = hashlib.md5(f"{post_urn}{created}".encode()).hexdigest()[:16]

    return f"""---
id: li_engagement_{item_id}
source: linkedin
channel: linkedin
type: engagement_summary
post_urn: {post_urn}
comment_count: {comment_count}
like_count: {like_count}
priority: LOW
confidence: 0.90
status: inbox
autonomous: false
created: {created}
tags: [linkedin, engagement, summary]
---

## LinkedIn Post Engagement Update

**Post:** {post_preview[:120]}

| Metric | Count |
|--------|-------|
| Comments | {comment_count} |
| Likes | {like_count} |

## Gold Tier Action

{"⚡ High engagement — Ralph Wiggum will assess if replies needed." if comment_count >= 3 else "Monitor engagement. Reply to comments to boost reach."}
"""


# ── Dedup + audit ─────────────────────────────────────────────────────────────

def load_seen(seen_file: Path) -> set:
    return set(json.loads(seen_file.read_text())) if seen_file.exists() else set()


def save_seen(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


def append_audit(audit_log: Path, item_id: str, item_type: str, detail: str, autonomous: bool):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: linkedin_intake\n"
        f"  Type: {item_type}\n"
        f"  ID: {item_id}\n"
        f"  Detail: {detail}\n"
        f"  Autonomous eligible: {'yes' if autonomous else 'no'}\n"
        f"  Result: task created\n"
        f"  Human approval required: {'no (known contact)' if autonomous else 'yes'}\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


# ── Main poll ─────────────────────────────────────────────────────────────────

def poll_linkedin(settings: dict):
    inbox_path = Path(settings["vault"]["inbox"])
    needs_action_path = Path(settings["vault"]["needs_action"])
    audit_log = Path(settings["vault"]["audit_log"])
    seen_file = Path(settings["vault"]["path"]) / ".seen_linkedin.json"

    inbox_path.mkdir(parents=True, exist_ok=True)
    needs_action_path.mkdir(parents=True, exist_ok=True)
    seen = load_seen(seen_file)
    new_count = 0

    try:
        posts = fetch_own_posts()
    except EnvironmentError as e:
        log.error("LinkedIn config error: %s", e)
        return 0

    if not posts:
        log.info("No LinkedIn posts found (check LINKEDIN_PERSON_URN and token scopes).")
        return 0

    for post in posts:
        post_urn = post.get("id", "")
        if not post_urn:
            continue

        post_text = ""
        try:
            post_text = post["specificContent"]["com.linkedin.ugc.ShareContent"]["shareCommentary"]["text"]
        except (KeyError, TypeError):
            post_text = "(no text)"

        # Monitor individual comments
        comments = fetch_comments_on_post(post_urn)
        for comment in comments:
            comment_id = comment.get("id", "")
            if not comment_id:
                c_text = str(comment.get("message", ""))
                comment_id = hashlib.md5(f"{post_urn}{c_text}".encode()).hexdigest()[:16]

            seen_key = f"comment_{comment_id}"
            if seen_key in seen:
                continue

            # Gold: CRM lookup on commenter
            commenter_urn = str(comment.get("actor", ""))
            crm_contact = lookup_crm_contact(commenter_urn, settings)
            autonomous = crm_contact is not None

            task_content = build_comment_task(post_urn, post_text, comment, crm_contact)
            safe_name = sanitize_filename(f"li_comment_{comment_id}")
            dest_path = needs_action_path if autonomous else inbox_path
            task_file = dest_path / f"{safe_name}.md"
            task_file.write_text(task_content, encoding="utf-8")

            if crm_contact:
                call_crm_log_interaction(
                    crm_contact["name"],
                    f"commented on your post: {post_text[:60]}"
                )

            seen.add(seen_key)
            new_count += 1
            append_audit(audit_log, seen_key, "linkedin_comment",
                         f"on post {post_urn[:40]}", autonomous)
            log.info("LinkedIn %s ← new comment on post %s (autonomous=%s)",
                     "Needs_Action" if autonomous else "Inbox", post_urn[:40], autonomous)

        # Engagement summary (once per new post)
        post_seen_key = f"post_summary_{post_urn}"
        if post_seen_key not in seen:
            likes = fetch_likes_on_post(post_urn)
            if len(comments) > 0 or len(likes) > 0:
                task_content = build_engagement_summary_task(
                    post_urn, post_text, len(comments), len(likes)
                )
                safe_name = sanitize_filename(f"li_engagement_{post_urn[-20:]}")
                task_file = inbox_path / f"{safe_name}.md"
                task_file.write_text(task_content, encoding="utf-8")
                seen.add(post_seen_key)
                new_count += 1
                append_audit(audit_log, post_seen_key, "engagement_summary",
                             f"{len(comments)} comments, {len(likes)} likes", False)

    save_seen(seen_file, seen)
    log.info("LinkedIn poll complete: %d new item(s)", new_count)
    return new_count


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="LinkedIn Watcher — Gold Tier (API v2)")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.once:
        count = poll_linkedin(settings)
        print(f"Done. {count} new item(s) created.")
    else:
        interval = settings["channels"]["linkedin"]["poll_interval_seconds"]
        print(f"LinkedIn watcher running (poll every {interval}s). Ctrl+C to stop.")
        while True:
            try:
                poll_linkedin(settings)
            except Exception as e:
                log.error("Poll failed: %s", e)
            time.sleep(interval)
