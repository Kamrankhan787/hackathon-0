"""
Twitter/X Watcher — Gold Tier Digital FTE
Polls Twitter API v2 for mentions and DM conversations.
Creates YAML-frontmatter .md tasks in /Inbox.

Requires:
  TWITTER_BEARER_TOKEN in .env       (read-only — mentions)
  TWITTER_API_KEY in .env
  TWITTER_API_SECRET in .env
  TWITTER_ACCESS_TOKEN in .env       (OAuth 1.0a — DM read)
  TWITTER_ACCESS_TOKEN_SECRET in .env
  TWITTER_USER_ID in .env (or set in config/settings.json channels.twitter.user_id)
"""

import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import tweepy
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

BEARER_TOKEN = os.getenv("TWITTER_BEARER_TOKEN", "")
API_KEY = os.getenv("TWITTER_API_KEY", "")
API_SECRET = os.getenv("TWITTER_API_SECRET", "")
ACCESS_TOKEN = os.getenv("TWITTER_ACCESS_TOKEN", "")
ACCESS_TOKEN_SECRET = os.getenv("TWITTER_ACCESS_TOKEN_SECRET", "")
TWITTER_USER_ID = os.getenv("TWITTER_USER_ID", "")


# ── Tweepy clients ────────────────────────────────────────────────────────────

def get_v2_client() -> tweepy.Client:
    return tweepy.Client(
        bearer_token=BEARER_TOKEN,
        consumer_key=API_KEY,
        consumer_secret=API_SECRET,
        access_token=ACCESS_TOKEN,
        access_token_secret=ACCESS_TOKEN_SECRET,
        wait_on_rate_limit=True
    )


# ── Deduplication ─────────────────────────────────────────────────────────────

