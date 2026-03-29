"""
Approval Workflow — Silver Tier Digital FTE
Watches /Pending_Approval for items that have been marked approved or rejected.

How it works:
1. AI drafts an action file in /Pending_Approval (e.g., a response draft, plan, LinkedIn post).
2. Human reviews the file in Obsidian.
3. Human sets `approved: true` or `approved: false` in the frontmatter.
4. This watcher detects the change and:
   - If approved: routes the item to the appropriate MCP server or action.
   - If rejected: moves item back to /Needs_Action with rejection note.
5. All actions logged to audit_log.md.

Supported action types (detected from frontmatter `action_type`):
  - email_send   → calls email MCP server
  - linkedin_post → calls linkedin MCP server
  - linkedin_message → calls linkedin MCP server
  - task_execute  → marks plan steps as ready
  - generic       → logs as human-approved, moves to /Done
"""

import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

POLL_INTERVAL = 30  # seconds


# ── Frontmatter parsing ───────────────────────────────────────────────────────

def parse_frontmatter(content: str) -> dict:
    meta = {}
    match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
    if match:
        for line in match.group(1).splitlines():
            if ":" in line:
                key, _, val = line.partition(":")
                meta[key.strip()] = val.strip()
    return meta


def get_approval_status(filepath: Path) -> str | None:
    """Returns 'approved', 'rejected', or None if not yet decided."""
    content = filepath.read_text(encoding="utf-8")
    meta = parse_frontmatter(content)
    val = meta.get("approved", "").lower()
    if val in ("true", "yes", "1"):
        return "approved"
    if val in ("false", "no", "0"):
        return "rejected"
    return None


# ── Action routers ────────────────────────────────────────────────────────────

def route_approved(filepath: Path, meta: dict, settings: dict):
    action_type = meta.get("action_type", "generic")
    log.info("Routing approved item: %s (type=%s)", filepath.name, action_type)

    if action_type == "email_send":
        _handle_email_send(filepath, meta, settings)
    elif action_type == "linkedin_post":
        _handle_linkedin_post(filepath, meta, settings)
    elif action_type == "linkedin_message":
        _handle_linkedin_message(filepath, meta, settings)
    elif action_type == "whatsapp_send":
        _handle_whatsapp_send(filepath, meta, settings)
    elif action_type in ("task_execute", "plan"):
        _handle_plan_approved(filepath, meta, settings)
    else:
        _handle_generic_approved(filepath, meta, settings)


