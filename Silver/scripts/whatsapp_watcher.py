"""
WhatsApp Watcher — Silver Tier Digital FTE
Receives inbound WhatsApp messages via Twilio webhook.
Creates task items in /Inbox for each new message.

Run this as a Flask server, then expose it via ngrok or a reverse proxy.
Twilio will POST to your webhook URL when messages arrive.

Setup:
  1. pip install flask twilio python-dotenv
  2. Set TWILIO_* env vars in .env
  3. Run: python whatsapp_watcher.py
  4. Expose with: ngrok http 5000
  5. Set Twilio Sandbox webhook URL to: https://<ngrok-url>/webhook
"""

import os
import json
import hashlib
import logging
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, request, Response
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

load_dotenv()

log = logging.getLogger(__name__)
app = Flask(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def load_settings(path: str = "./config/settings.json") -> dict:
    return json.loads(Path(path).read_text())


def load_seen_ids(seen_file: Path) -> set:
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen_ids(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


def assess_priority(body: str, sender: str, settings: dict) -> tuple[str, float]:
    triage = settings.get("triage", {})
    body_lower = body.lower()
    urgent_kws = [k.lower() for k in triage.get("urgent_keywords", [])]

    if any(k in body_lower for k in urgent_kws):
        return "URGENT", 0.90
    if len(body) < 20:
        return "LOW", 0.75
    return "MEDIUM", 0.72


def build_task_file(msg_id: str, sender: str, body: str,
                    priority: str, confidence: float) -> str:
    created = datetime.now(timezone.utc).isoformat()
    snippet = body.strip()[:400]
    return f"""---
id: {msg_id}
source: whatsapp
channel: whatsapp
sender: {sender}
priority: {priority}
confidence: {confidence:.2f}
status: inbox
created: {created}
tags: [whatsapp, {priority.lower()}]
---

## Summary

**From:** {sender}
**Received:** {created}
**Channel:** WhatsApp

{snippet}{"..." if len(body) > 400 else ""}

## Suggested Action

{"Reply required — URGENT." if priority == "URGENT"
 else "Review and draft reply." if priority in ("HIGH", "MEDIUM")
 else "Low priority — review when convenient."}
"""


def append_audit(audit_log: Path, msg_id: str, sender: str, priority: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: whatsapp_intake\n"
        f"  Sender: {sender}\n"
        f"  Message-ID: {msg_id}\n"
        f"  Priority: {priority}\n"
        f"  Result: task created in Inbox\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Webhook handler ───────────────────────────────────────────────────────────

@app.route("/webhook", methods=["POST"])
def webhook():
    settings = load_settings()

    # Validate Twilio signature
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    validator = RequestValidator(auth_token)
    signature = request.headers.get("X-Twilio-Signature", "")
    url = request.url
    if auth_token and not validator.validate(url, request.form, signature):
        log.warning("Invalid Twilio signature — request rejected")
        return Response("Forbidden", status=403)

    sender = request.form.get("From", "unknown")
    body = request.form.get("Body", "")
    num_media = int(request.form.get("NumMedia", 0))
    msg_sid = request.form.get("MessageSid", "")

    # Deduplicate by MessageSid
    seen_file = Path(settings["vault"]["path"]) / ".seen_whatsapp.json"
    seen = load_seen_ids(seen_file)
    if msg_sid in seen:
        log.debug("Duplicate WhatsApp message %s — skipped", msg_sid)
        return Response(str(MessagingResponse()), mimetype="text/xml")

    # Attach media note to body
    if num_media > 0:
        body += f"\n[{num_media} media attachment(s) — review in Twilio console]"

    priority, confidence = assess_priority(body, sender, settings)

    inbox_path = Path(settings["vault"]["inbox"])
    inbox_path.mkdir(parents=True, exist_ok=True)
    audit_log = Path(settings["vault"]["audit_log"])

    task_content = build_task_file(msg_sid, sender, body, priority, confidence)
    safe_name = sanitize_filename(f"[{priority}]_whatsapp_{sender.replace('whatsapp:', '')}")
    task_file = inbox_path / f"{safe_name}.md"
    if task_file.exists():
        h = hashlib.md5(msg_sid.encode()).hexdigest()[:6]
        task_file = inbox_path / f"{safe_name}_{h}.md"

    task_file.write_text(task_content, encoding="utf-8")
    seen.add(msg_sid)
    save_seen_ids(seen_file, seen)
    append_audit(audit_log, msg_sid, sender, priority)

    log.info("WhatsApp Inbox ← [%s] from %s", priority, sender)

    # Acknowledge receipt (no auto-reply at Silver tier without approval)
    resp = MessagingResponse()
    return Response(str(resp), mimetype="text/xml")


@app.route("/health", methods=["GET"])
def health():
    return {"status": "ok", "service": "whatsapp_watcher", "tier": "silver"}


# ── CLI entrypoint ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()
    port = int(os.getenv("WHATSAPP_WEBHOOK_PORT", settings["channels"]["whatsapp"].get("webhook_port", 5000)))

    parser = argparse.ArgumentParser(description="WhatsApp Watcher — Silver Tier")
    parser.add_argument("--port", type=int, default=port)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    print(f"WhatsApp webhook server running on port {args.port}")
    print("Expose via: ngrok http", args.port)
    print("Set Twilio webhook to: https://<ngrok-url>/webhook")
    app.run(host="0.0.0.0", port=args.port, debug=args.debug)
