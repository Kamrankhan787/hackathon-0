"""
WhatsApp Watcher — Gold Tier Digital FTE
Extends Silver WhatsApp watcher with Gold capabilities:
  - Guardrail-checked autonomous replies for known contacts
  - CRM contact lookup on every inbound message
  - Autonomous reply dispatched via whatsapp_server.py (Twilio)
  - Unknown contacts always escalated to /Pending_Approval
  - All interactions logged to CRM and audit_log.md

Setup:
  1. pip install flask twilio python-dotenv
  2. Set TWILIO_* env vars in .env
  3. Run: python scripts/whatsapp_watcher.py
  4. Expose with: ngrok http 5000
  5. Set Twilio Sandbox webhook URL to: https://<ngrok-url>/webhook
"""

import json
import hashlib
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from flask import Flask, request, Response
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

load_dotenv()

log = logging.getLogger(__name__)
app = Flask(__name__)

_root = Path(__file__).resolve().parent.parent


# ── Settings ──────────────────────────────────────────────────────────────────

def load_settings(path: str = "./config/settings.json") -> dict:
    return json.loads(Path(path).read_text())


def load_guardrails(settings: dict) -> dict:
    gf = settings.get("autonomous", {}).get("guardrails_file", "./config/guardrails.json")
    gf_path = Path(gf)
    if gf_path.exists():
        return json.loads(gf_path.read_text())
    return {}


# ── CRM + dedup helpers ───────────────────────────────────────────────────────

def lookup_crm_contact_by_phone(phone: str, settings: dict) -> Optional[dict]:
    """Search CRM vault for a contact matching this phone number."""
    crm_path = Path(settings["vault"].get("crm", "./vault/CRM"))
    if not crm_path.exists():
        return None
    phone_clean = phone.replace("whatsapp:", "").replace("+", "").strip()
    for md_file in crm_path.glob("*.md"):
        content = md_file.read_text(encoding="utf-8")
        if phone_clean in content:
            return {"phone": phone, "file": str(md_file), "known": True}
    return None


def call_crm_log(phone: str, note: str, settings: dict):
    request_body = {
        "jsonrpc": "2.0", "id": 1,
        "method": "tools/call",
        "params": {
            "name": "log_interaction",
            "arguments": {"contact_id": 0, "note": f"[WhatsApp] {note}", "contact_phone": phone}
        }
    }
    crm_path = _root / "mcp_servers" / "crm_server.py"
    try:
        subprocess.run(
            [sys.executable, str(crm_path), "--mcp"],
            input=json.dumps(request_body),
            capture_output=True, text=True, timeout=30,
            cwd=str(_root)
        )
    except Exception as e:
        log.warning("CRM log_interaction failed: %s", e)


def load_seen_ids(seen_file: Path) -> set:
    return set(json.loads(seen_file.read_text())) if seen_file.exists() else set()


