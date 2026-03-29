"""
security_enforcer.py — Extended guardrail checks for Platinum dual-agent system.
Extends Gold's 6 checks with 4 new Platinum checks.
"""
import re
import json
import argparse
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Optional


# Patterns indicating secrets
SECRET_PATTERNS = [
    r'password\s*[:=]\s*\S+',
    r'api[_-]?key\s*[:=]\s*\S+',
    r'secret\s*[:=]\s*\S+',
    r'token\s*[:=]\s*\S+',
    r'sk[-_][a-zA-Z0-9]{20,}',
    r'pk[-_][a-zA-Z0-9]{20,}',
    r'AKIA[0-9A-Z]{16}',  # AWS key
    r'-----BEGIN (RSA |EC )?PRIVATE KEY-----',
]

CONTENT_BLOCKLIST = [
    "password", "secret", "api_key", "token", "ssn", "credit_card"
]

ESCALATION_TRIGGERS = [
    "urgent", "legal", "lawsuit", "threat", "complaint", "refund_large"
]


# In-memory rate limit tracker (resets on restart)
_action_history: dict[str, list[datetime]] = defaultdict(list)


def load_guardrails(guardrails_path: str) -> dict:
    with open(guardrails_path) as f:
        return json.load(f)


def check_all(task: dict, agent: str, content: str, guardrails: dict) -> tuple[bool, str, Optional[str]]:
    """
    Run all guardrail checks. Returns (allowed, reason, required_agent).
    Gold checks (1-6) + Platinum checks (7-10).
    """
    # 1. Confidence check
    confidence = float(task.get("confidence", 1.0))
    threshold = guardrails.get("base_checks", {}).get("confidence_threshold", 0.85)
    if confidence < threshold:
        return False, f"Confidence {confidence:.2f} below threshold {threshold}", None

    # 2. Known sender check (optional)
    if guardrails.get("base_checks", {}).get("known_sender_required", False):
        if not task.get("known_sender", True):
            return False, "Sender not in known list", None

    # 3. Content blocklist
    blocklist = guardrails.get("base_checks", {}).get("content_blocklist", CONTENT_BLOCKLIST)
    task_content = (content + " " + str(task)).lower()
    for blocked in blocklist:
        if re.search(r'\b' + re.escape(blocked) + r'\b', task_content):
            return False, f"Content blocklist hit: {blocked}", None

    # 4. Escalation triggers
    triggers = guardrails.get("base_checks", {}).get("escalation_triggers", ESCALATION_TRIGGERS)
    for trigger in triggers:
        if trigger.lower() in task_content:
            return False, f"Escalation trigger: {trigger}", "human"

    # 5. Financial limit
    amount = float(task.get("amount", 0))
    fin_limit = guardrails.get("base_checks", {}).get("financial_limit_usd", 500)
    if amount > fin_limit:
        return False, f"Amount ${amount} exceeds autonomous limit ${fin_limit}", "human"

    # 6. Priority check
    priority = task.get("priority", "P3")
    auto_priorities = guardrails.get("base_checks", {}).get("priority_auto_approve", ["P1", "P2"])
    # If P1/P2 and passes other checks, allow fast-track (don't block here)

    # 7. [PLATINUM] Financial action requires local
    if financial_action_requires_local(task, agent, guardrails):
        return False, "Financial action must run on local agent", "local"

    # 8. [PLATINUM] WhatsApp requires local
    if whatsapp_requires_local(task, agent, guardrails):
        return False, "WhatsApp must run on local agent", "local"

    # 9. [PLATINUM] Secret scan
    secret_found, secret_type = secret_not_in_task(content, guardrails)
    if secret_found:
        return False, f"Potential secret detected in task content: {secret_type}", None

    # 10. [PLATINUM] Rate limit
    action_type = task.get("task_type", "unknown")
    rate_ok, rate_reason = rate_limit_check(action_type, guardrails)
    if not rate_ok:
        return False, rate_reason, None

    return True, "All checks passed", None


def financial_action_requires_local(task: dict, agent: str, guardrails: dict) -> bool:
    """Block if payment action is attempted on cloud agent."""
    if not guardrails.get("platinum_checks", {}).get("financial_action_requires_local", True):
        return False
    always_local = guardrails.get("routing_rules", {}).get("always_local", [])
    task_type = task.get("task_type", "").lower()
    domain = task.get("domain", "").lower()
    action = task.get("action", "").lower()

    is_financial = (
        domain == "payments" or
        "payment" in task_type or
        "payment" in action or
        "stripe" in task_type or
        "invoice" in action or
        task_type in always_local
    )

    return is_financial and agent == "cloud"


def whatsapp_requires_local(task: dict, agent: str, guardrails: dict) -> bool:
    """Block if WhatsApp action is attempted on cloud agent."""
    if not guardrails.get("platinum_checks", {}).get("whatsapp_requires_local", True):
        return False
    task_type = task.get("task_type", "").lower()
    domain = task.get("domain", "").lower()
    is_whatsapp = "whatsapp" in task_type or domain == "whatsapp"
    return is_whatsapp and agent == "cloud"


