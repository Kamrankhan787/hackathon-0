"""
cloud_gmail_watcher.py — Gmail watcher adapted for Platinum cloud agent.
Writes to /Inbox/email/, classifies tasks, triggers vault sync after each batch.
"""
import os
import json
import pickle
import base64
import argparse
from pathlib import Path
from datetime import datetime

try:
    from googleapiclient.discovery import build
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    GMAIL_AVAILABLE = True
except ImportError:
    GMAIL_AVAILABLE = False


SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']


def load_settings(settings_path: str) -> dict:
    with open(settings_path) as f:
        return json.load(f)


def load_seen(vault_path: str) -> set:
    seen_file = Path(vault_path) / ".seen_emails.json"
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen(vault_path: str, seen: set):
    seen_file = Path(vault_path) / ".seen_emails.json"
    seen_file.write_text(json.dumps(list(seen)))


def get_gmail_service(token_path: str, credentials_path: str):
    if not GMAIL_AVAILABLE:
        raise ImportError("google-api-python-client not installed")
    creds = None
    token_file = Path(token_path)
    if token_file.exists():
        with open(token_file, 'rb') as f:
            creds = pickle.load(f)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(credentials_path, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_file, 'wb') as f:
            pickle.dump(creds, f)
    return build('gmail', 'v1', credentials=creds)


def parse_email_headers(headers: list) -> dict:
    result = {}
    for h in headers:
        name = h.get('name', '').lower()
        if name in ('from', 'to', 'subject', 'date'):
            result[name] = h.get('value', '')
    return result


def write_email_task(email_data: dict, inbox_email_path: str) -> str:
    """Write email to vault /Inbox/email/ as markdown task."""
    inbox = Path(inbox_email_path)
    inbox.mkdir(parents=True, exist_ok=True)

    msg_id = email_data.get('id', 'unknown')
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"email_{ts}_{msg_id[:8]}.md"
    filepath = inbox / filename

    subject = email_data.get('subject', 'No Subject')
    sender = email_data.get('from', 'Unknown')
    body = email_data.get('body', '')[:2000]

    content = f"""---
title: "{subject}"
from: "{sender}"
subject: "{subject}"
date: "{email_data.get('date', ts)}"
message_id: "{msg_id}"
task_type: email_triage
domain: email
agent: cloud
target_agent: cloud
approved: false
confidence: 0.9
created: "{datetime.now().isoformat()}"
---

# Email: {subject}

**From:** {sender}
**Date:** {email_data.get('date', ts)}

## Content

{body}

## Required Action

Triage this email and draft an appropriate response if needed.
"""
    filepath.write_text(content, encoding='utf-8')
    return str(filepath)


def poll_gmail(settings: dict, max_results: int = 20) -> list[str]:
    """Poll Gmail for new emails. Returns list of written task file paths."""
    vault = settings.get('vault_path', 'vault')
    inbox_email = settings.get('vault_folders', {}).get('inbox', {}).get('email', 'vault/Inbox/email')
    token_path = settings.get('channels', {}).get('email', {}).get('token_path', 'config/tokens/gmail_token.pickle')
    creds_path = settings.get('channels', {}).get('email', {}).get('credentials_path', 'config/tokens/gmail_credentials.json')

    seen = load_seen(vault)
    written = []

    if not GMAIL_AVAILABLE:
        print("[GMAIL] google-api-python-client not installed — demo mode")
        return []

    try:
        service = get_gmail_service(token_path, creds_path)
        results = service.users().messages().list(
            userId='me', labelIds=['INBOX'], maxResults=max_results,
            q='is:unread'
        ).execute()
        messages = results.get('messages', [])

        for msg_ref in messages:
            msg_id = msg_ref['id']
            if msg_id in seen:
                continue

            msg = service.users().messages().get(
                userId='me', id=msg_id, format='full'
            ).execute()

            headers = parse_email_headers(msg.get('payload', {}).get('headers', []))
            body = _extract_body(msg)

            email_data = {
                'id': msg_id,
                'from': headers.get('from', ''),
                'to': headers.get('to', ''),
                'subject': headers.get('subject', 'No Subject'),
                'date': headers.get('date', ''),
                'body': body,
            }

            task_path = write_email_task(email_data, inbox_email)
            written.append(task_path)
            seen.add(msg_id)
            print(f"[GMAIL] New email: {headers.get('subject', 'No Subject')} -> {task_path}")

        save_seen(vault, seen)

    except Exception as e:
        print(f"[GMAIL] Error polling: {e}")

    return written


def _extract_body(msg: dict) -> str:
    """Extract plain text body from Gmail message."""
    payload = msg.get('payload', {})
    if 'parts' in payload:
        for part in payload['parts']:
            if part.get('mimeType') == 'text/plain':
                data = part.get('body', {}).get('data', '')
                if data:
                    return base64.urlsafe_b64decode(data).decode('utf-8', errors='replace')
    else:
        data = payload.get('body', {}).get('data', '')
        if data:
            return base64.urlsafe_b64decode(data).decode('utf-8', errors='replace')
    return ""


def run_watcher(settings_path: str):
    """Main watcher loop."""
    settings = load_settings(settings_path)
    interval = settings.get('channels', {}).get('email', {}).get('poll_interval', 60)

    print(f"[GMAIL] Cloud Gmail watcher started (interval: {interval}s)")

    import time
    while True:
        try:
            written = poll_gmail(settings)
            if written:
                # Classify agent for each written task
                try:
                    import sys
                    sys.path.insert(0, str(Path(__file__).parent))
                    from cloud_local_delegator import classify_agent
                    for task_path in written:
                        task_dict = {'task_type': 'email_triage', 'domain': 'email'}
                        agent = classify_agent(task_dict)
                        print(f"[GMAIL] Classified {Path(task_path).name} -> agent: {agent}")
                except Exception as e:
                    print(f"[GMAIL] Classify error: {e}")

                # Trigger vault sync after batch
                try:
                    from vault_sync import sync_push, load_sync_config
                    sync_config = load_sync_config(settings_path)
                    vault_path = settings.get('vault_path', 'vault')
                    ok, msg = sync_push(vault_path, f"cloud_gmail: {len(written)} new emails", "cloud", sync_config)
                    print(f"[GMAIL] Vault sync: {'OK' if ok else 'FAIL'} -- {msg}")
                except Exception as e:
                    print(f"[GMAIL] Vault sync error: {e}")
        except Exception as e:
            print(f"[GMAIL] Watcher error: {e}")
        time.sleep(interval)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cloud Gmail Watcher")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    args = parser.parse_args()

    if args.once:
        settings = load_settings(args.settings)
        written = poll_gmail(settings)
        print(f"Wrote {len(written)} email tasks")
    else:
        run_watcher(args.settings)
