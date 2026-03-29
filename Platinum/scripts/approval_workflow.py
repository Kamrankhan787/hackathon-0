"""
approval_workflow.py — Domain-subfolder-aware approval workflow for Platinum.
Scans /Pending_Approval/<domain>/ for approved/rejected tasks.
After approve: claim → execute via MCP → move to /Done
After reject: move back to /Needs_Action/<domain>/ with rejection note
"""
import os
import sys
import re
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


def write_frontmatter(content: str, updates: dict) -> str:
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end != -1:
            block = content[3:end].strip()
            existing = {}
            lines = []
            for line in block.splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    existing[k.strip()] = line
                else:
                    lines.append(line)
            for key, val in updates.items():
                existing[key] = f"{key}: {val}"
            new_block = "\n".join(existing.values())
            return f"---\n{new_block}\n---{content[end+4:]}"
    new_fm = "\n".join(f"{k}: {v}" for k, v in updates.items())
    return f"---\n{new_fm}\n---\n\n{content}"


def call_mcp_tool(server_path: str, tool_name: str, arguments: dict) -> dict:
    """Call an MCP tool via subprocess JSON-RPC."""
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments}
    }
    try:
        result = subprocess.run(
            [sys.executable, server_path, "--mcp"],
            input=json.dumps(request),
            capture_output=True, text=True, timeout=30
        )
        if result.stdout:
            return json.loads(result.stdout.strip().splitlines()[-1])
    except Exception as e:
        return {"error": str(e)}
    return {}


def execute_approved_task(task_path: Path, domain: str, fm: dict, settings: dict) -> tuple[bool, str]:
    """Execute an approved task based on domain and task_type."""
    # Security enforcer check
    try:
        from security_enforcer import check_all, load_guardrails
        content = task_path.read_text(encoding='utf-8')
        guardrails = load_guardrails('config/guardrails.json')
        allowed, reason, _ = check_all(fm, 'local', content, guardrails)
        if not allowed:
            return False, f"Security blocked: {reason}"
    except ImportError:
        pass

    task_type = fm.get('task_type', '').lower()
    mcp_servers = settings.get('mcp_servers', {})

    if domain == 'email' or 'reply' in task_type:
        content = task_path.read_text(encoding='utf-8')
        body_start = content.find("---", 3)
        body = content[body_start + 3:].strip() if body_start > 0 else content
        result = call_mcp_tool(
            mcp_servers.get('email', 'mcp_servers/email_server.py'),
            'send_email',
            {
                'to': fm.get('to', fm.get('from', '')),
                'subject': f"Re: {fm.get('subject', fm.get('title', ''))}",
                'body': body[:3000],
            }
        )
        ok = not result.get('result', {}).get('isError', True)
        return ok, json.dumps(result)

    elif domain == 'social' or 'social' in task_type:
        platform = fm.get('platform', 'linkedin')
        content = task_path.read_text(encoding='utf-8')
        result = call_mcp_tool(
            mcp_servers.get('social', 'mcp_servers/social_server.py'),
            f'post_{platform}',
            {'content': content[-1000:]}
        )
        ok = not result.get('result', {}).get('isError', True)
        return ok, json.dumps(result)

    elif domain == 'payments' or 'payment' in task_type:
        # Delegate to payment_processor
        try:
            proc = subprocess.run(
                [sys.executable, 'scripts/payment_processor.py',
                 '--settings', 'config/settings.json',
                 '--task', str(task_path)],
                capture_output=True, text=True, timeout=60
            )
            return proc.returncode == 0, proc.stdout or proc.stderr
        except Exception as e:
            return False, str(e)

    elif domain == 'whatsapp' or 'whatsapp' in task_type:
        try:
            proc = subprocess.run(
                [sys.executable, 'scripts/whatsapp_handler.py',
                 '--settings', 'config/settings.json',
                 '--task', str(task_path)],
                capture_output=True, text=True, timeout=60
            )
            return proc.returncode == 0, proc.stdout or proc.stderr
        except Exception as e:
            return False, str(e)

    return True, "Task acknowledged (no MCP handler)"


