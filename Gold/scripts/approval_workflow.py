"""
Approval Workflow — Gold Tier Digital FTE
Watches /Pending_Approval for items marked approved or rejected by the human.

How it works:
1. AI drafts an action file in /Pending_Approval (email, LinkedIn post, WhatsApp reply, social post).
2. Human reviews the file in Obsidian (or any text editor).
3. Human sets `approved: true` or `approved: false` in the frontmatter.
4. This watcher detects the change within 30 seconds and:
   - If approved  → routes to the correct MCP server and executes the action.
   - If rejected  → moves item back to /Needs_Action with a rejection note.
5. All actions are logged to audit_log.md.

Supported action_type values (from frontmatter):
  email_send         → send_email via email_server.py
  linkedin_post      → post_linkedin_update via linkedin_server.py
  social_post        → post_linkedin_update or social platform post
  linkedin_message   → send_linkedin_message via linkedin_server.py
  whatsapp_send      → send_whatsapp via whatsapp_server.py
  send_whatsapp_reply → send_whatsapp via whatsapp_server.py
  task_execute       → marks plan as ready, moves to Done
  generic            → logs and moves to Done
"""

import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

POLL_INTERVAL = 30  # seconds

_root = Path(__file__).resolve().parent.parent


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
    if val in ("false", "no", "0", ""):
        return None  # Not yet decided — skip
    return "rejected"


def extract_body(content: str) -> str:
    """Strip frontmatter and trailing approval sections from content."""
    body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
    # Remove approval instructions section
    body = re.sub(r"\n---\n## Approval.*$", "", body, flags=re.DOTALL).strip()
    body = re.sub(r"\n---\n\*.*$", "", body, flags=re.DOTALL).strip()
    return body


# ── MCP caller ────────────────────────────────────────────────────────────────

def call_mcp(server_file: str, tool_name: str, arguments: dict, timeout: int = 60) -> dict:
    """Call an MCP server tool via stdin JSON-RPC."""
    request = {
        "jsonrpc": "2.0", "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments}
    }
    server_path = _root / "mcp_servers" / server_file
    try:
        result = subprocess.run(
            [sys.executable, str(server_path), "--mcp"],
            input=json.dumps(request),
            capture_output=True, text=True, timeout=timeout,
            cwd=str(_root)
        )
        if result.returncode == 0 and result.stdout.strip():
            response = json.loads(result.stdout.strip())
            content = response.get("result", {}).get("content", [{}])
            text = content[0].get("text", "") if content else ""
            is_error = response.get("result", {}).get("isError", False)
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"success": not is_error, "output": text[:300]}
        return {"success": False, "error": result.stderr[:300]}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"MCP timeout ({timeout}s): {server_file}/{tool_name}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── Action routers ────────────────────────────────────────────────────────────

def route_approved(filepath: Path, meta: dict, settings: dict) -> dict:
    action_type = meta.get("action_type", "generic")
    log.info("Routing approved item: %s (type=%s)", filepath.name, action_type)

    if action_type == "email_send":
        return _handle_email_send(filepath, meta, settings)

    elif action_type in ("linkedin_post", "social_post") and meta.get("platform", "linkedin") == "linkedin":
        return _handle_linkedin_post(filepath, meta, settings)

    elif action_type == "social_post":
        # Non-LinkedIn social post — route through social_server.py
        return _handle_social_post(filepath, meta, settings)

    elif action_type == "linkedin_message":
        return _handle_linkedin_message(filepath, meta, settings)

    elif action_type in ("whatsapp_send", "send_whatsapp", "send_whatsapp_reply"):
        return _handle_whatsapp_send(filepath, meta, settings)

    elif action_type in ("task_execute", "plan"):
        return _handle_plan_approved(filepath, meta, settings)

    else:
        return _handle_generic_approved(filepath, meta, settings)


def _handle_email_send(filepath: Path, meta: dict, settings: dict) -> dict:
    """Send email via email_server.py MCP."""
    to_addr = meta.get("to", "")
    subject = meta.get("subject", "(no subject)")
    body = extract_body(filepath.read_text(encoding="utf-8"))

    # Strip the "## Email Draft" header line
    body = re.sub(r"^## Email Draft\n.*?\n---\n", "", body, flags=re.DOTALL).strip()

    if not to_addr:
        return {"success": False, "error": "No 'to' address in frontmatter"}

    result = call_mcp("email_server.py", "send_email",
                       {"to": to_addr, "subject": subject, "body": body})

    if result.get("success"):
        _move_to_done(filepath, settings, f"Email sent to {to_addr}")
        log.info("Email sent to %s — subject: %s", to_addr, subject)
    else:
        log.error("Email send failed: %s", result.get("error"))
    return result


def _handle_linkedin_post(filepath: Path, meta: dict, settings: dict) -> dict:
    """Post to LinkedIn via linkedin_server.py MCP."""
    content = filepath.read_text(encoding="utf-8")
    body = extract_body(content)
    # Strip markdown headers
    body = re.sub(r"^## LinkedIn Post Draft\n+", "", body).strip()

    result = call_mcp("linkedin_server.py", "post_linkedin_update",
                       {"content": body, "visibility": meta.get("visibility", "PUBLIC")},
                       timeout=90)

    if result.get("success"):
        _move_to_done(filepath, settings, "LinkedIn post published")
        log.info("LinkedIn post published.")
    else:
        log.error("LinkedIn post failed: %s", result.get("error"))
    return result


