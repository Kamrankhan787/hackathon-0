"""
WhatsApp MCP Server — Gold Tier Digital FTE
Provides WhatsApp messaging tools via Twilio API.

Tools:
  send_whatsapp        — Send a WhatsApp message via Twilio
  draft_whatsapp_reply — Save reply draft to /Pending_Approval
  get_conversation_history — Load past WhatsApp messages from vault

Dual-mode: stdio MCP server + CLI for direct calls.

Usage (MCP):
  echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python whatsapp_server.py --mcp

Usage (CLI):
  python whatsapp_server.py --send --to "+1234567890" --message "Hello!"
  python whatsapp_server.py --draft --to "+1234567890" --message "Will follow up tomorrow."
"""

import json
import logging
import os
import sys
import hashlib
import argparse
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

_root = Path(__file__).resolve().parent.parent


# ── Twilio client ─────────────────────────────────────────────────────────────

def get_twilio_client():
    """Returns a Twilio Client instance."""
    from twilio.rest import Client
    account_sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    if not account_sid or not auth_token:
        raise ValueError("TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN must be set in .env")
    return Client(account_sid, auth_token)


def get_from_number() -> str:
    return os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")


def normalize_wa_number(to: str) -> str:
    """Ensure number is in whatsapp:+XXXXXXXXXXX format."""
    if not to.startswith("whatsapp:"):
        to = f"whatsapp:{to}" if to.startswith("+") else f"whatsapp:+{to}"
    return to


# ── Tool implementations ──────────────────────────────────────────────────────

def send_whatsapp(to: str, message: str) -> dict:
    """Send a WhatsApp message via Twilio."""
    try:
        client = get_twilio_client()
        to_wa = normalize_wa_number(to)
        from_wa = get_from_number()

        msg = client.messages.create(
            body=message,
            from_=from_wa,
            to=to_wa
        )
        return {
            "success": True,
            "action": "send_whatsapp",
            "to": to_wa,
            "sid": msg.sid,
            "status": msg.status,
            "preview": message[:80],
            "sent_at": datetime.now(timezone.utc).isoformat()
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def draft_whatsapp_reply(to: str, message: str,
                          settings_path: str = "./config/settings.json") -> dict:
    """Save a WhatsApp reply draft to /Pending_Approval — does NOT send."""
    try:
        settings = json.loads(Path(settings_path).read_text())
        pending_path = Path(settings["vault"]["pending_approval"])
        pending_path.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc)
        draft_id = hashlib.md5(f"{to}{message}{now.isoformat()}".encode()).hexdigest()[:10]
        filename = f"Draft_WhatsApp_{now.strftime('%Y-%m-%d')}_{draft_id}.md"

        content = f"""---
id: draft_wa_{draft_id}
action_type: send_whatsapp
channel: whatsapp
to: {to}
status: pending_approval
approved: false
autonomous: false
created: {now.isoformat()}
tags: [whatsapp, draft, pending_approval]
---

## WhatsApp Reply Draft

**To:** {to}
**Created:** {now.strftime("%Y-%m-%d %H:%M")} UTC

### Message

{message}

---
*Set `approved: true` to send via approval_workflow.py → whatsapp_server.py*
"""
        (pending_path / filename).write_text(content, encoding="utf-8")
        return {
            "success": True,
            "action": "draft_whatsapp_reply",
            "draft_file": str(pending_path / filename),
            "to": to,
            "preview": message[:80]
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_conversation_history(phone_number: str,
                              settings_path: str = "./config/settings.json") -> dict:
    """
    Load WhatsApp conversation history from vault by searching CRM and Done folders.
    Returns last 10 relevant task files.
    """
    try:
        settings = json.loads(Path(settings_path).read_text())
        phone_clean = phone_number.replace("whatsapp:", "").replace("+", "").strip()
        search_folders = [
            Path(settings["vault"]["done"]),
            Path(settings["vault"]["archive"]),
            Path(settings["vault"]["inbox"]),
        ]

        history = []
        for folder in search_folders:
            if not folder.exists():
                continue
            for md_file in sorted(folder.glob("*.md"), reverse=True)[:50]:
                content = md_file.read_text(encoding="utf-8")
                if phone_clean in content or "whatsapp" in content.lower():
                    history.append({
                        "file": md_file.name,
                        "modified": datetime.fromtimestamp(
                            md_file.stat().st_mtime, tz=timezone.utc
                        ).isoformat(),
                        "preview": content[:200]
                    })
                if len(history) >= 10:
                    break
            if len(history) >= 10:
                break

        return {
            "success": True,
            "phone": phone_number,
            "history_count": len(history),
            "history": history
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── MCP protocol ──────────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "send_whatsapp",
        "description": "Send a WhatsApp message via Twilio. Only call after guardrail checks pass.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Recipient phone number (e.g. +1234567890)"},
                "message": {"type": "string", "description": "Message text to send"}
            },
            "required": ["to", "message"]
        }
    },
    {
        "name": "draft_whatsapp_reply",
        "description": "Save a WhatsApp reply to /Pending_Approval. Does NOT send — requires human approval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Recipient phone number"},
                "message": {"type": "string", "description": "Draft message text"}
            },
            "required": ["to", "message"]
        }
    },
    {
        "name": "get_conversation_history",
        "description": "Retrieve past WhatsApp conversation records from the vault.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "phone_number": {"type": "string", "description": "Phone number to search for"}
            },
            "required": ["phone_number"]
        }
    }
]


def handle_mcp_request(request_data: dict) -> dict:
    method = request_data.get("method")
    req_id = request_data.get("id", 1)

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = request_data.get("params", {}).get("name")
        args = request_data.get("params", {}).get("arguments", {})

        try:
            if tool_name == "send_whatsapp":
                result = send_whatsapp(args["to"], args["message"])
            elif tool_name == "draft_whatsapp_reply":
                result = draft_whatsapp_reply(args["to"], args["message"])
            elif tool_name == "get_conversation_history":
                result = get_conversation_history(args["phone_number"])
            else:
                result = {"success": False, "error": f"Unknown tool: {tool_name}"}
        except Exception as e:
            result = {"success": False, "error": str(e)}

        is_error = not result.get("success", True)
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                "isError": is_error
            }
        }

    return {
        "jsonrpc": "2.0", "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"}
    }


def run_mcp_stdio():
    logging.basicConfig(level=logging.WARNING)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request_data = json.loads(line)
            response = handle_mcp_request(request_data)
            print(json.dumps(response), flush=True)
        except json.JSONDecodeError as e:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                               "error": {"code": -32700, "message": str(e)}}), flush=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="WhatsApp MCP Server — Gold Tier")
    parser.add_argument("--mcp", action="store_true", help="Run as stdio MCP server")
    parser.add_argument("--send", action="store_true", help="Send a WhatsApp message")
    parser.add_argument("--draft", action="store_true", help="Draft a reply to Pending_Approval")
    parser.add_argument("--history", action="store_true", help="Get conversation history")
    parser.add_argument("--to", default="", help="Recipient phone number")
    parser.add_argument("--message", default="", help="Message text")
    parser.add_argument("--phone", default="", help="Phone for history lookup")
    args = parser.parse_args()

    if args.mcp:
        run_mcp_stdio()
    elif args.send:
        r = send_whatsapp(args.to, args.message)
        print(json.dumps(r, indent=2))
    elif args.draft:
        r = draft_whatsapp_reply(args.to, args.message)
        print(json.dumps(r, indent=2))
    elif args.history:
        r = get_conversation_history(args.phone)
        print(json.dumps(r, indent=2))
    else:
        parser.print_help()
