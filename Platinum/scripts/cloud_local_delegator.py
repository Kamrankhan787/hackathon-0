"""
cloud_local_delegator.py — Classify tasks as cloud or local and route them.
Hard rules: payments → local ALWAYS, whatsapp → local ALWAYS
"""
import os
import re
import json
import shutil
import argparse
from pathlib import Path
from datetime import datetime


CLOUD_TASK_TYPES = {
    "email_triage", "draft_reply", "draft_social", "research",
    "planning", "reporting", "briefing", "audit", "linkedin_draft",
    "social_draft", "content_planning", "meeting_prep"
}

LOCAL_TASK_TYPES = {
    "approve", "send_whatsapp", "process_payment", "execute_send",
    "crm_update", "stripe_charge", "odoo_invoice_send", "bank_transfer",
    "payment_confirm", "whatsapp_send"
}

ALWAYS_LOCAL_DOMAINS = {"payments", "whatsapp"}
NEVER_CLOUD_DOMAINS = {"payments", "whatsapp"}


def parse_frontmatter(content: str) -> dict:
    """Parse YAML-style frontmatter from markdown."""
    fm = {}
    if not content.startswith("---"):
        return fm
    end = content.find("\n---", 3)
    if end == -1:
        return fm
    block = content[3:end].strip()
    for line in block.splitlines():
        if ":" in line:
            key, _, val = line.partition(":")
            fm[key.strip()] = val.strip().strip('"').strip("'")
    return fm


def classify_agent(task_dict: dict) -> str:
    """
    Determine if task should run on 'cloud' or 'local'.
    task_dict: parsed frontmatter + any extra context keys.
    Returns 'cloud' or 'local'.
    """
    task_type = task_dict.get("task_type", "").lower()
    domain = task_dict.get("domain", "").lower()
    action = task_dict.get("action", "").lower()

    # Hard rules — always local
    if domain in ALWAYS_LOCAL_DOMAINS:
        return "local"
    if "payment" in task_type or "payment" in action:
        return "local"
    if "whatsapp" in task_type or "whatsapp" in action:
        return "local"
    if "stripe" in task_type or "stripe" in action:
        return "local"
    if "bank" in task_type or "bank" in action:
        return "local"
    if task_type in LOCAL_TASK_TYPES:
        return "local"

    # Soft rules — cloud preferred
    if task_type in CLOUD_TASK_TYPES:
        return "cloud"

    # Default: local for safety (unknown task types)
    return "local"


def delegate(task_path: str, target_agent: str, settings: dict) -> tuple[bool, str]:
    """
    Write routing frontmatter to task + move to /In_Progress/<target_agent>/
    Returns (success, new_path)
    """
    task_path = Path(task_path)
    if not task_path.exists():
        return False, f"Task not found: {task_path}"

    content = task_path.read_text(encoding="utf-8")

    # Add routing frontmatter
    ts = datetime.now().isoformat()
    routing_lines = (
        f"delegated_to: {target_agent}\n"
        f"delegated_at: {ts}\n"
        f"routing_agent: cloud_local_delegator\n"
    )

    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end != -1:
            content = content[:end] + f"\n{routing_lines}" + content[end:]
    else:
        content = f"---\n{routing_lines}---\n\n" + content

    task_path.write_text(content, encoding="utf-8")

    # Move to target In_Progress
    vault = Path(settings.get("vault_path", "vault"))
    dest_dir = vault / "In_Progress" / target_agent
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / task_path.name

    try:
        task_path.rename(dest)
        _log_delegation(target_agent, str(task_path), str(dest), settings)
        return True, str(dest)
    except OSError as e:
        return False, f"Delegation move failed: {e}"


def route_task_from_inbox(task_path: str, settings: dict) -> tuple[str, str]:
    """
    Read a task from Inbox, classify, delegate.
    Returns (agent, new_path)
    """
    task_path = Path(task_path)
    content = task_path.read_text(encoding="utf-8")
    fm = parse_frontmatter(content)
    agent = classify_agent(fm)
    ok, new_path = delegate(str(task_path), agent, settings)
    if not ok:
        return agent, str(task_path)
    return agent, new_path


def _log_delegation(agent: str, original: str, dest: str, settings: dict):
    audit_log = settings.get("audit_log", "vault/audit_log.md")
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: task_delegated\n"
        f"  Target_agent: {agent}\n"
        f"  Original: {original}\n"
        f"  Delegated_to: {dest}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, "a") as f:
            f.write(entry)
    except Exception:
        pass


def _run_tests(settings: dict):
    """Test classification logic."""
    tests = [
        ({"task_type": "draft_reply", "domain": "email"}, "cloud"),
        ({"task_type": "process_payment", "domain": "finance"}, "local"),
        ({"task_type": "send_whatsapp", "domain": "whatsapp"}, "local"),
        ({"task_type": "stripe_charge", "domain": "payments"}, "local"),
        ({"task_type": "email_triage", "domain": "email"}, "cloud"),
        ({"task_type": "planning", "domain": "project"}, "cloud"),
        ({"task_type": "approve", "domain": "email"}, "local"),
        ({"task_type": "research", "domain": "social"}, "cloud"),
        ({"task_type": "unknown_type", "domain": "unknown"}, "local"),  # safe default
    ]

    print("[TEST] Classification tests:")
    all_pass = True
    for task_dict, expected in tests:
        result = classify_agent(task_dict)
        status = "PASS" if result == expected else "FAIL"
        if result != expected:
            all_pass = False
        print(f"  [{status}] {task_dict} → {result} (expected: {expected})")

    if all_pass:
        print("[TEST] All classification tests PASSED")
    else:
        print("[TEST] Some tests FAILED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cloud/local task delegator")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--classify", metavar="JSON", help="JSON task dict to classify")
    parser.add_argument("--delegate", metavar="PATH", help="Task path to delegate")
    args = parser.parse_args()

    with open(args.settings) as f:
        settings = json.load(f)

    if args.test:
        _run_tests(settings)
    elif args.classify:
        task_dict = json.loads(args.classify)
        agent = classify_agent(task_dict)
        print(f"Agent: {agent}")
    elif args.delegate:
        agent = classify_agent(parse_frontmatter(Path(args.delegate).read_text()))
        ok, path = delegate(args.delegate, agent, settings)
        print(f"Delegated to {agent}: ok={ok}, path={path}")
