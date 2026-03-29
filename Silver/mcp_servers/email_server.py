"""
Email MCP Server — Silver Tier Digital FTE
Exposes email actions as MCP tools that Claude Code can call.

Tools provided:
  - send_email(to, subject, body)       → sends via Gmail SMTP
  - draft_email(to, subject, body)      → saves to /Pending_Approval for approval
  - archive_email(message_id)           → labels email as archived in Gmail
  - list_pending_drafts()               → returns drafts awaiting approval

MCP transport: stdio (JSON-RPC 2.0)

Run directly for CLI send:
  python email_server.py --send '{"to": "x@y.com", "subject": "Hi", "body": "Hello"}'

Or register in CLAUDE.md as an MCP server for Claude Code.

Setup:
  pip install anthropic mcp python-dotenv
  Enable Gmail API + generate App Password for SMTP.
  Set in .env: SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, FROM_NAME
"""

import json
import logging
import os
import smtplib
import sys
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

# ── SMTP config ───────────────────────────────────────────────────────────────
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
FROM_NAME = os.getenv("FROM_NAME", "Digital FTE")
FROM_ADDRESS = SMTP_USER

_root = Path(__file__).resolve().parent.parent


# ── Core actions ──────────────────────────────────────────────────────────────

def send_email(to: str, subject: str, body: str) -> dict:
    """Send an email via SMTP."""
    if not SMTP_USER or not SMTP_PASSWORD:
        return {"success": False, "error": "SMTP credentials not configured — set SMTP_USER and SMTP_PASSWORD in .env"}

    msg = MIMEMultipart("alternative")
    msg["From"] = f"{FROM_NAME} <{FROM_ADDRESS}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.sendmail(FROM_ADDRESS, to, msg.as_string())
        log.info("Email sent to %s — subject: %s", to, subject)
        return {
            "success": True,
            "to": to,
            "subject": subject,
            "sent_at": datetime.now(timezone.utc).isoformat()
        }
    except smtplib.SMTPException as e:
        log.error("SMTP error sending to %s: %s", to, e)
        return {"success": False, "error": str(e)}


def draft_email(to: str, subject: str, body: str,
                settings_path: str = "./config/settings.json") -> dict:
    """Save email as a draft in /Pending_Approval for human approval."""
    settings = json.loads(Path(settings_path).read_text())
    pending_path = Path(settings["vault"]["pending_approval"])
    pending_path.mkdir(parents=True, exist_ok=True)

    created = datetime.now(timezone.utc).isoformat()
    safe_subject = "".join(c if c.isalnum() or c in "-_" else "_" for c in subject)[:50]

    content = f"""---
action_type: email_send
to: {to}
subject: {subject}
created: {created}
approved: false
autonomous: false
status: pending_approval
tags: [draft, email, pending_approval]
---

## Email Draft

**To:** {to}
**Subject:** {subject}

---

{body}

---

## Approval Instructions

Review this email draft.

**To SEND:** Change `approved: false` → `approved: true` in the frontmatter above, then save.
**To REJECT:** Leave `approved: false` and add a note below. The item will return to Needs_Action.

The approval_workflow.py will detect your change within 30 seconds and send the email.
"""

    draft_file = pending_path / f"Draft_email_{safe_subject}_{created[:10]}.md"
    draft_file.write_text(content, encoding="utf-8")

    log.info("Email draft saved: %s", draft_file.name)
    return {
        "success": True,
        "draft_file": str(draft_file),
        "to": to,
        "subject": subject,
        "requires_approval": True,
        "message": "Draft saved to /Pending_Approval. Open it, review, set approved: true to send."
    }


def archive_email(message_id: str) -> dict:
    """Archive an email in Gmail by removing INBOX label."""
    try:
        from googleapiclient.discovery import build
        from google.oauth2.credentials import Credentials

        token_path = os.getenv("GMAIL_TOKEN_PATH", str(_root / "config" / "gmail_token.json"))
        creds = Credentials.from_authorized_user_file(token_path)
        service = build("gmail", "v1", credentials=creds)

        service.users().messages().modify(
            userId="me",
            id=message_id,
            body={"removeLabelIds": ["INBOX"]}
        ).execute()

        log.info("Email archived: %s", message_id)
        return {"success": True, "message_id": message_id}
    except Exception as e:
        log.error("Archive failed for %s: %s", message_id, e)
        return {"success": False, "error": str(e)}


