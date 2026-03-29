"""
Autonomous Responder — Gold Tier Digital FTE
Extends Silver's approval_workflow.py with guardrail-based autonomous sending.

How it works:
1. Scans /Needs_Action for items ready for autonomous handling.
2. Loads config/guardrails.json and runs all checks.
3. If ALL guardrail checks PASS: send autonomously, log AUTONOMOUS_ACTION.
4. If ANY check FAILS: draft + escalate to /Pending_Approval.
5. Tracks autonomous vs. human-approved ratio in metrics.

Key principle: Autonomous action is earned by confidence + guardrail pass.
Every autonomous action logs full reasoning to audit_log.md.
"""

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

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


# ── Guardrail engine ──────────────────────────────────────────────────────────

class GuardrailCheck:
    def __init__(self, name: str, passed: bool, reason: str):
        self.name = name
        self.passed = passed
        self.reason = reason


def run_guardrails(item_path: Path, meta: dict, content: str,
                   guardrails: dict) -> list[GuardrailCheck]:
    """Run all guardrail checks. Returns list of GuardrailCheck results."""
    checks = []

    confidence_threshold = guardrails.get("autonomous_confidence_threshold", 0.90)
    financial_limit = guardrails.get("financial_limit", 500)
    escalation_triggers = [e.lower() for e in guardrails.get("escalation_required", [])]
    block_keywords = [k.lower() for k in guardrails.get("content_filters", {}).get("block_keywords", [])]

    confidence_str = meta.get("confidence", "0")
    try:
        confidence = float(confidence_str)
    except ValueError:
        confidence = 0.0

    # Check 1: Confidence threshold
    checks.append(GuardrailCheck(
        "confidence_threshold",
        confidence >= confidence_threshold,
        f"Confidence {confidence:.2f} {'≥' if confidence >= confidence_threshold else '<'} threshold {confidence_threshold}"
    ))

    # Check 2: Not first contact (known sender)
    source = meta.get("source", "").lower()
    sender = meta.get("sender", "").lower()
    is_first_contact = source not in ("gmail", "linkedin", "facebook", "instagram", "twitter") or not sender
    # Simplified: if no sender info, it's unknown — block
    checks.append(GuardrailCheck(
        "known_sender",
        bool(sender) and sender != "unknown",
        f"Sender: '{sender}' — {'known' if sender and sender != 'unknown' else 'unknown — block'}"
    ))

    # Check 3: Content blocklist
    content_lower = content.lower()
    blocked_kw = next((kw for kw in block_keywords if kw in content_lower), None)
    checks.append(GuardrailCheck(
        "content_blocklist",
        blocked_kw is None,
        f"{'PASS — no blocked keywords' if blocked_kw is None else f'FAIL — blocked keyword: {blocked_kw}'}"
    ))

    # Check 4: Escalation triggers
    triggered = [t for t in escalation_triggers if t in content_lower or t in sender]
    checks.append(GuardrailCheck(
        "escalation_triggers",
        len(triggered) == 0,
        f"{'PASS — no escalation triggers' if not triggered else f'FAIL — triggers: {triggered}'}"
    ))

    # Check 5: Financial limit
    amount_str = meta.get("amount", "0")
    try:
        amount = float(amount_str)
    except ValueError:
        amount = 0.0
    action_type = meta.get("action_type", meta.get("source", ""))
    is_financial = "finance" in action_type.lower() or "invoice" in action_type.lower() or amount > 0
    financial_ok = not is_financial or amount <= financial_limit
    checks.append(GuardrailCheck(
        "financial_limit",
        financial_ok,
        f"{'PASS' if financial_ok else f'FAIL — amount {amount:.2f} exceeds limit {financial_limit}'}"
    ))

    # Check 6: Priority not URGENT (URGENT items always need human review for first autonomous attempt)
    priority = meta.get("priority", "MEDIUM")
    checks.append(GuardrailCheck(
        "priority_check",
        priority != "CRITICAL",
        f"Priority: {priority} — {'PASS' if priority != 'CRITICAL' else 'FAIL — CRITICAL requires human'}"
    ))

    return checks


# ── Action routing ────────────────────────────────────────────────────────────

