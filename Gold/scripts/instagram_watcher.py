"""
Instagram Watcher — Gold Tier Digital FTE
Polls Instagram Graph API for comments, mentions, and story replies.
Creates YAML-frontmatter .md tasks in /Inbox.

Requires:
  FACEBOOK_PAGE_ACCESS_TOKEN in .env  (shared token — IG is linked to FB page)
  INSTAGRAM_USER_ID in .env (or set in config/settings.json channels.instagram.ig_user_id)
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
IG_USER_ID = os.getenv("INSTAGRAM_USER_ID", "")


# ── Deduplication ─────────────────────────────────────────────────────────────

def load_seen_ids(seen_file: Path) -> set:
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen_ids(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


# ── Graph API helper ──────────────────────────────────────────────────────────

def graph_get(endpoint: str, params: dict = None) -> dict:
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

def assess_ig_priority(text: str, source_type: str, triage_config: dict) -> tuple[str, float]:
    text_lower = text.lower()
    urgent_kws = [k.lower() for k in triage_config.get("urgent_keywords", [])]

    negative = ["complaint", "issue", "problem", "refund", "terrible", "awful", "scam", "hate"]
    if any(k in text_lower for k in negative):
        return "HIGH", 0.90

    if source_type == "mention":
        return "MEDIUM", 0.82

    if any(k in text_lower for k in urgent_kws):
        return "URGENT", 0.92

    return "LOW", 0.72


# ── Task file builder ─────────────────────────────────────────────────────────

def build_task_file(item_id: str, source_type: str, username: str, text: str,
                    timestamp: str, priority: str, confidence: float, media_url: str = "") -> str:
    snippet = text.strip()[:400].replace("\n", " ")
    now = datetime.now(timezone.utc).isoformat()

    media_line = f"**Media:** {media_url}\n" if media_url else ""

    return f"""---
id: {item_id}
source: instagram
channel: instagram_{source_type}
sender: @{username}
text_preview: {text[:60]}
priority: {priority}
confidence: {confidence:.2f}
status: inbox
created: {now}
original_time: {timestamp}
tags: [instagram, social, {source_type}, {priority.lower()}]
---

## Instagram {source_type.title()}

**From:** @{username}
**Time:** {timestamp}
**Type:** {source_type}
{media_line}
{snippet}{"..." if len(text) > 400 else ""}

## Suggested Action

{"Reply required — marked URGENT." if priority == "URGENT"
 else "Review and draft reply — HIGH priority." if priority == "HIGH"
 else "Monitor — reply when convenient." if priority == "MEDIUM"
 else "Low priority — log and archive if not actionable."}