def _handle_email_send(filepath: Path, meta: dict, settings: dict):
    """Forward to email MCP server for sending."""
    # Import here to avoid circular dependency with MCP server
    import subprocess
    import sys

    to_addr = meta.get("to", "")
    subject = meta.get("subject", "(no subject)")
    content = filepath.read_text(encoding="utf-8")
    # Strip frontmatter to get body
    body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
    # Strip approval/metadata sections
    body = re.sub(r"\n---\n.*$", "", body, flags=re.DOTALL).strip()

    payload = json.dumps({"to": to_addr, "subject": subject, "body": body})

    try:
        result = subprocess.run(
            [sys.executable, "./mcp_servers/email_server.py", "--send", payload],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0:
            _move_to_done(filepath, settings, "Email sent via MCP server.")
            log.info("Email sent to %s", to_addr)
        else:
            log.error("Email send failed: %s", result.stderr)
    except Exception as e:
        log.error("Email send error: %s", e)


def _handle_linkedin_post(filepath: Path, meta: dict, settings: dict):
    """Forward to LinkedIn MCP server for posting."""
    import subprocess
    import sys

    content = filepath.read_text(encoding="utf-8")
    post_body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
    post_body = re.sub(r"\n---\n.*$", "", post_body, flags=re.DOTALL).strip()

    payload = json.dumps({"post_text": post_body})

    try:
        result = subprocess.run(
            [sys.executable, "./mcp_servers/linkedin_server.py", "--post", payload],
            capture_output=True, text=True, timeout=60
        )
        if result.returncode == 0:
            _move_to_done(filepath, settings, "LinkedIn post published via MCP server.")
            log.info("LinkedIn post published.")
        else:
            log.error("LinkedIn post failed: %s", result.stderr)
    except Exception as e:
        log.error("LinkedIn post error: %s", e)


def _handle_linkedin_message(filepath: Path, meta: dict, settings: dict):
    """Forward to LinkedIn MCP server to send a message."""
    import subprocess
    import sys

    recipient = meta.get("recipient", "")
    content = filepath.read_text(encoding="utf-8")
    msg_body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
    msg_body = re.sub(r"\n---\n.*$", "", msg_body, flags=re.DOTALL).strip()

    payload = json.dumps({"recipient": recipient, "message": msg_body})

    try:
        result = subprocess.run(
            [sys.executable, "./mcp_servers/linkedin_server.py", "--message", payload],
            capture_output=True, text=True, timeout=60
        )
        if result.returncode == 0:
            _move_to_done(filepath, settings, "LinkedIn message sent via MCP server.")
        else:
            log.error("LinkedIn message failed: %s", result.stderr)
    except Exception as e:
        log.error("LinkedIn message error: %s", e)


def _handle_whatsapp_send(filepath: Path, meta: dict, settings: dict):
    """Sends a WhatsApp reply via Twilio."""
    import os
    from twilio.rest import Client

    to = meta.get("to", "")
    content = filepath.read_text(encoding="utf-8")
    body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
    body = re.sub(r"\n---\n.*$", "", body, flags=re.DOTALL).strip()

    client = Client(os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN"))
    try:
        msg = client.messages.create(
            from_=os.getenv("TWILIO_WHATSAPP_FROM"),
            body=body,
            to=to
        )
        _move_to_done(filepath, settings, f"WhatsApp sent: {msg.sid}")
        log.info("WhatsApp sent to %s (sid=%s)", to, msg.sid)
    except Exception as e:
        log.error("WhatsApp send error: %s", e)


def _handle_plan_approved(filepath: Path, meta: dict, settings: dict):
    """Mark a plan as approved and ready for execution."""
    content = filepath.read_text(encoding="utf-8")
    updated = content.replace("status: pending_approval", "status: approved")
    filepath.write_text(updated, encoding="utf-8")
    log.info("Plan approved: %s", filepath.name)
    _move_to_done(filepath, settings, "Plan approved and ready for execution.")


def _handle_generic_approved(filepath: Path, meta: dict, settings: dict):
    _move_to_done(filepath, settings, "Human-approved action completed.")


def route_rejected(filepath: Path, meta: dict, settings: dict):
    """Move rejected item back to /Needs_Action with a rejection note."""
    needs_action_path = Path(settings["vault"]["needs_action"])
    needs_action_path.mkdir(parents=True, exist_ok=True)

    content = filepath.read_text(encoding="utf-8")
    rejection_note = (
        f"\n\n---\n"
        f"**Rejected:** {datetime.now(timezone.utc).isoformat()}\n"
        f"**Reason:** Human rejected this draft. Please revise and resubmit.\n"
    )
    updated_content = content + rejection_note
    dest = needs_action_path / filepath.name
    dest.write_text(updated_content, encoding="utf-8")
    filepath.unlink()
    log.info("Rejected item moved back to Needs_Action: %s", filepath.name)


# ── Move to Done ──────────────────────────────────────────────────────────────

def _move_to_done(filepath: Path, settings: dict, note: str):
    done_path = Path(settings["vault"]["done"])
    done_path.mkdir(parents=True, exist_ok=True)
    content = filepath.read_text(encoding="utf-8")
    content += f"\n\n---\n_Completed: {datetime.now(timezone.utc).isoformat()} — {note}_\n"
    dest = done_path / filepath.name
    dest.write_text(content, encoding="utf-8")
    filepath.unlink()


# ── Audit ─────────────────────────────────────────────────────────────────────

def append_audit(audit_log: Path, filepath: Path, decision: str, action_type: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: approval_workflow\n"
        f"  Item: {filepath.name}\n"
        f"  Decision: {decision}\n"
        f"  Action type: {action_type}\n"
        f"  Human approval required: was pending, now resolved\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Main loop ─────────────────────────────────────────────────────────────────

def run_approval_watcher(settings: dict):
    pending_path = Path(settings["vault"]["pending_approval"])
    audit_log = Path(settings["vault"]["audit_log"])
    pending_path.mkdir(parents=True, exist_ok=True)

    log.info("Approval watcher running on: %s", pending_path.resolve())

    while True:
        for item_file in pending_path.glob("*.md"):
            try:
                decision = get_approval_status(item_file)
                if decision is None:
                    continue  # Not yet decided

                content = item_file.read_text(encoding="utf-8")
                meta = parse_frontmatter(content)
                action_type = meta.get("action_type", "generic")

                if decision == "approved":
                    route_approved(item_file, meta, settings)
                    append_audit(audit_log, item_file, "approved", action_type)
                elif decision == "rejected":
                    route_rejected(item_file, meta, settings)
                    append_audit(audit_log, item_file, "rejected", action_type)

            except Exception as e:
                log.error("Error processing %s: %s", item_file.name, e)

        time.sleep(POLL_INTERVAL)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Approval Workflow — Silver Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())
    run_approval_watcher(settings)