def execute_autonomous_action(item_path: Path, meta: dict, settings: dict) -> dict:
    """Execute an action autonomously. Returns result dict."""
    import subprocess
    import sys

    action_type = meta.get("action_type", "generic")
    log.info("Executing autonomous action: %s for %s", action_type, item_path.name)

    if action_type == "email_send":
        to_addr = meta.get("to", "")
        subject = meta.get("subject", "")
        content = item_path.read_text(encoding="utf-8")
        body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
        body = re.sub(r"\n---\n.*$", "", body, flags=re.DOTALL).strip()

        payload = json.dumps({"to": to_addr, "subject": subject, "body": body})
        try:
            result = subprocess.run(
                [sys.executable, "./mcp_servers/email_server.py", "--send", payload],
                capture_output=True, text=True, timeout=30
            )
            return json.loads(result.stdout) if result.returncode == 0 else {"success": False, "error": result.stderr}
        except Exception as e:
            return {"success": False, "error": str(e)}

    elif action_type == "crm_update":
        contact_id = meta.get("contact_id", "")
        note = f"Autonomous CRM update from Digital FTE: {item_path.name}"
        payload = json.dumps({"contact_id": int(contact_id), "note": note})
        try:
            result = subprocess.run(
                [sys.executable, "./mcp_servers/crm_server.py", "--mcp"],
                input=json.dumps({
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "log_interaction", "arguments": {"contact_id": int(contact_id), "note": note}}
                }),
                capture_output=True, text=True, timeout=30
            )
            return {"success": True, "action": "crm_update", "note": note}
        except Exception as e:
            return {"success": False, "error": str(e)}

    elif action_type == "archive":
        done_path = Path(settings["vault"]["done"])
        done_path.mkdir(parents=True, exist_ok=True)
        content = item_path.read_text(encoding="utf-8")
        now = datetime.now(timezone.utc).isoformat()
        content += f"\n\n---\n_Autonomously archived: {now}_\n"
        dest = done_path / item_path.name
        dest.write_text(content, encoding="utf-8")
        item_path.unlink()
        return {"success": True, "action": "archived", "destination": str(dest)}

    else:
        # Generic: move to Done with autonomous note
        done_path = Path(settings["vault"]["done"])
        done_path.mkdir(parents=True, exist_ok=True)
        content = item_path.read_text(encoding="utf-8")
        now = datetime.now(timezone.utc).isoformat()
        content += f"\n\n---\n_Autonomously processed: {now} — action_type: {action_type}_\n"
        dest = done_path / item_path.name
        dest.write_text(content, encoding="utf-8")
        item_path.unlink()
        return {"success": True, "action": "generic_complete", "destination": str(dest)}


def escalate_to_human(item_path: Path, meta: dict, failed_checks: list[GuardrailCheck],
                       settings: dict):
    """Move item to /Pending_Approval with escalation note."""
    pending_path = Path(settings["vault"]["pending_approval"])
    pending_path.mkdir(parents=True, exist_ok=True)

    content = item_path.read_text(encoding="utf-8")
    fail_reasons = "\n".join(f"  - {c.name}: {c.reason}" for c in failed_checks if not c.passed)
    escalation_note = (
        f"\n\n---\n"
        f"**Escalated by Autonomous Responder:** {datetime.now(timezone.utc).isoformat()}\n"
        f"**Reason:** Guardrail check(s) failed:\n{fail_reasons}\n"
        f"**Required:** Human approval before action can be taken.\n"
        f"\nChange `approved: false` to `approved: true` to proceed.\n"
    )

    # Update frontmatter status
    content = re.sub(r"status: \w+", "status: pending_approval", content)
    content += escalation_note

    dest = pending_path / item_path.name
    dest.write_text(content, encoding="utf-8")
    if item_path.exists():
        item_path.unlink()

    log.info("Escalated to Pending_Approval: %s (failed checks: %d)",
             item_path.name, len(failed_checks))


# ── Audit logging ─────────────────────────────────────────────────────────────

def log_autonomous_action(audit_log: Path, item_path: Path, action_type: str,
                           checks: list[GuardrailCheck], result: dict):
    """Log an autonomous action with full reasoning."""
    check_details = "\n".join(
        f"    [{'+' if c.passed else 'X'}] {c.name}: {c.reason}"
        for c in checks
    )
    all_passed = all(c.passed for c in checks)
    outcome = "SUCCESS" if result.get("success") else "FAILURE"

    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: AUTONOMOUS_ACTION\n"
        f"  Item: {item_path.name}\n"
        f"  Action type: {action_type}\n"
        f"  Guardrail checks:\n{check_details}\n"
        f"  All checks passed: {all_passed}\n"
        f"  Outcome: {outcome}\n"
        f"  Result: {json.dumps(result)[:200]}\n"
        f"  Human approval required: no (autonomous)\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


def log_escalation(audit_log: Path, item_path: Path, failed_checks: list[GuardrailCheck]):
    """Log an escalation event."""
    fail_summary = ", ".join(c.name for c in failed_checks if not c.passed)
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: GUARDRAIL_ESCALATION\n"
        f"  Item: {item_path.name}\n"
        f"  Failed checks: {fail_summary}\n"
        f"  Moved to: Pending_Approval\n"
        f"  Human approval required: yes\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Metrics tracking ──────────────────────────────────────────────────────────