def list_pending_drafts(settings_path: str = "./config/settings.json") -> dict:
    """Return list of email drafts awaiting approval."""
    import re
    settings = json.loads(Path(settings_path).read_text())
    pending_path = Path(settings["vault"]["pending_approval"])

    if not pending_path.exists():
        return {"drafts": [], "count": 0}

    drafts = []
    for f in pending_path.glob("*.md"):
        content = f.read_text(encoding="utf-8")
        if "action_type: email_send" not in content:
            continue
        match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
        meta = {}
        if match:
            for line in match.group(1).splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    meta[k.strip()] = v.strip()
        drafts.append({
            "file": f.name,
            "to": meta.get("to", ""),
            "subject": meta.get("subject", ""),
            "created": meta.get("created", ""),
            "approved": meta.get("approved", "false")
        })

    return {"drafts": drafts, "count": len(drafts)}


# ── MCP server (stdio JSON-RPC) ───────────────────────────────────────────────

TOOLS = [
    {
        "name": "send_email",
        "description": "Send an email immediately via SMTP. Only call after human approval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Recipient email address"},
                "subject": {"type": "string", "description": "Email subject line"},
                "body": {"type": "string", "description": "Email body (plain text)"}
            },
            "required": ["to", "subject", "body"]
        }
    },
    {
        "name": "draft_email",
        "description": "Save an email draft to /Pending_Approval for human review. Does NOT send.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Recipient email address"},
                "subject": {"type": "string", "description": "Email subject line"},
                "body": {"type": "string", "description": "Email body text"}
            },
            "required": ["to", "subject", "body"]
        }
    },
    {
        "name": "archive_email",
        "description": "Archive an email in Gmail (remove from INBOX).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "message_id": {"type": "string", "description": "Gmail message ID"}
            },
            "required": ["message_id"]
        }
    },
    {
        "name": "list_pending_drafts",
        "description": "List all email drafts currently awaiting human approval in /Pending_Approval.",
        "inputSchema": {"type": "object", "properties": {}}
    }
]


def handle_mcp_request(request: dict) -> dict:
    method = request.get("method", "")
    params = request.get("params", {})
    req_id = request.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "digital-fte-email-silver", "version": "1.0.0"}
            }
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        args = params.get("arguments", {})

        try:
            if tool_name == "send_email":
                result = send_email(args["to"], args["subject"], args["body"])
            elif tool_name == "draft_email":
                result = draft_email(args["to"], args["subject"], args["body"])
            elif tool_name == "archive_email":
                result = archive_email(args["message_id"])
            elif tool_name == "list_pending_drafts":
                result = list_pending_drafts()
            else:
                result = {"success": False, "error": f"Unknown tool: {tool_name}"}

            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                    "isError": not result.get("success", True)
                }
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {"content": [{"type": "text", "text": str(e)}], "isError": True}
            }

    return {
        "jsonrpc": "2.0", "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"}
    }


def run_mcp_server():
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = handle_mcp_request(request)
            print(json.dumps(response), flush=True)
        except json.JSONDecodeError as e:
            print(json.dumps({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": f"Parse error: {e}"}
            }), flush=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Email MCP Server — Silver Tier")
    parser.add_argument("--send", metavar="JSON", help='Send email: \'{"to":"...","subject":"...","body":"..."}\'')
    parser.add_argument("--draft", metavar="JSON", help="Save draft to Pending_Approval")
    parser.add_argument("--list-drafts", action="store_true", help="List pending email drafts")
    parser.add_argument("--mcp", action="store_true", help="Run as MCP server (stdin/stdout)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.mcp:
        run_mcp_server()
    elif args.send:
        data = json.loads(args.send)
        result = send_email(data["to"], data["subject"], data["body"])
        print(json.dumps(result, indent=2))
    elif args.draft:
        data = json.loads(args.draft)
        result = draft_email(data["to"], data["subject"], data["body"])
        print(json.dumps(result, indent=2))
    elif args.list_drafts:
        result = list_pending_drafts()
        print(json.dumps(result, indent=2))
    else:
        run_mcp_server()