"""


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


# ── Audit log ─────────────────────────────────────────────────────────────────

def append_audit(audit_log: Path, item_id: str, source_type: str, priority: str, result: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: instagram_intake\n"
        f"  Item ID: {item_id}\n"
        f"  Type: {source_type}\n"
        f"  Priority assigned: {priority}\n"
        f"  Result: {result}\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Poll functions ────────────────────────────────────────────────────────────

def poll_media_comments(ig_id: str, seen: set, inbox_path: Path,
                        audit_log: Path, triage_config: dict) -> int:
    """Poll recent media for new comments."""
    new_count = 0
    try:
        media_data = graph_get(f"{ig_id}/media", {
            "fields": "id,timestamp,media_url,comments{id,text,timestamp,username}",
            "limit": 10
        })
    except Exception:
        return 0

    for media in media_data.get("data", []):
        media_url = media.get("media_url", "")
        for comment in media.get("comments", {}).get("data", []):
            cid = comment["id"]
            if cid in seen:
                continue

            username = comment.get("username", "unknown")
            text = comment.get("text", "")
            timestamp = comment.get("timestamp", "")
            priority, confidence = assess_ig_priority(text, "comment", triage_config)

            content = build_task_file(cid, "comment", username, text, timestamp,
                                      priority, confidence, media_url)
            safe_name = sanitize_filename(f"[{priority}]_ig_comment_{username}")
            task_file = inbox_path / f"{safe_name}.md"
            if task_file.exists():
                h = hashlib.md5(cid.encode()).hexdigest()[:6]
                task_file = inbox_path / f"{safe_name}_{h}.md"

            task_file.write_text(content, encoding="utf-8")
            seen.add(cid)
            new_count += 1
            append_audit(audit_log, cid, "comment", priority, f"created {task_file.name}")
            log.info("Inbox ← [%s] Instagram comment from @%s (confidence=%.2f)",
                     priority, username, confidence)

    return new_count


def poll_mentions(ig_id: str, seen: set, inbox_path: Path,
                  audit_log: Path, triage_config: dict) -> int:
    """Poll tagged mentions."""
    new_count = 0
    try:
        data = graph_get(f"{ig_id}/tags", {
            "fields": "id,timestamp,caption,username",
            "limit": 20
        })
    except Exception:
        return 0

    for mention in data.get("data", []):
        mid = mention["id"]
        if mid in seen:
            continue

        username = mention.get("username", "unknown")
        text = mention.get("caption", "")
        timestamp = mention.get("timestamp", "")
        priority, confidence = assess_ig_priority(text, "mention", triage_config)

        content = build_task_file(mid, "mention", username, text, timestamp, priority, confidence)
        safe_name = sanitize_filename(f"[{priority}]_ig_mention_{username}")
        task_file = inbox_path / f"{safe_name}.md"
        if task_file.exists():
            h = hashlib.md5(mid.encode()).hexdigest()[:6]
            task_file = inbox_path / f"{safe_name}_{h}.md"

        task_file.write_text(content, encoding="utf-8")
        seen.add(mid)
        new_count += 1
        append_audit(audit_log, mid, "mention", priority, f"created {task_file.name}")
        log.info("Inbox ← [%s] Instagram mention from @%s (confidence=%.2f)",
                 priority, username, confidence)

    return new_count


# ── Main poll ─────────────────────────────────────────────────────────────────

def poll_instagram(settings: dict):
    inbox_path = Path(settings["vault"]["inbox"])
    audit_log = Path(settings["vault"]["audit_log"])
    triage_config = settings.get("triage", {})
    seen_file = Path(settings["vault"]["path"]) / ".seen_instagram.json"
    channel_cfg = settings["channels"]["instagram"]
    ig_id = channel_cfg.get("ig_user_id") or IG_USER_ID

    inbox_path.mkdir(parents=True, exist_ok=True)

    if not PAGE_TOKEN:
        log.error("FACEBOOK_PAGE_ACCESS_TOKEN not set. Skipping Instagram poll.")
        return 0

    if not ig_id:
        log.error("INSTAGRAM_USER_ID not set. Skipping Instagram poll.")
        return 0

    seen = load_seen_ids(seen_file)
    total = 0

    monitor = channel_cfg.get("monitor", ["media", "mentions"])
    if "media" in monitor or "comments" in monitor:
        total += poll_media_comments(ig_id, seen, inbox_path, audit_log, triage_config)
    if "mentions" in monitor:
        total += poll_mentions(ig_id, seen, inbox_path, audit_log, triage_config)

    save_seen_ids(seen_file, seen)
    log.info("Instagram poll complete: %d new item(s)", total)
    return total


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Instagram Watcher — Gold Tier")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.once:
        count = poll_instagram(settings)
        print(f"Done. {count} new item(s) added to Inbox.")
    else:
        interval = settings["channels"]["instagram"]["poll_interval_seconds"]
        print(f"Instagram watcher running (poll every {interval}s). Ctrl+C to stop.")
        while True:
            try:
                poll_instagram(settings)
            except Exception as e:
                log.error("Poll failed: %s", e)
            time.sleep(interval)