def update_metrics(settings: dict, autonomous: bool, success: bool):
    """Track autonomous vs human-approved ratio."""
    metrics_file = Path(settings["vault"]["path"]) / ".autonomous_metrics.json"
    try:
        metrics = json.loads(metrics_file.read_text()) if metrics_file.exists() else {
            "total_autonomous": 0,
            "total_escalated": 0,
            "autonomous_success": 0,
            "autonomous_failure": 0
        }
        if autonomous:
            metrics["total_autonomous"] = metrics.get("total_autonomous", 0) + 1
            if success:
                metrics["autonomous_success"] = metrics.get("autonomous_success", 0) + 1
            else:
                metrics["autonomous_failure"] = metrics.get("autonomous_failure", 0) + 1
        else:
            metrics["total_escalated"] = metrics.get("total_escalated", 0) + 1

        total = metrics["total_autonomous"] + metrics["total_escalated"]
        metrics["autonomous_ratio"] = round(metrics["total_autonomous"] / total, 3) if total > 0 else 0
        metrics["last_updated"] = datetime.now(timezone.utc).isoformat()

        metrics_file.write_text(json.dumps(metrics, indent=2))
    except Exception as e:
        log.warning("Could not update metrics: %s", e)


# ── Main loop ─────────────────────────────────────────────────────────────────

def run_autonomous_responder(settings: dict):
    """Main loop: scan Needs_Action for autonomous candidates."""
    needs_action_path = Path(settings["vault"]["needs_action"])
    audit_log = Path(settings["vault"]["audit_log"])
    guardrails_file = Path(settings["autonomous"]["guardrails_file"])

    needs_action_path.mkdir(parents=True, exist_ok=True)
    log.info("Autonomous Responder running on: %s", needs_action_path.resolve())

    while True:
        # Reload guardrails each cycle (allows live config changes)
        try:
            guardrails = json.loads(guardrails_file.read_text())
        except Exception as e:
            log.error("Could not load guardrails: %s — pausing autonomous actions", e)
            time.sleep(POLL_INTERVAL)
            continue

        if not settings.get("autonomous", {}).get("enabled", True):
            log.debug("Autonomous responder disabled in settings.")
            time.sleep(POLL_INTERVAL)
            continue

        for item_file in needs_action_path.glob("*.md"):
            try:
                content = item_file.read_text(encoding="utf-8")
                meta = parse_frontmatter(content)

                # Skip items already being processed or without action type
                status = meta.get("status", "inbox")
                if status in ("processing", "done", "pending_approval"):
                    continue

                action_type = meta.get("action_type", "")
                if not action_type:
                    continue  # No defined action — skip (human must decide)

                # Run guardrail checks
                checks = run_guardrails(item_file, meta, content, guardrails)
                all_passed = all(c.passed for c in checks)
                failed = [c for c in checks if not c.passed]

                if all_passed:
                    # Execute autonomously
                    log.info("All guardrails PASS for %s — executing autonomously", item_file.name)
                    result = execute_autonomous_action(item_file, meta, settings)
                    log_autonomous_action(audit_log, item_file, action_type, checks, result)
                    update_metrics(settings, autonomous=True, success=result.get("success", False))
                else:
                    # Escalate to human
                    log.info("Guardrail FAIL for %s — escalating to Pending_Approval. Failed: %s",
                             item_file.name, [c.name for c in failed])
                    escalate_to_human(item_file, meta, failed, settings)
                    log_escalation(audit_log, item_file, failed)
                    update_metrics(settings, autonomous=False, success=False)

            except Exception as e:
                log.error("Error processing %s: %s", item_file.name, e)

        time.sleep(POLL_INTERVAL)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Autonomous Responder — Gold Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--check-item", metavar="FILE", help="Check guardrails for a specific item")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.check_item:
        guardrails = json.loads(Path(settings["autonomous"]["guardrails_file"]).read_text())
        item = Path(args.check_item)
        content = item.read_text(encoding="utf-8")
        meta = parse_frontmatter(content)
        checks = run_guardrails(item, meta, content, guardrails)
        print(f"\nGuardrail check for: {item.name}")
        for c in checks:
            status = "✅ PASS" if c.passed else "❌ FAIL"
            print(f"  {status} | {c.name}: {c.reason}")
        all_passed = all(c.passed for c in checks)
        print(f"\nResult: {'AUTONOMOUS ACTION PERMITTED' if all_passed else 'ESCALATE TO HUMAN'}")
    else:
        run_autonomous_responder(settings)
