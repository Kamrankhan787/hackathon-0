"""
Gmail Watcher — Silver Tier Digital FTE
Polls Gmail for new messages, creates task items in /Inbox.
"""

import os
import json
import base64
import hashlib
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

load_dotenv()

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

log = logging.getLogger(__name__)


# ── Auth ──────────────────────────────────────────────────────────────────────

def get_gmail_service():
    creds_path = os.getenv("GMAIL_CREDENTIALS_PATH", "./config/gmail_credentials.json")
    token_path = os.getenv("GMAIL_TOKEN_PATH", "./config/gmail_token.json")

    creds: Optional[Credentials] = None
    if Path(token_path).exists():
        creds = Credentials.from_authorized_user_file(token_path, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
            creds = flow.run_local_server(port=0)
        Path(token_path).write_text(creds.to_json())

    return build("gmail", "v1", credentials=creds)


# ── Deduplication ─────────────────────────────────────────────────────────────

def load_seen_ids(seen_file: Path) -> set:
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen_ids(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


# ── Email parsing ─────────────────────────────────────────────────────────────

def extract_header(headers: list, name: str) -> str:
    for h in headers:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def decode_body(payload: dict) -> str:
    """Extract plain-text body from a Gmail message payload."""
    if payload.get("mimeType") == "text/plain":
        data = payload.get("body", {}).get("data", "")
        if data:
            return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

    for part in payload.get("parts", []):
        result = decode_body(part)
        if result:
            return result
    return ""


def assess_priority(subject: str, sender: str, body: str, triage_config: dict) -> tuple[str, float]:
    """
    Returns (priority_label, confidence_score).
    priority_label: URGENT | HIGH | MEDIUM | LOW
    confidence_score: 0.0 – 1.0
    """
    subject_lower = subject.lower()
    body_lower = body.lower()[:500]

    urgent_kws = [k.lower() for k in triage_config.get("urgent_keywords", [])]
    finance_kws = [k.lower() for k in triage_config.get("finance_keywords", [])]
    calendar_kws = [k.lower() for k in triage_config.get("calendar_keywords", [])]
    spam_domains = triage_config.get("spam_domains", [])

    # Spam / newsletter
    sender_domain = sender.split("@")[-1].rstrip(">").lower() if "@" in sender else ""
    if any(d in sender_domain for d in spam_domains):
        return "LOW", 0.95
    if any(k in subject_lower for k in ["unsubscribe", "newsletter", "noreply", "no-reply"]):
        return "LOW", 0.90

    # Urgent
    if any(k in subject_lower or k in body_lower for k in urgent_kws):
        return "URGENT", 0.92

    # Finance
    if any(k in subject_lower for k in finance_kws):
        return "HIGH", 0.88

    # Calendar
    if any(k in subject_lower for k in calendar_kws):
        return "MEDIUM", 0.85

    # FYI / informational
    if subject_lower.startswith("fyi") or "for your information" in subject_lower:
        return "LOW", 0.88

    return "MEDIUM", 0.70


def build_task_file(msg_id: str, sender: str, subject: str, date_str: str,
                    body: str, priority: str, confidence: float, channel_tag: str) -> str:
    """Returns the markdown content for a task file."""
    snippet = body.strip()[:400].replace("\n", " ")
    created = datetime.now(timezone.utc).isoformat()
    safe_subject = subject[:80]

    return f"""---
id: {msg_id}
source: gmail
channel: {channel_tag}
sender: {sender}
subject: {safe_subject}
priority: {priority}
confidence: {confidence:.2f}
status: inbox
created: {created}
tags: [email, {priority.lower()}]
---

## Summary

**From:** {sender}
**Date:** {date_str}
**Subject:** {subject}

{snippet}{"..." if len(body) > 400 else ""}

## Suggested Action

{"Reply required — marked URGENT, address within 1 hour." if priority == "URGENT"
 else "Reply or action required." if priority == "HIGH"
 else "Review when convenient." if priority == "MEDIUM"
 else "Low priority — archive if not needed."}
"""


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


# ── Audit log ─────────────────────────────────────────────────────────────────

def append_audit(audit_log: Path, msg_id: str, subject: str, priority: str, result: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: gmail_intake\n"
        f"  Item: {subject[:60]}\n"
        f"  Message-ID: {msg_id}\n"
        f"  Priority assigned: {priority}\n"
        f"  Result: {result}\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Main poll ─────────────────────────────────────────────────────────────────

def poll_gmail(settings: dict):
    inbox_path = Path(settings["vault"]["inbox"])
    audit_log = Path(settings["vault"]["audit_log"])
    triage_config = settings.get("triage", {})
    seen_file = Path(settings["vault"]["path"]) / ".seen_gmail.json"
    max_results = settings["channels"]["gmail"].get("max_results_per_poll", 20)

    inbox_path.mkdir(parents=True, exist_ok=True)

    seen = load_seen_ids(seen_file)

    try:
        service = get_gmail_service()
        result = service.users().messages().list(
            userId="me",
            labelIds=["INBOX"],
            maxResults=max_results,
            q="is:unread"
        ).execute()
    except HttpError as e:
        log.error("Gmail API error: %s", e)
        raise

    messages = result.get("messages", [])
    new_count = 0

    for m in messages:
        msg_id = m["id"]
        if msg_id in seen:
            continue

        try:
            full = service.users().messages().get(
                userId="me", id=msg_id, format="full"
            ).execute()
        except HttpError as e:
            log.warning("Could not fetch message %s: %s", msg_id, e)
            continue

        headers = full["payload"].get("headers", [])
        sender = extract_header(headers, "From")
        subject = extract_header(headers, "Subject") or "(no subject)"
        date_str = extract_header(headers, "Date")
        body = decode_body(full["payload"])

        priority, confidence = assess_priority(subject, sender, body, triage_config)

        task_content = build_task_file(
            msg_id=msg_id,
            sender=sender,
            subject=subject,
            date_str=date_str,
            body=body,
            priority=priority,
            confidence=confidence,
            channel_tag="gmail"
        )

        safe_name = sanitize_filename(f"[{priority}]_gmail_{subject}")
        task_file = inbox_path / f"{safe_name}.md"

        # Avoid name collision
        if task_file.exists():
            h = hashlib.md5(msg_id.encode()).hexdigest()[:6]
            task_file = inbox_path / f"{safe_name}_{h}.md"

        task_file.write_text(task_content, encoding="utf-8")
        seen.add(msg_id)
        new_count += 1

        append_audit(audit_log, msg_id, subject, priority, f"created {task_file.name}")
        log.info("Inbox ← [%s] %s (confidence=%.2f)", priority, subject[:50], confidence)

    save_seen_ids(seen_file, seen)
    log.info("Gmail poll complete: %d new item(s)", new_count)
    return new_count


# ── CLI entrypoint ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import time

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Gmail Watcher — Silver Tier")
    parser.add_argument("--auth", action="store_true", help="Run OAuth flow and exit")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.auth:
        get_gmail_service()
        print("Auth complete. Token saved.")
    elif args.once:
        count = poll_gmail(settings)
        print(f"Done. {count} new item(s) added to Inbox.")
    else:
        interval = settings["channels"]["gmail"]["poll_interval_seconds"]
        print(f"Gmail watcher running (poll every {interval}s). Ctrl+C to stop.")
        while True:
            try:
                poll_gmail(settings)
            except Exception as e:
                log.error("Poll failed: %s", e)
            time.sleep(interval)
