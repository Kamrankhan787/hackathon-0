"""
local_agent.py — Platinum Local Agent.
Runs on-demand on local machine. Handles approvals, payments, WhatsApp, execution.
Loop interval: 30s (faster than cloud — on-demand approvals)
SINGLE WRITER: Only this agent writes Dashboard.md.
"""
import os
import sys
import re
import json
import time
import argparse
import subprocess
from pathlib import Path
from datetime import datetime

try:
    import anthropic
    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False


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


def phase_sync_pull(settings_path: str, settings: dict) -> bool:
    """Phase 1: Pull latest vault state from Git."""
    try:
        from vault_sync import sync_pull, load_sync_config
        sync_config = load_sync_config(settings_path)
        vault_path = settings.get('vault_path', 'vault')
        ok, msg = sync_pull(vault_path, sync_config)
        if ok:
            print(f"[LOCAL] Sync pull: {msg}")
        else:
            print(f"[LOCAL] Sync pull failed (offline?): {msg}")
        return ok
    except Exception as e:
        print(f"[LOCAL] Sync pull error: {e}")
        return False


def phase_scan(settings: dict) -> list[tuple[str, str, dict]]:
    """
    Phase 2: Scan /Pending_Approval/<domain>/ for approved: true files.
    Returns list of (domain, filepath, frontmatter).
    """
    vault = Path(settings.get('vault_path', 'vault'))
    pa_folders = settings.get('vault_folders', {}).get('pending_approval', {})
    approved_tasks = []

    for domain, folder_path in pa_folders.items():
        folder = Path(folder_path)
        if not folder.exists():
            continue
        for task_file in folder.glob("*.md"):
            content = task_file.read_text(encoding='utf-8', errors='ignore')
            fm = parse_frontmatter(content)
            if fm.get('approved', '').lower() == 'true':
                approved_tasks.append((domain, str(task_file), fm))

    return approved_tasks


def phase_claim(task_path: str, settings: dict) -> tuple[bool, str]:
    """Phase 3: Claim task for local agent."""
    try:
        from agent_coordination import claim_task
        return claim_task(task_path, 'local', settings)
    except ImportError:
        # Fallback: just return the path as-is
        return True, task_path


def phase_execute(domain: str, task_path: str, fm: dict, settings: dict) -> tuple[bool, str]:
    """
    Phase 4: Execute approved task via appropriate handler.
    Routes by domain: email→MCP, whatsapp→handler, payments→processor.
    """
    # Security check first
    try:
        from security_enforcer import check_all, load_guardrails
        content = Path(task_path).read_text(encoding='utf-8')
        guardrails = load_guardrails('config/guardrails.json')
        allowed, reason, req_agent = check_all(fm, 'local', content, guardrails)
        if not allowed:
            print(f"[LOCAL] Security block: {reason}")
            return False, f"Security: {reason}"
    except ImportError:
        pass

    task_type = fm.get('task_type', '').lower()

    if domain in ('payments', 'finance') or 'payment' in task_type:
        return _execute_payment(task_path, fm, settings)
    elif domain == 'whatsapp' or 'whatsapp' in task_type:
        return _execute_whatsapp(task_path, fm, settings)
    elif domain == 'email' or 'email' in task_type or 'reply' in task_type:
        return _execute_email(task_path, fm, settings)
    elif domain == 'social' or 'social' in task_type:
        return _execute_social(task_path, fm, settings)
    else:
        return _execute_generic(task_path, fm, settings)


def _execute_email(task_path: str, fm: dict, settings: dict) -> tuple[bool, str]:
    """Execute email send via email MCP server."""
    mcp_path = settings.get('mcp_servers', {}).get('email', 'mcp_servers/email_server.py')
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "send_email",
            "arguments": {
                "to": fm.get('to', fm.get('from', '')),
                "subject": f"Re: {fm.get('subject', fm.get('title', ''))}",
                "body": _extract_draft_body(task_path),
                "reply_to": fm.get('message_id', ''),
            }
        }
    }
    result = _call_mcp(mcp_path, request)
    ok = result.get('result', {}).get('isError', True) == False
    return ok, json.dumps(result.get('result', {}))


def _execute_payment(task_path: str, fm: dict, settings: dict) -> tuple[bool, str]:
    """Execute payment via payment_processor."""
    try:
        result = subprocess.run(
            [sys.executable, "scripts/payment_processor.py",
             "--settings", "config/settings.json",
             "--task", task_path],
            capture_output=True, text=True, timeout=60
        )
        return result.returncode == 0, result.stdout or result.stderr
    except Exception as e:
        return False, str(e)


def _execute_whatsapp(task_path: str, fm: dict, settings: dict) -> tuple[bool, str]:
    """Execute WhatsApp message via whatsapp_handler."""
    try:
        result = subprocess.run(
            [sys.executable, "scripts/whatsapp_handler.py",
             "--settings", "config/settings.json",
             "--task", task_path],
            capture_output=True, text=True, timeout=60
        )
        return result.returncode == 0, result.stdout or result.stderr
    except Exception as e:
        return False, str(e)


def _execute_social(task_path: str, fm: dict, settings: dict) -> tuple[bool, str]:
    """Execute social post via social MCP server."""
    mcp_path = settings.get('mcp_servers', {}).get('social', 'mcp_servers/social_server.py')
    platform = fm.get('platform', 'linkedin')
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": f"post_{platform}",
            "arguments": {
                "content": _extract_draft_body(task_path),
                "media_url": fm.get('media_url', ''),
            }
        }
    }
    result = _call_mcp(mcp_path, request)
    ok = result.get('result', {}).get('isError', True) == False
    return ok, json.dumps(result.get('result', {}))