def load_seen_ids(seen_file: Path) -> set:
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen_ids(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


# ── Priority scoring ──────────────────────────────────────────────────────────

def assess_twitter_priority(text: str, source_type: str, triage_config: dict) -> tuple[str, float]:
    text_lower = text.lower()
    urgent_kws = [k.lower() for k in triage_config.get("urgent_keywords", [])]
    negative = ["complaint", "issue", "bad", "terrible", "scam", "fraud", "broken", "refund"]

    if source_type == "dm":
        return "HIGH", 0.88

    if any(k in text_lower for k in urgent_kws):
        return "URGENT", 0.91

    if any(k in text_lower for k in negative):
        return "HIGH", 0.87

    return "MEDIUM", 0.75


# ── Task file builder ─────────────────────────────────────────────────────────

def build_task_file(tweet_id: str, source_type: str, username: str, text: str,
                    created_at: str, priority: str, confidence: float) -> str:
    snippet = text.strip()[:400].replace("\n", " ")
    now = datetime.now(timezone.utc).isoformat()

    return f"""---
id: {tweet_id}
source: twitter
channel: twitter_{source_type}
sender: @{username}
text_preview: {text[:60]}
priority: {priority}
confidence: {confidence:.2f}
status: inbox
created: {now}
original_time: {created_at}
tags: [twitter, social, {source_type}, {priority.lower()}]
---

## Twitter {source_type.title()}

**From:** @{username}
**Time:** {created_at}
**Type:** {source_type}
**Tweet ID:** {tweet_id}

{snippet}{"..." if len(text) > 400 else ""}

## Suggested Action

{"Reply required — marked URGENT." if priority == "URGENT"
 else "Draft a reply — HIGH priority." if priority == "HIGH"
 else "Monitor — reply when convenient." if priority == "MEDIUM"
 else "Low priority — archive if not actionable."}
"""


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


# ── Audit log ─────────────────────────────────────────────────────────────────

def append_audit(audit_log: Path, tweet_id: str, source_type: str, priority: str, result: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: twitter_intake\n"
        f"  Tweet ID: {tweet_id}\n"
        f"  Type: {source_type}\n"
        f"  Priority assigned: {priority}\n"
        f"  Result: {result}\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Poll functions ────────────────────────────────────────────────────────────

def poll_mentions(user_id: str, client: tweepy.Client, seen: set,
                  inbox_path: Path, audit_log: Path, triage_config: dict,
                  since_id: str = None) -> tuple[int, str]:
    """Poll mentions timeline. Returns (new_count, latest_tweet_id)."""
    new_count = 0
    latest_id = since_id

    try:
        kwargs = {
            "id": user_id,
            "tweet_fields": ["created_at", "author_id", "text"],
            "expansions": ["author_id"],
            "user_fields": ["username"],
            "max_results": 20
        }
        if since_id:
            kwargs["since_id"] = since_id

        response = client.get_users_mentions(**kwargs)
    except tweepy.TweepyException as e:
        log.error("Twitter mentions API error: %s", e)
        return 0, since_id

    if not response.data:
        return 0, since_id

    users = {u.id: u.username for u in (response.includes.get("users", []) or [])}

    for tweet in response.data:
        tid = str(tweet.id)
        if tid in seen:
            continue

        username = users.get(tweet.author_id, "unknown")
        text = tweet.text
        created_at = str(tweet.created_at) if tweet.created_at else ""
        priority, confidence = assess_twitter_priority(text, "mention", triage_config)

        content = build_task_file(tid, "mention", username, text, created_at, priority, confidence)
        safe_name = sanitize_filename(f"[{priority}]_tw_mention_{username}")
        task_file = inbox_path / f"{safe_name}.md"
        if task_file.exists():
            h = hashlib.md5(tid.encode()).hexdigest()[:6]
            task_file = inbox_path / f"{safe_name}_{h}.md"

        task_file.write_text(content, encoding="utf-8")
        seen.add(tid)
        new_count += 1

        # Track latest tweet id for next poll
        if latest_id is None or int(tid) > int(latest_id):
            latest_id = tid

        append_audit(audit_log, tid, "mention", priority, f"created {task_file.name}")
        log.info("Inbox ← [%s] Twitter mention from @%s (confidence=%.2f)",
                 priority, username, confidence)

    return new_count, latest_id


def poll_dms(user_id: str, client: tweepy.Client, seen: set,
             inbox_path: Path, audit_log: Path, triage_config: dict) -> int:
    """Poll DM conversations for new messages."""
    new_count = 0
    try:
        response = client.get_direct_message_events(
            dm_conversation_id=None,
            max_results=20,
            dm_event_fields=["id", "text", "created_at", "sender_id"],
            expansions=["sender_id"],
            user_fields=["username"]
        )
    except tweepy.TweepyException as e:
        log.warning("Twitter DM API error (may need elevated access): %s", e)
        return 0

    if not response.data:
        return 0

    users = {u.id: u.username for u in (response.includes.get("users", []) or [])}

    for event in response.data:
        eid = str(event.id)
        if eid in seen:
            continue

        username = users.get(event.sender_id, "unknown")
        text = getattr(event, "text", "")
        created_at = str(getattr(event, "created_at", ""))
        priority, confidence = assess_twitter_priority(text, "dm", triage_config)

        content = build_task_file(eid, "dm", username, text, created_at, priority, confidence)
        safe_name = sanitize_filename(f"[{priority}]_tw_dm_{username}")
        task_file = inbox_path / f"{safe_name}.md"
        if task_file.exists():
            h = hashlib.md5(eid.encode()).hexdigest()[:6]
            task_file = inbox_path / f"{safe_name}_{h}.md"

        task_file.write_text(content, encoding="utf-8")
        seen.add(eid)
        new_count += 1
        append_audit(audit_log, eid, "dm", priority, f"created {task_file.name}")
        log.info("Inbox ← [%s] Twitter DM from @%s (confidence=%.2f)",
                 priority, username, confidence)

    return new_count


# ── Main poll ─────────────────────────────────────────────────────────────────

def poll_twitter(settings: dict):
    inbox_path = Path(settings["vault"]["inbox"])
    audit_log = Path(settings["vault"]["audit_log"])
    triage_config = settings.get("triage", {})
    vault_path = Path(settings["vault"]["path"])
    seen_file = vault_path / ".seen_twitter.json"
    since_id_file = vault_path / ".twitter_since_id.json"
    channel_cfg = settings["channels"]["twitter"]
    user_id = channel_cfg.get("user_id") or TWITTER_USER_ID

    inbox_path.mkdir(parents=True, exist_ok=True)

    if not BEARER_TOKEN:
        log.error("TWITTER_BEARER_TOKEN not set. Skipping Twitter poll.")
        return 0

    if not user_id:
        log.error("TWITTER_USER_ID not set. Skipping Twitter poll.")
        return 0

    seen = load_seen_ids(seen_file)
    since_id = json.loads(since_id_file.read_text()) if since_id_file.exists() else None

    client = get_v2_client()
    total = 0
    new_since_id = since_id

    monitor = channel_cfg.get("monitor", ["mentions"])
    if "mentions" in monitor:
        count, new_since_id = poll_mentions(user_id, client, seen, inbox_path,
                                            audit_log, triage_config, since_id)
        total += count

    if "dm_conversations" in monitor:
        total += poll_dms(user_id, client, seen, inbox_path, audit_log, triage_config)

    save_seen_ids(seen_file, seen)
    if new_since_id:
        since_id_file.write_text(json.dumps(new_since_id))

    log.info("Twitter poll complete: %d new item(s)", total)
    return total


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Twitter Watcher — Gold Tier")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.once:
        count = poll_twitter(settings)
        print(f"Done. {count} new item(s) added to Inbox.")
    else:
        interval = settings["channels"]["twitter"]["poll_interval_seconds"]
        print(f"Twitter watcher running (poll every {interval}s). Ctrl+C to stop.")
        while True:
            try:
                poll_twitter(settings)
            except Exception as e:
                log.error("Poll failed: %s", e)
            time.sleep(interval)
