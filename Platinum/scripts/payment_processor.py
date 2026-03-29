"""
payment_processor.py — Combined Odoo + Stripe payment processor for Platinum.
Handles /Pending_Approval/payments/ items.
LOCAL ONLY: Payments must never run on the cloud agent.
Routes by payment_type frontmatter: odoo_invoice | stripe_charge | stripe_link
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


def call_mcp_tool(server_path: str, tool_name: str, arguments: dict) -> dict:
    """Call an MCP server tool via subprocess JSON-RPC."""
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
            lines = [l for l in result.stdout.strip().splitlines() if l.strip()]
            if lines:
                return json.loads(lines[-1])
    except Exception as e:
        return {"error": str(e)}
    return {}


def process_odoo_invoice(fm: dict, settings: dict) -> tuple[bool, str]:
    """Process an Odoo invoice via odoo_server MCP."""
    mcp_path = settings.get('mcp_servers', {}).get('odoo', 'mcp_servers/odoo_server.py')

    # Amount check
    guardrails_path = 'config/guardrails.json'
    try:
        with open(guardrails_path) as f:
            guardrails = json.load(f)
        odoo_limit = guardrails.get('payment_thresholds', {}).get('odoo_auto_approve_max', 500)
    except Exception:
        odoo_limit = 500

    amount = float(fm.get('amount', 0))
    if amount > odoo_limit:
        return False, f"Amount ${amount} exceeds Odoo auto-approve limit ${odoo_limit}"

    result = call_mcp_tool(mcp_path, 'create_invoice', {
        'customer_name': fm.get('customer_name', fm.get('customer', '')),
        'amount': amount,
        'description': fm.get('description', fm.get('title', 'Invoice')),
        'currency': fm.get('currency', 'USD'),
    })

    ok = not result.get('error') and not result.get('result', {}).get('isError', True)
    return ok, json.dumps(result)


def process_stripe_charge(fm: dict, settings: dict) -> tuple[bool, str]:
    """Process a Stripe charge via stripe_server MCP."""
    mcp_path = settings.get('mcp_servers', {}).get('stripe', 'mcp_servers/stripe_server.py')

    # Amount check
    guardrails_path = 'config/guardrails.json'
    try:
        with open(guardrails_path) as f:
            guardrails = json.load(f)
        stripe_limit = guardrails.get('payment_thresholds', {}).get('stripe_auto_approve_max', 200)
    except Exception:
        stripe_limit = 200

    # Convert to cents if needed
    amount = float(fm.get('amount', 0))
    amount_cents = int(amount * 100) if amount < 10000 else int(amount)  # Auto-detect cents vs dollars

    stripe_limit_cents = stripe_limit * 100
    if amount_cents > stripe_limit_cents:
        return False, f"Amount ${amount_cents/100:.2f} exceeds Stripe auto-approve limit ${stripe_limit:.2f}"

    result = call_mcp_tool(mcp_path, 'charge_customer', {
        'amount': amount_cents,
        'currency': fm.get('currency', 'usd').lower(),
        'customer_id': fm.get('stripe_customer_id', fm.get('customer_id', '')),
        'description': fm.get('description', fm.get('title', 'Charge')),
    })

    ok = not result.get('error') and not result.get('result', {}).get('isError', True)
    return ok, json.dumps(result)


def process_stripe_link(fm: dict, settings: dict) -> tuple[bool, str]:
    """Create a Stripe payment link via stripe_server MCP."""
    mcp_path = settings.get('mcp_servers', {}).get('stripe', 'mcp_servers/stripe_server.py')

    amount = float(fm.get('amount', 0))
    amount_cents = int(amount * 100) if amount < 10000 else int(amount)

    result = call_mcp_tool(mcp_path, 'create_payment_link', {
        'amount': amount_cents,
        'currency': fm.get('currency', 'usd').lower(),
        'product_name': fm.get('product_name', fm.get('description', 'Service')),
        'quantity': int(fm.get('quantity', 1)),
    })

    ok = not result.get('error') and not result.get('result', {}).get('isError', True)
    return ok, json.dumps(result)


def process_payment_task(task_path: str, settings: dict) -> tuple[bool, str]:
    """
    Main entry point: route payment task by payment_type frontmatter.
    payment_type: odoo_invoice | stripe_charge | stripe_link
    """
    task_path = Path(task_path)
    content = task_path.read_text(encoding='utf-8')
    fm = parse_frontmatter(content)

    # Must be approved
    if fm.get('approved', '').lower() != 'true':
        return False, "Task not approved"

    # Security check
    try:
        from security_enforcer import check_all, load_guardrails
        guardrails = load_guardrails('config/guardrails.json')
        allowed, reason, req_agent = check_all(fm, 'local', content, guardrails)
        if not allowed and req_agent != 'local':
            return False, f"Security blocked: {reason}"
    except ImportError:
        pass

    payment_type = fm.get('payment_type', '').lower()

    if payment_type == 'odoo_invoice':
        success, result = process_odoo_invoice(fm, settings)
    elif payment_type == 'stripe_charge':
        success, result = process_stripe_charge(fm, settings)
    elif payment_type == 'stripe_link':
        success, result = process_stripe_link(fm, settings)
    else:
        # Auto-detect from amount and context
        if float(fm.get('amount', 0)) > 0 and fm.get('stripe_customer_id'):
            success, result = process_stripe_charge(fm, settings)
        elif float(fm.get('amount', 0)) > 0:
            success, result = process_stripe_link(fm, settings)
        else:
            success, result = process_odoo_invoice(fm, settings)

    _log_payment(task_path.name, payment_type, fm.get('amount', '0'), success, result, settings)

    # Move to Done or back
    vault = Path(settings.get('vault_path', 'vault'))
    ts = datetime.now().isoformat()
    if success:
        done_dir = vault / 'Done'
        done_dir.mkdir(exist_ok=True)
        dest = done_dir / task_path.name
        if dest.exists():
            dest = done_dir / f"{task_path.stem}_{ts[:10]}{task_path.suffix}"
        try:
            task_path.rename(dest)
        except Exception:
            pass
    else:
        print(f"[PAYMENT] Failed: {result[:200]}")

    return success, result


def process_all_pending_payments(settings: dict) -> list[tuple[str, bool, str]]:
    """Process all approved payment tasks in /Pending_Approval/payments/."""
    vault = Path(settings.get('vault_path', 'vault'))
    payments_dir = vault / 'Pending_Approval' / 'payments'

    if not payments_dir.exists():
        return []

    results = []
    for task_file in payments_dir.glob("*.md"):
        content = task_file.read_text(encoding='utf-8', errors='ignore')
        fm = parse_frontmatter(content)
        if fm.get('approved', '').lower() != 'true':
            continue

        ok, result = process_payment_task(str(task_file), settings)
        results.append((task_file.name, ok, result))
        print(f"[PAYMENT] {'OK' if ok else 'FAIL'}: {task_file.name}")

    return results


def _log_payment(task_name: str, payment_type: str, amount: str, success: bool, result: str, settings: dict):
    audit_log = settings.get('audit_log', 'vault/audit_log.md')
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: payment_processed\n"
        f"  Source: payment_processor\n"
        f"  Task: {task_name}\n"
        f"  Payment_type: {payment_type}\n"
        f"  Amount: {amount}\n"
        f"  Success: {success}\n"
        f"  Result: {result[:200]}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, 'a') as f:
            f.write(entry)
    except Exception:
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Payment Processor — LOCAL ONLY")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--task", metavar="PATH", help="Process a specific payment task")
    parser.add_argument("--all", action="store_true", help="Process all pending payments")
    args = parser.parse_args()

    settings = load_settings(args.settings)

    if args.task:
        ok, result = process_payment_task(args.task, settings)
        print(f"Result: {'OK' if ok else 'FAIL'} — {result}")
    elif args.all:
        results = process_all_pending_payments(settings)
        print(f"Processed {len(results)} payment tasks")
    else:
        results = process_all_pending_payments(settings)
        print(f"Processed {len(results)} payment tasks")
