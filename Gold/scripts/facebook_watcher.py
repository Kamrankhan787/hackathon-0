"""
Facebook Watcher — Gold Tier Digital FTE
Polls Facebook Graph API for page comments, DMs, and mentions.
Creates YAML-frontmatter .md tasks in /Inbox.

Requires:
  FACEBOOK_PAGE_ACCESS_TOKEN in .env
  FACEBOOK_PAGE_ID in .env (or set in config/settings.json channels.facebook.page_id)
"""

import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v19.0"
PAGE_TOKEN = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "")
PAGE_ID = os.getenv("FACEBOOK_PAGE_ID", "")


# ── Deduplication ─────────────────────────────────────────────────────────────

def load_seen_ids(seen_file: Path) -> set:
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen_ids(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


# ── Graph API helpers ─────────────────────────────────────────────────────────

def graph_get(endpoint: str, params: dict = None) -> dict:
    """GET from Graph API with error handling."""
    url = f"{GRAPH_BASE}/{endpoint}"
    p = {"access_token": PAGE_TOKEN}
    if params:
        p.update(params)
    try:
        resp = requests.get(url, params=p, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as e:
        log.error("Graph API error for %s: %s", endpoint, e)
        raise


# ── Priority scoring ──────────────────────────────────────────────────────────

def assess_social_priority(text: str, source_type: str, triage_config: dict) -> tuple[str, float]:
    """Returns (priority_label, confidence)."""
    text_lower = text.lower()
    urgent_kws = [k.lower() for k in triage_config.get("urgent_keywords", [])]
    social_kws = [k.lower() for k in triage_config.get("social_keywords", [])]

    # DMs always HIGH
    if source_type == "dm":
        return "HIGH", 0.88

    # Urgent keywords
    if any(k in text_lower for k in urgent_kws):
        return "URGENT", 0.92

    # Complaint / negative social
    negative = ["complaint", "issue", "problem", "refund", "terrible", "awful", "worst", "scam"]
    if any(k in text_lower for k in negative):
        return "HIGH", 0.90

    # Social keywords
    if any(k in text_lower for k in social_kws):
        return "MEDIUM", 0.82

    return "LOW", 0.75


# ── Task file builder ─────────────────────────────────────────────────────────

def build_task_file(item_id: str, source_type: str, sender: str, text: str,
                    created_time: str, priority: str, confidence: float) -> str:
    snippet = text.strip()[:400].replace("\n", " ")
    now = datetime.now(timezone.utc).isoformat()
    safe_text = text[:80]

    return f"""---
id: {item_id}
source: facebook
channel: facebook_{source_type}
sender: {sender}
text_preview: {safe_text[:60]}
priority: {priority}
confidence: {confidence:.2f}
status: inbox
created: {now}
original_time: {created_time}
tags: [facebook, social, {source_type}, {priority.lower()}]
---

## Facebook {source_type.title()}

**From:** {sender}
**Time:** {created_time}
**Type:** {source_type}

{snippet}{"..." if len(text) > 400 else ""}

## Suggested Action

{"Reply required — marked URGENT, address within 1 hour." if priority == "URGENT"
 else "Reply or review required." if priority == "HIGH"
 else "Monitor — reply when convenient." if priority == "MEDIUM"
 else "Low priority — log and archive if not actionable."}
"""


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


# ── Audit log ─────────────────────────────────────────────────────────────────

def append_audit(audit_log: Path, item_id: str, source_type: str, priority: str, result: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: facebook_intake\n"
        f"  Item ID: {item_id}\n"
        f"  Type: {source_type}\n"
        f"  Priority assigned: {priority}\n"
        f"  Result: {result}\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Poll functions ────────────────────────────────────────────────────────────

def poll_feed_comments(page_id: str, seen: set, inbox_path: Path,
                       audit_log: Path, triage_config: dict) -> int:
    """Poll page feed for new comments."""
    new_count = 0
    try:
        data = graph_get(f"{page_id}/feed", {
            "fields": "id,message,created_time,from,comments{id,message,created_time,from}",
            "limit": 20
        })
    except Exception:
        return 0

    for post in data.get("data", []):
        comments = post.get("comments", {}).get("data", [])
        for comment in comments:
            cid = comment["id"]
            if cid in seen:
                continue

            sender = comment.get("from", {}).get("name", "Unknown")
            text = comment.get("message", "")
            created_time = comment.get("created_time", "")
            priority, confidence = assess_social_priority(text, "comment", triage_config)

            content = build_task_file(cid, "comment", sender, text, created_time, priority, confidence)
            safe_name = sanitize_filename(f"[{priority}]_fb_comment_{sender}")
            task_file = inbox_path / f"{safe_name}.md"
            if task_file.exists():
                h = hashlib.md5(cid.encode()).hexdigest()[:6]
                task_file = inbox_path / f"{safe_name}_{h}.md"

            task_file.write_text(content, encoding="utf-8")
            seen.add(cid)
            new_count += 1
            append_audit(audit_log, cid, "comment", priority, f"created {task_file.name}")
            log.info("Inbox ← [%s] Facebook comment from %s (confidence=%.2f)", priority, sender, confidence)

    return new_count


def poll_conversations(page_id: str, seen: set, inbox_path: Path,
                       audit_log: Path, triage_config: dict) -> int:
    """Poll page DM conversations for new messages."""
    new_count = 0
    try:
        data = graph_get(f"{page_id}/conversations", {
            "fields": "id,messages{id,message,created_time,from}",
            "limit": 20
        })
    except Exception:
        return 0

    for conv in data.get("data", []):
        for msg in conv.get("messages", {}).get("data", []):
            mid = msg["id"]
            if mid in seen:
                continue

            sender = msg.get("from", {}).get("name", "Unknown")
            text = msg.get("message", "")
            created_time = msg.get("created_time", "")
            priority, confidence = assess_social_priority(text, "dm", triage_config)

            content = build_task_file(mid, "dm", sender, text, created_time, priority, confidence)
            safe_name = sanitize_filename(f"[{priority}]_fb_dm_{sender}")
            task_file = inbox_path / f"{safe_name}.md"
            if task_file.exists():
                h = hashlib.md5(mid.encode()).hexdigest()[:6]
                task_file = inbox_path / f"{safe_name}_{h}.md"

            task_file.write_text(content, encoding="utf-8")
            seen.add(mid)
            new_count += 1
            append_audit(audit_log, mid, "dm", priority, f"created {task_file.name}")
            log.info("Inbox ← [%s] Facebook DM from %s (confidence=%.2f)", priority, sender, confidence)

    return new_count


# ── Main poll ─────────────────────────────────────────────────────────────────

def poll_facebook(settings: dict):
    inbox_path = Path(settings["vault"]["inbox"])
    audit_log = Path(settings["vault"]["audit_log"])
    triage_config = settings.get("triage", {})
    seen_file = Path(settings["vault"]["path"]) / ".seen_facebook.json"
    channel_cfg = settings["channels"]["facebook"]
    page_id = channel_cfg.get("page_id") or PAGE_ID

    inbox_path.mkdir(parents=True, exist_ok=True)

    if not PAGE_TOKEN:
        log.error("FACEBOOK_PAGE_ACCESS_TOKEN not set. Skipping Facebook poll.")
        return 0

    if not page_id:
        log.error("FACEBOOK_PAGE_ID not set in config or .env. Skipping Facebook poll.")
        return 0

    seen = load_seen_ids(seen_file)
    total = 0

    monitor = channel_cfg.get("monitor", ["feed", "conversations"])
    if "feed" in monitor or "comments" in monitor:
        total += poll_feed_comments(page_id, seen, inbox_path, audit_log, triage_config)
    if "conversations" in monitor:
        total += poll_conversations(page_id, seen, inbox_path, audit_log, triage_config)

    save_seen_ids(seen_file, seen)
    log.info("Facebook poll complete: %d new item(s)", total)
    return total


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Facebook Watcher — Gold Tier")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.once:
        count = poll_facebook(settings)
        print(f"Done. {count} new item(s) added to Inbox.")
    else:
        interval = settings["channels"]["facebook"]["poll_interval_seconds"]
        print(f"Facebook watcher running (poll every {interval}s). Ctrl+C to stop.")
        while True:
            try:
                poll_facebook(settings)
            except Exception as e:
                log.error("Poll failed: %s", e)
            time.sleep(interval)