def _execute_generic(task_path: str, fm: dict, settings: dict) -> tuple[bool, str]:
    """Generic execution — log and mark done."""
    print(f"[LOCAL] Generic execution: {Path(task_path).name}")
    return True, "Marked as done (no specific handler)"


def _extract_draft_body(task_path: str) -> str:
    """Extract the draft body from a task file."""
    content = Path(task_path).read_text(encoding='utf-8')
    # Skip frontmatter
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end != -1:
            return content[end + 4:].strip()
    return content.strip()


def _call_mcp(server_path: str, request: dict) -> dict:
    """Call an MCP server via subprocess."""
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


def phase_log_dashboard(actions: list[dict], settings: dict):
    """
    Phase 5: Update Dashboard.md (LOCAL AGENT IS SINGLE WRITER).
    """
    vault = Path(settings.get('vault_path', 'vault'))
    dashboard = vault / 'Dashboard.md'

    if not dashboard.exists():
        return

    content = dashboard.read_text(encoding='utf-8')
    ts = datetime.now().isoformat()

    # Update last_updated
    content = re.sub(r'last_updated:.*', f'last_updated: {ts}', content)
    content = re.sub(r'writer:.*', 'writer: local_agent', content)

    # Update recent actions section
    action_lines = []
    for a in actions[-5:]:
        status_icon = "✓" if a.get('success') else "✗"
        action_lines.append(f"- {status_icon} [{a.get('ts', ts[:16])}] {a.get('domain', '?')}: {a.get('result', '')[:80]}")

    if action_lines:
        actions_block = "\n".join(action_lines)
        if "## Recent Actions" in content:
            content = re.sub(
                r'## Recent Actions\n.*?(?=\n## |\Z)',
                f"## Recent Actions\n\n{actions_block}\n\n",
                content,
                flags=re.DOTALL
            )

    dashboard.write_text(content, encoding='utf-8')


def phase_sync_push(settings_path: str, settings: dict, message: str):
    """Phase 6: Push vault changes after execution."""
    try:
        from vault_sync import sync_push, load_sync_config
        sync_config = load_sync_config(settings_path)
        vault_path = settings.get('vault_path', 'vault')
        ok, msg = sync_push(vault_path, message, "local", sync_config)
        print(f"[LOCAL] Sync push: {'OK' if ok else 'FAIL'} — {msg}")
    except Exception as e:
        print(f"[LOCAL] Sync push error: {e}")


def _log_execution(domain: str, task_name: str, success: bool, result: str, settings: dict):
    audit_log = settings.get('audit_log', 'vault/audit_log.md')
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: local_agent_execution\n"
        f"  Source: local_agent\n"
        f"  Domain: {domain}\n"
        f"  Task: {task_name}\n"
        f"  Success: {success}\n"
        f"  Result: {result[:200]}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, 'a') as f:
            f.write(entry)
    except Exception:
        pass


def run_loop(settings_path: str, max_iterations: int = 0):
    """Main local agent loop."""
    settings = load_settings(settings_path)
    interval = settings.get('agents', {}).get('local', {}).get('loop_interval', 30)
    iteration = 0

    print(f"[LOCAL] Local Agent started (interval: {interval}s)")

    while True:
        iteration += 1
        print(f"\n[LOCAL] === Iteration {iteration} @ {datetime.now().isoformat()} ===")
        actions = []

        try:
            # Phase 1: SYNC PULL
            phase_sync_pull(settings_path, settings)

            # Phase 2: SCAN for approved tasks
            approved = phase_scan(settings)
            print(f"[LOCAL] Found {len(approved)} approved tasks")

            for domain, task_path, fm in approved:
                task_name = Path(task_path).name
                print(f"[LOCAL] Processing: {task_name} ({domain})")

                # Phase 3: CLAIM
                ok, claimed_path = phase_claim(task_path, settings)
                if not ok:
                    print(f"[LOCAL] Claim failed: {claimed_path}")
                    continue

                # Phase 4: EXECUTE
                success, result = phase_execute(domain, claimed_path, fm, settings)
                ts = datetime.now().isoformat()
                print(f"[LOCAL] Execute: {'OK' if success else 'FAIL'} — {result[:100]}")

                # Move to Done
                vault = Path(settings.get('vault_path', 'vault'))
                done_dir = vault / 'Done'
                done_dir.mkdir(exist_ok=True)
                try:
                    claimed = Path(claimed_path)
                    if claimed.exists():
                        claimed.rename(done_dir / claimed.name)
                except Exception as e:
                    print(f"[LOCAL] Move to Done failed: {e}")

                _log_execution(domain, task_name, success, result, settings)
                actions.append({
                    'ts': ts[:16],
                    'domain': domain,
                    'task': task_name,
                    'success': success,
                    'result': result[:100],
                })

            # Phase 5: LOG DASHBOARD (single writer)
            if actions:
                phase_log_dashboard(actions, settings)

            # Phase 6: SYNC PUSH
            if actions:
                phase_sync_push(settings_path, settings, f"local execution: {len(actions)} tasks")

        except Exception as e:
            print(f"[LOCAL] Loop error: {e}")
            import traceback
            traceback.print_exc()

        if max_iterations and iteration >= max_iterations:
            print(f"[LOCAL] Reached max iterations ({max_iterations}), stopping")
            break

        time.sleep(interval)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local Agent — Platinum tier")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--once", action="store_true", help="Run one iteration and exit")
    parser.add_argument("--max-iterations", type=int, default=0)
    args = parser.parse_args()

    run_loop(args.settings, max_iterations=1 if args.once else args.max_iterations)