def process_pending_approvals(settings: dict) -> tuple[int, int]:
    """
    Scan all /Pending_Approval/<domain>/ folders.
    approved: true → execute + move to /Done
    approved: false (explicit rejection note) → move to /Needs_Action/<domain>/
    Returns (approved_count, rejected_count)
    """
    vault = Path(settings.get('vault_path', 'vault'))
    pa_folders = settings.get('vault_folders', {}).get('pending_approval', {})
    na_folders = settings.get('vault_folders', {}).get('needs_action', {})

    approved_count = 0
    rejected_count = 0

    for domain, folder_path in pa_folders.items():
        folder = Path(folder_path)
        if not folder.exists():
            continue

        for task_file in list(folder.glob("*.md")):
            content = task_file.read_text(encoding='utf-8', errors='ignore')
            fm = parse_frontmatter(content)

            if fm.get('approved', '').lower() == 'true':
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
                success, result = execute_approved_task(claimed_path, domain, fm, settings)
                ts = datetime.now().isoformat()

                if success:
                    # Move to Done
                    done_dir = vault / 'Done'
                    done_dir.mkdir(exist_ok=True)
                    dest = done_dir / claimed_path.name
                    if dest.exists():
                        dest = done_dir / f"{claimed_path.stem}_{ts[:10]}{claimed_path.suffix}"
                    try:
                        claimed_path.rename(dest)
                    except Exception:
                        pass
                    approved_count += 1
                    print(f"[APPROVAL] Executed + Done: {task_file.name}")
                else:
                    # Move back to Needs_Action with error
                    na_path = na_folders.get(domain, f'vault/Needs_Action/{domain}')
                    na_dir = Path(na_path)
                    na_dir.mkdir(parents=True, exist_ok=True)
                    # Add rejection note to frontmatter
                    updated = write_frontmatter(claimed_path.read_text(), {
                        'approved': 'false',
                        'execution_error': result[:200].replace('\n', ' '),
                        'returned_at': ts,
                    })
                    claimed_path.write_text(updated)
                    try:
                        claimed_path.rename(na_dir / claimed_path.name)
                    except Exception:
                        pass
                    print(f"[APPROVAL] Execution failed, returned: {task_file.name}")

                _log_approval(domain, task_file.name, success, result, settings)

            elif fm.get('rejected', '').lower() == 'true' or fm.get('approved', '').lower() == 'rejected':
                # Move to Needs_Action with rejection note
                na_path = na_folders.get(domain, f'vault/Needs_Action/{domain}')
                na_dir = Path(na_path)
                na_dir.mkdir(parents=True, exist_ok=True)
                ts = datetime.now().isoformat()
                updated = write_frontmatter(content, {
                    'rejected': 'true',
                    'rejection_reason': fm.get('rejection_reason', 'Human rejected'),
                    'rejected_at': ts,
                })
                task_file.write_text(updated)
                try:
                    task_file.rename(na_dir / task_file.name)
                except Exception:
                    pass
                rejected_count += 1
                print(f"[APPROVAL] Rejected + returned: {task_file.name}")

    return approved_count, rejected_count


def _log_approval(domain: str, task_name: str, success: bool, result: str, settings: dict):
    audit_log = settings.get('audit_log', 'vault/audit_log.md')
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: task_approved_executed\n"
        f"  Source: approval_workflow\n"
        f"  Domain: {domain}\n"
        f"  Task: {task_name}\n"
        f"  Success: {success}\n"
        f"  Result: {result[:150]}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, 'a') as f:
            f.write(entry)
    except Exception:
        pass


def run_watcher(settings_path: str):
    import time
    settings = load_settings(settings_path)
    print("[APPROVAL] Approval workflow watcher started")
    while True:
        try:
            approved, rejected = process_pending_approvals(settings)
            if approved or rejected:
                print(f"[APPROVAL] Processed: {approved} approved, {rejected} rejected")
        except Exception as e:
            print(f"[APPROVAL] Error: {e}")
        time.sleep(30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Approval Workflow — Platinum tier")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--once", action="store_true", help="Process once and exit")
    parser.add_argument("--watch", action="store_true", help="Watch continuously")
    args = parser.parse_args()

    settings = load_settings(args.settings)
    if args.once:
        approved, rejected = process_pending_approvals(settings)
        print(f"Processed: {approved} approved, {rejected} rejected")
    elif args.watch:
        run_watcher(args.settings)
    else:
        run_watcher(args.settings)