def _handle_social_post(filepath: Path, meta: dict, settings: dict) -> dict:
    """Post to social platform (Facebook/Instagram/Twitter) via social_server.py."""
    content = filepath.read_text(encoding="utf-8")
    body = extract_body(content)
    platform = meta.get("platform", "facebook")

    tool_map = {
        "facebook": "post_facebook",
        "instagram": "post_instagram",
        "twitter": "post_twitter",
    }
    tool = tool_map.get(platform.lower(), "post_facebook")

    result = call_mcp("social_server.py", tool, {"content": body}, timeout=60)

    if result.get("success"):
        _move_to_done(filepath, settings, f"Social post published on {platform}")
    else:
        log.error("Social post failed: %s", result.get("error"))
    return result


def _handle_linkedin_message(filepath: Path, meta: dict, settings: dict) -> dict:
    """Send LinkedIn DM via linkedin_server.py MCP."""
    recipient = meta.get("recipient", meta.get("to", meta.get("sender", "")))
    content = filepath.read_text(encoding="utf-8")
    body = extract_body(content)
    body = re.sub(r"^## (LinkedIn Message|Message Draft)\n+", "", body).strip()

    result = call_mcp("linkedin_server.py", "send_linkedin_message",
                       {"recipient_name": recipient, "message": body},
                       timeout=90)

    if result.get("success"):
        _move_to_done(filepath, settings, f"LinkedIn message sent to {recipient}")
    else:
        log.error("LinkedIn message failed: %s", result.get("error"))
    return result


def _handle_whatsapp_send(filepath: Path, meta: dict, settings: dict) -> dict:
    """Send WhatsApp message via whatsapp_server.py MCP."""
    to = meta.get("to", meta.get("sender", ""))
    content = filepath.read_text(encoding="utf-8")
    body = extract_body(content)
    body = re.sub(r"^## WhatsApp.*?\n+", "", body).strip()

    if not to:
        return {"success": False, "error": "No 'to' phone number in frontmatter"}

    result = call_mcp("whatsapp_server.py", "send_whatsapp",
                       {"to": to, "message": body})

    if result.get("success"):
        _move_to_done(filepath, settings, f"WhatsApp sent to {to}")
        log.info("WhatsApp sent to %s", to)
    else:
        log.error("WhatsApp send failed: %s", result.get("error"))
    return result


def _handle_plan_approved(filepath: Path, meta: dict, settings: dict) -> dict:
    """Mark a plan as approved."""
    content = filepath.read_text(encoding="utf-8")
    updated = content.replace("status: pending_approval", "status: approved")
    filepath.write_text(updated, encoding="utf-8")
    _move_to_done(filepath, settings, "Plan approved and ready for execution.")
    return {"success": True, "action": "plan_approved"}


def _handle_generic_approved(filepath: Path, meta: dict, settings: dict) -> dict:
    _move_to_done(filepath, settings, "Human-approved action completed.")
    return {"success": True, "action": "generic_approved"}


def route_rejected(filepath: Path, meta: dict, settings: dict):
    """Move rejected item back to /Needs_Action with a rejection note."""
    needs_action_path = Path(settings["vault"]["needs_action"])
    needs_action_path.mkdir(parents=True, exist_ok=True)

    content = filepath.read_text(encoding="utf-8")
    rejection_note = (
        f"\n\n---\n"
        f"**Rejected:** {datetime.now(timezone.utc).isoformat()}\n"
        f"**Reason:** Human rejected this draft. Add a note and revise, or delete.\n"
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
    if filepath.exists():
        filepath.unlink()


# ── Audit ─────────────────────────────────────────────────────────────────────

def append_audit(audit_log: Path, filepath: Path, decision: str, action_type: str, result: dict):
    outcome = "SUCCESS" if result.get("success") else "FAILURE"
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: approval_workflow\n"
        f"  Item: {filepath.name}\n"
        f"  Decision: {decision}\n"
        f"  Action type: {action_type}\n"
        f"  Outcome: {outcome}\n"
        f"  Human approval required: was pending, now resolved\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Main loop ─────────────────────────────────────────────────────────────────

def run_approval_watcher(settings: dict):
    pending_path = Path(settings["vault"]["pending_approval"])
    audit_log = Path(settings["vault"]["audit_log"])
    pending_path.mkdir(parents=True, exist_ok=True)

    log.info("Gold Approval Workflow running on: %s", pending_path.resolve())

    while True:
        for item_file in list(pending_path.glob("*.md")):
            try:
                decision = get_approval_status(item_file)
                if decision is None:
                    continue  # Not yet decided by human

                content = item_file.read_text(encoding="utf-8")
                meta = parse_frontmatter(content)
                action_type = meta.get("action_type", "generic")

                if decision == "approved":
                    result = route_approved(item_file, meta, settings)
                    append_audit(audit_log, item_file, "approved", action_type, result)
                elif decision == "rejected":
                    route_rejected(item_file, meta, settings)
                    append_audit(audit_log, item_file, "rejected", action_type, {"success": True})

            except Exception as e:
                log.error("Error processing %s: %s", item_file.name, e)

        time.sleep(POLL_INTERVAL)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Approval Workflow — Gold Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())
    run_approval_watcher(settings)