def save_seen_ids(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


# ── Guardrail check ───────────────────────────────────────────────────────────

def run_guardrail_checks(sender: str, body: str, priority: str,
                          crm_contact: Optional[dict], guardrails: dict) -> tuple:
    """
    Run 6 Gold-tier guardrail checks.
    Returns (all_pass: bool, failed_checks: list[str])
    """
    failed = []

    # 1. Confidence check (assessed separately by assess_priority)
    # 2. Known sender
    if crm_contact is None:
        failed.append("unknown_sender: contact not in CRM")

    # 3. Content blocklist
    block_kws = guardrails.get("content_filters", {}).get("block_keywords", [])
    body_lower = body.lower()
    for kw in block_kws:
        if kw.lower() in body_lower:
            failed.append(f"content_blocklist: keyword '{kw}' detected")
            break

    # 4. Escalation triggers
    escalation_triggers = guardrails.get("escalation_required", [])
    for trigger in ["legal_language", "negative_tone", "complaint", "refund_request"]:
        if trigger in escalation_triggers:
            trigger_words = {
                "legal_language": ["lawsuit", "attorney", "court", "legal action"],
                "negative_tone": ["terrible", "horrible", "worst", "angry", "furious"],
                "complaint": ["complaint", "complain", "unhappy", "disappointed"],
                "refund_request": ["refund", "money back", "charge back"],
            }.get(trigger, [])
            if any(w in body_lower for w in trigger_words):
                failed.append(f"escalation_trigger: {trigger}")
                break

    # 5. Priority check — URGENT always requires human review
    if priority == "URGENT":
        failed.append("priority_check: URGENT items require human review")

    # 6. WhatsApp channel rules
    wa_rules = guardrails.get("channel_rules", {}).get("whatsapp", {})
    conf_min = wa_rules.get("auto_reply_confidence_min", 0.88)
    # (confidence is checked by caller using the assessed value)

    all_pass = len(failed) == 0
    return all_pass, failed


def call_whatsapp_autonomous_reply(to: str, body: str, settings: dict) -> bool:
    """Dispatch autonomous WhatsApp reply via whatsapp_server.py MCP."""
    # Generate a context-appropriate acknowledgement reply
    reply_body = (
        "Thank you for your message. I've received it and will follow up shortly. "
        "If this is urgent, please call directly."
    )
    request_body = {
        "jsonrpc": "2.0", "id": 1,
        "method": "tools/call",
        "params": {
            "name": "send_whatsapp",
            "arguments": {"to": to, "message": reply_body}
        }
    }
    server_path = _root / "mcp_servers" / "whatsapp_server.py"
    try:
        result = subprocess.run(
            [sys.executable, str(server_path), "--mcp"],
            input=json.dumps(request_body),
            capture_output=True, text=True, timeout=30,
            cwd=str(_root)
        )
        return result.returncode == 0
    except Exception as e:
        log.error("Autonomous WhatsApp reply failed: %s", e)
        return False


# ── Priority assessment ────────────────────────────────────────────────────────

def assess_priority(body: str, sender: str, crm_contact: Optional[dict],
                     settings: dict) -> tuple:
    """Returns (priority: str, confidence: float)."""
    triage = settings.get("triage", {})
    body_lower = body.lower()
    urgent_kws = [k.lower() for k in triage.get("urgent_keywords",
        ["urgent", "asap", "emergency", "deadline", "overdue", "eod", "cob", "critical"]
    )]
    finance_kws = [k.lower() for k in triage.get("finance_keywords",
        ["invoice", "payment", "bill", "receipt", "quote", "cost"]
    )]

    if any(k in body_lower for k in urgent_kws):
        return "URGENT", 0.88

    if any(k in body_lower for k in finance_kws):
        return "HIGH", 0.85

    if crm_contact:
        return "MEDIUM", 0.90  # Known contacts get higher confidence

    if len(body) < 20:
        return "LOW", 0.70

    return "MEDIUM", 0.72


# ── Task file builders ─────────────────────────────────────────────────────────

def build_task_file(msg_id: str, sender: str, body: str, priority: str,
                     confidence: float, crm_contact: Optional[dict],
                     guardrails_passed: bool, failed_checks: list) -> str:
    created = datetime.now(timezone.utc).isoformat()
    snippet = body.strip()[:400]
    known = crm_contact is not None

    if guardrails_passed:
        status = "needs_action"
        autonomous = "true"
        action_note = "**Ralph Wiggum will dispatch autonomous acknowledgement reply** via whatsapp_server.py."
    else:
        status = "pending_approval"
        autonomous = "false"
        failed_str = "; ".join(failed_checks)
        action_note = f"**Human review required.**\nGuardrail failures: {failed_str}"

    return f"""---
id: {msg_id}
source: whatsapp
channel: whatsapp
sender: {sender}
priority: {priority}
confidence: {confidence:.2f}
status: {status}
autonomous: {autonomous}
action_type: send_whatsapp_reply
agent: WHATSAPP
crm_contact_known: {str(known).lower()}
approved: false
created: {created}
tags: [whatsapp, {priority.lower()}{"" if guardrails_passed else ", pending_approval"}]
---

## WhatsApp Message

**From:** {sender}
**Received:** {created}
**Channel:** WhatsApp
**CRM Status:** {"✅ Known contact" if known else "⚠️ Unknown contact"}

{snippet}{"..." if len(body) > 400 else ""}

## Gold Tier Action

{action_note}
"""


def append_audit(audit_log: Path, msg_id: str, sender: str, priority: str,
                  autonomous: bool, failed_checks: list):
    checks_str = "ALL PASS" if not failed_checks else " | ".join(failed_checks)
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: whatsapp_intake\n"
        f"  Sender: {sender}\n"
        f"  Message-ID: {msg_id}\n"
        f"  Priority: {priority}\n"
        f"  Autonomous: {'yes' if autonomous else 'no'}\n"
        f"  Guardrail checks: {checks_str}\n"
        f"  Result: {'autonomous reply dispatched' if autonomous else 'escalated to Pending_Approval'}\n"
        f"  Human approval required: {'no' if autonomous else 'yes'}\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Webhook handler ───────────────────────────────────────────────────────────

@app.route("/webhook", methods=["POST"])
def webhook():
    settings = load_settings()
    guardrails = load_guardrails(settings)

    # Validate Twilio signature
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    validator = RequestValidator(auth_token)
    signature = request.headers.get("X-Twilio-Signature", "")
    if auth_token and not validator.validate(request.url, request.form, signature):
        log.warning("Invalid Twilio signature — request rejected")
        return Response("Forbidden", status=403)

    sender = request.form.get("From", "unknown")
    body = request.form.get("Body", "")
    num_media = int(request.form.get("NumMedia", 0))
    msg_sid = request.form.get("MessageSid", "")

    # Deduplicate
    seen_file = Path(settings["vault"]["path"]) / ".seen_whatsapp.json"
    seen = load_seen_ids(seen_file)
    if msg_sid in seen:
        log.debug("Duplicate WhatsApp message %s — skipped", msg_sid)
        return Response(str(MessagingResponse()), mimetype="text/xml")

    if num_media > 0:
        body += f"\n[{num_media} media attachment(s) — review in Twilio console]"

    # Gold: CRM lookup
    crm_contact = lookup_crm_contact_by_phone(sender, settings)
    priority, confidence = assess_priority(body, sender, crm_contact, settings)

    # Gold: Guardrail check
    guardrails_passed, failed_checks = run_guardrail_checks(
        sender, body, priority, crm_contact, guardrails
    )
    # Also check confidence threshold
    conf_threshold = guardrails.get("channel_rules", {}).get("whatsapp", {}).get(
        "auto_reply_confidence_min", 0.88
    )
    if confidence < conf_threshold:
        guardrails_passed = False
        failed_checks.append(f"confidence_check: {confidence:.2f} < {conf_threshold}")

    vault_path = settings["vault"]
    inbox_path = Path(vault_path["inbox"])
    pending_path = Path(vault_path["pending_approval"])
    audit_log = Path(vault_path["audit_log"])

    inbox_path.mkdir(parents=True, exist_ok=True)
    pending_path.mkdir(parents=True, exist_ok=True)

    task_content = build_task_file(
        msg_sid, sender, body, priority, confidence,
        crm_contact, guardrails_passed, failed_checks
    )
    safe_sender = sender.replace("whatsapp:", "").replace("+", "")
    safe_name = sanitize_filename(f"[{priority}]_whatsapp_{safe_sender}")
    h = hashlib.md5(msg_sid.encode()).hexdigest()[:6]

    # Route to correct vault folder
    if guardrails_passed:
        dest_path = inbox_path  # Ralph Wiggum picks up from Needs_Action via orchestrator
        dest_path = Path(vault_path["needs_action"])
        dest_path.mkdir(parents=True, exist_ok=True)
    else:
        dest_path = pending_path

    task_file = dest_path / f"{safe_name}_{h}.md"
    task_file.write_text(task_content, encoding="utf-8")

    seen.add(msg_sid)
    save_seen_ids(seen_file, seen)

    # Gold: Log to CRM for known contacts
    if crm_contact:
        call_crm_log(sender, f"WhatsApp message received — {priority}", settings)

    # Gold: Dispatch autonomous reply immediately for passing messages
    if guardrails_passed:
        success = call_whatsapp_autonomous_reply(sender, body, settings)
        log.info("Autonomous WhatsApp reply dispatched: %s", "OK" if success else "FAILED")

    append_audit(audit_log, msg_sid, sender, priority, guardrails_passed, failed_checks)
    log.info("WhatsApp [%s] from %s → %s (autonomous=%s)",
             priority, sender,
             "Needs_Action" if guardrails_passed else "Pending_Approval",
             guardrails_passed)

    resp = MessagingResponse()
    return Response(str(resp), mimetype="text/xml")


@app.route("/health", methods=["GET"])
def health():
    return {"status": "ok", "service": "whatsapp_watcher", "tier": "gold"}


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()
    port = int(os.getenv("WHATSAPP_WEBHOOK_PORT",
                          settings["channels"]["whatsapp"].get("webhook_port", 5000)))

    parser = argparse.ArgumentParser(description="WhatsApp Watcher — Gold Tier")
    parser.add_argument("--port", type=int, default=port)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    print(f"WhatsApp webhook server running on port {args.port}")
    print("Expose via: ngrok http", args.port)
    print("Set Twilio webhook to: https://<ngrok-url>/webhook")
    app.run(host="0.0.0.0", port=args.port, debug=args.debug)
