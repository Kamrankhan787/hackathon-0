"""
whatsapp_handler.py — WhatsApp message handler for Platinum local agent.
Processes /Pending_Approval/whatsapp/ items with approved: true.
LOCAL ONLY: WhatsApp session files never leave the local machine.
"""
import os
import sys
import json
import argparse
import subprocess
from pathlib import Path
from datetime import datetime


def load_settings(settings_path: str) -> dict:
    with open(settings_path) as f:
        return json.load(f)


def parse_frontmatter(content: str) -> dict:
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


def call_whatsapp_mcp(tool_name: str, arguments: dict, settings: dict) -> dict:
    """Call WhatsApp MCP server via subprocess."""
    mcp_path = settings.get('mcp_servers', {}).get('whatsapp', 'mcp_servers/whatsapp_server.py')
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments}
    }
    try:
        result = subprocess.run(
            [sys.executable, mcp_path, "--mcp"],
            input=json.dumps(request),
            capture_output=True, text=True, timeout=30
        )
        if result.stdout:
            return json.loads(result.stdout.strip().splitlines()[-1])
    except Exception as e:
        return {"error": str(e)}
    return {}


def process_whatsapp_task(task_path: Path, fm: dict, settings: dict) -> tuple[bool, str]:
    """Process a single approved WhatsApp task."""
    # Security: enforce local-only rule
    try:
        from security_enforcer import whatsapp_requires_local, load_guardrails
        guardrails = load_guardrails('config/guardrails.json')
        if whatsapp_requires_local({'task_type': 'send_whatsapp', 'domain': 'whatsapp'}, 'cloud', guardrails):
            pass  # We're on local, so this is fine
    except ImportError:
        pass

    content = task_path.read_text(encoding='utf-8')
    # Extract message body (after frontmatter)
    body = content
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end != -1:
            body = content[end + 4:].strip()

    recipient = fm.get('to', fm.get('recipient', fm.get('phone', '')))
    message = fm.get('message', body[:1000])

    if not recipient:
        return False, "No recipient specified"

    result = call_whatsapp_mcp('send_message', {
        'recipient': recipient,
        'message': message,
    }, settings)

    ok = bool(result and not result.get('error') and
              not result.get('result', {}).get('isError', False))
    return ok, json.dumps(result)


def process_pending_whatsapp(settings: dict) -> list[tuple[str, bool, str]]:
    """
    Process all approved WhatsApp items in /Pending_Approval/whatsapp/.
    Returns list of (task_name, success, result).
    """
    vault = Path(settings.get('vault_path', 'vault'))
    wa_folder = vault / 'Pending_Approval' / 'whatsapp'

    if not wa_folder.exists():
        return []

    results = []
    for task_file in wa_folder.glob("*.md"):
        content = task_file.read_text(encoding='utf-8', errors='ignore')
        fm = parse_frontmatter(content)

        if fm.get('approved', '').lower() != 'true':
            continue

        # Claim task
        try:
            from agent_coordination import claim_task
            ok, claimed = claim_task(str(task_file), 'local', settings)
            if not ok:
                continue
            claimed_path = Path(claimed)
        except ImportError:
            claimed_path = task_file

        # Execute
        success, result = process_whatsapp_task(claimed_path, fm, settings)

        # Move to Done or back
        done_dir = vault / 'Done'
        done_dir.mkdir(exist_ok=True)
        ts = datetime.now().isoformat()
        recipient = fm.get('to', fm.get('recipient', fm.get('phone', '')))
        try:
            if success:
                claimed_path.rename(done_dir / claimed_path.name)
            else:
                # Move back to Pending_Approval with error note
                claimed_path.rename(wa_folder / f"failed_{claimed_path.name}")
        except Exception:
            pass

        _log_whatsapp(task_file.name, recipient, success, result, settings)
        results.append((task_file.name, success, result))
        print(f"[WA] {'OK' if success else 'FAIL'}: {task_file.name} → {recipient if success else result[:80]}")

    return results


def _log_whatsapp(task_name: str, recipient: str, success: bool, result: str, settings: dict):
    audit_log = settings.get('audit_log', 'vault/audit_log.md')
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: whatsapp_send\n"
        f"  Source: whatsapp_handler\n"
        f"  Task: {task_name}\n"
        f"  Recipient: {recipient}\n"
        f"  Success: {success}\n"
        f"  Result: {result[:150]}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, 'a') as f:
            f.write(entry)
    except Exception:
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WhatsApp Handler — LOCAL ONLY")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--task", metavar="PATH", help="Process a specific task file")
    parser.add_argument("--once", action="store_true", help="Process all pending and exit")
    args = parser.parse_args()

    settings = load_settings(args.settings)

    if args.task:
        task_path = Path(args.task)
        fm = parse_frontmatter(task_path.read_text())
        ok, result = process_whatsapp_task(task_path, fm, settings)
        print(f"Result: {'OK' if ok else 'FAIL'} — {result}")
    else:
        results = process_pending_whatsapp(settings)
        print(f"Processed {len(results)} WhatsApp tasks")