def secret_not_in_task(content: str, guardrails: dict) -> tuple[bool, str]:
    """
    Scan task content for embedded secrets/credentials.
    Returns (found, description).
    """
    if not guardrails.get("platinum_checks", {}).get("secret_scan_enabled", True):
        return False, ""
    patterns = guardrails.get("platinum_checks", {}).get("secret_patterns", SECRET_PATTERNS)
    for pattern in patterns:
        match = re.search(pattern, content, re.IGNORECASE)
        if match:
            return True, f"Pattern '{pattern}' matched at position {match.start()}"
    return False, ""


def rate_limit_check(action_type: str, guardrails: dict) -> tuple[bool, str]:
    """
    Check rate limits for action type.
    Returns (allowed, reason).
    """
    limits = guardrails.get("platinum_checks", {}).get("rate_limits", {})
    now = datetime.now()
    one_hour_ago = now - timedelta(hours=1)
    one_day_ago = now - timedelta(days=1)

    # Map action to limit key
    action_map = {
        "send_email": "email_send",
        "execute_send": "email_send",
        "post_social": "social_post",
        "draft_social": "social_post",
        "send_whatsapp": "whatsapp",
        "process_payment": "payment",
        "stripe_charge": "payment",
        "odoo_invoice_send": "payment",
    }
    limit_key = action_map.get(action_type, action_type)

    history = _action_history[limit_key]

    # Prune old entries
    history = [t for t in history if t > one_day_ago]
    _action_history[limit_key] = history

    per_hour = limits.get(f"{limit_key}_per_hour", 1000)
    per_day = limits.get(f"{limit_key}_per_day", 10000)

    hour_count = sum(1 for t in history if t > one_hour_ago)
    day_count = len(history)

    if hour_count >= per_hour:
        return False, f"Rate limit: {limit_key} exceeds {per_hour}/hour (current: {hour_count})"
    if day_count >= per_day:
        return False, f"Rate limit: {limit_key} exceeds {per_day}/day (current: {day_count})"

    # Record this action
    _action_history[limit_key].append(now)
    return True, "Rate OK"


def _run_tests(guardrails: dict):
    """Test all guardrail checks."""
    print("[TEST] Security enforcer tests:")

    # Test 7: financial on cloud blocked
    task = {"task_type": "process_payment", "domain": "payments", "amount": 100}
    blocked = financial_action_requires_local(task, "cloud", guardrails)
    print(f"  [{'PASS' if blocked else 'FAIL'}] Financial on cloud blocked: {blocked}")

    # Test 7: financial on local allowed
    not_blocked = financial_action_requires_local(task, "local", guardrails)
    print(f"  [{'PASS' if not not_blocked else 'FAIL'}] Financial on local allowed: {not not_blocked}")

    # Test 8: WhatsApp on cloud blocked
    wa_task = {"task_type": "send_whatsapp", "domain": "whatsapp"}
    wa_blocked = whatsapp_requires_local(wa_task, "cloud", guardrails)
    print(f"  [{'PASS' if wa_blocked else 'FAIL'}] WhatsApp on cloud blocked: {wa_blocked}")

    # Test 9: secret detection
    found, desc = secret_not_in_task("Please send to api_key: sk-abc123xyz456789abc123xyz456789", guardrails)
    print(f"  [{'PASS' if found else 'FAIL'}] Secret detected: {found} — {desc}")

    no_secret, _ = secret_not_in_task("Normal business email content here", guardrails)
    print(f"  [{'PASS' if not no_secret else 'FAIL'}] Clean content passes: {not no_secret}")

    # Test full check_all
    clean_task = {"task_type": "draft_reply", "domain": "email", "confidence": "0.95", "amount": "0"}
    allowed, reason, req_agent = check_all(clean_task, "cloud", "Draft a reply to the customer.", guardrails)
    print(f"  [{'PASS' if allowed else 'FAIL'}] Clean task allowed: {allowed} — {reason}")

    bad_task = {"task_type": "process_payment", "domain": "payments", "confidence": "0.95", "amount": "100"}
    blocked2, reason2, req2 = check_all(bad_task, "cloud", "Process payment", guardrails)
    print(f"  [{'PASS' if not blocked2 else 'FAIL'}] Payment on cloud blocked: {not blocked2} — {reason2} → {req2}")

    print("[TEST] Security enforcer tests complete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Security enforcer — guardrail checks")
    parser.add_argument("--guardrails", default="config/guardrails.json")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--check", metavar="JSON", help="JSON task dict to check")
    parser.add_argument("--agent", default="cloud")
    args = parser.parse_args()

    guardrails = load_guardrails(args.guardrails)

    if args.test:
        _run_tests(guardrails)
    elif args.check:
        task = json.loads(args.check)
        allowed, reason, req_agent = check_all(task, args.agent, str(task), guardrails)
        print(f"Allowed: {allowed}")
        print(f"Reason: {reason}")
        print(f"Required agent: {req_agent}")
