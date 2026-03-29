"""
Odoo Watcher — Gold Tier Digital FTE
Polls Odoo CE XMLRPC for new invoices, payments, and overdue items.
Creates YAML-frontmatter .md tasks in /Finance_Queue.

Requires:
  ODOO_URL in .env        (e.g. http://localhost:8069)
  ODOO_DB in .env         (e.g. odoo)
  ODOO_USER in .env       (e.g. admin)
  ODOO_PASSWORD in .env   (e.g. admin)
"""

import hashlib
import json
import logging
import os
import time
import xmlrpc.client
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

ODOO_URL = os.getenv("ODOO_URL", "http://localhost:8069")
ODOO_DB = os.getenv("ODOO_DB", "odoo")
ODOO_USER = os.getenv("ODOO_USER", "admin")
ODOO_PASSWORD = os.getenv("ODOO_PASSWORD", "admin")


# ── XMLRPC connection ─────────────────────────────────────────────────────────

def get_odoo_connection(url: str, db: str, user: str, password: str) -> tuple:
    """Returns (uid, models_proxy). Raises on auth failure."""
    common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common", allow_none=True)
    uid = common.authenticate(db, user, password, {})
    if not uid:
        raise ValueError(f"Odoo authentication failed for user '{user}' on db '{db}'")
    models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object", allow_none=True)
    return uid, models


def odoo_search_read(models, db: str, uid: int, password: str,
                     model: str, domain: list, fields: list, limit: int = 50) -> list:
    return models.execute_kw(
        db, uid, password,
        model, "search_read",
        [domain],
        {"fields": fields, "limit": limit}
    )


# ── Deduplication ─────────────────────────────────────────────────────────────

def load_seen_ids(seen_file: Path) -> set:
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen_ids(seen_file: Path, seen: set):
    seen_file.write_text(json.dumps(list(seen), indent=2))


# ── Priority scoring ──────────────────────────────────────────────────────────

def assess_invoice_priority(invoice: dict, overdue_threshold_days: int) -> tuple[str, float]:
    """Returns (priority, confidence) for an invoice item."""
    state = invoice.get("payment_state", "not_paid")
    amount = float(invoice.get("amount_total", 0))
    invoice_date_due = invoice.get("invoice_date_due", "")

    # Check overdue
    if invoice_date_due:
        try:
            due_date = datetime.strptime(invoice_date_due, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            days_overdue = (datetime.now(timezone.utc) - due_date).days
            if days_overdue > overdue_threshold_days:
                return "URGENT", 0.95
            if days_overdue > 0:
                return "HIGH", 0.90
        except ValueError:
            pass

    if amount > 5000:
        return "HIGH", 0.88
    if amount > 1000:
        return "MEDIUM", 0.82

    return "LOW", 0.75


# ── Task file builder ─────────────────────────────────────────────────────────

def build_invoice_task(invoice: dict, priority: str, confidence: float) -> str:
    now = datetime.now(timezone.utc).isoformat()
    inv_id = invoice.get("id", "")
    name = invoice.get("name", "")
    partner = invoice.get("partner_id", ["", "Unknown"])
    partner_name = partner[1] if isinstance(partner, list) else str(partner)
    amount = invoice.get("amount_total", 0)
    currency = invoice.get("currency_id", ["", "USD"])
    currency_name = currency[1] if isinstance(currency, list) else "USD"
    state = invoice.get("payment_state", "not_paid")
    invoice_date = invoice.get("invoice_date", "")
    due_date = invoice.get("invoice_date_due", "")
    move_type = invoice.get("move_type", "out_invoice")

    type_label = {
        "out_invoice": "Customer Invoice",
        "in_invoice": "Vendor Bill",
        "out_refund": "Credit Note",
        "in_refund": "Vendor Refund"
    }.get(move_type, move_type)

    return f"""---
id: odoo_{inv_id}
source: odoo
channel: odoo_finance
invoice_name: {name}
partner: {partner_name}
amount: {amount}
currency: {currency_name}
payment_state: {state}
invoice_date: {invoice_date}
due_date: {due_date}
type: {type_label}
priority: {priority}
confidence: {confidence:.2f}
status: inbox
created: {now}
tags: [odoo, finance, invoice, {priority.lower()}]
---

## {type_label}: {name}

**Partner:** {partner_name}
**Amount:** {currency_name} {amount:,.2f}
**Invoice Date:** {invoice_date}
**Due Date:** {due_date}
**Payment State:** {state.replace("_", " ").title()}

## Suggested Action

{"⚠️ OVERDUE — Immediate follow-up required." if priority == "URGENT"
 else "Follow up on payment — HIGH priority." if priority == "HIGH"
 else "Monitor payment status." if priority == "MEDIUM"
 else "Track for records — low priority."}
"""


def build_payment_task(payment: dict) -> str:
    now = datetime.now(timezone.utc).isoformat()
    pay_id = payment.get("id", "")
    name = payment.get("name", "")
    partner = payment.get("partner_id", ["", "Unknown"])
    partner_name = partner[1] if isinstance(partner, list) else str(partner)
    amount = payment.get("amount", 0)
    currency = payment.get("currency_id", ["", "USD"])
    currency_name = currency[1] if isinstance(currency, list) else "USD"
    payment_date = payment.get("date", "")
    payment_type = payment.get("payment_type", "inbound")

    direction = "Received from" if payment_type == "inbound" else "Paid to"

    return f"""---
id: odoo_pay_{pay_id}
source: odoo
channel: odoo_finance
payment_name: {name}
partner: {partner_name}
amount: {amount}
currency: {currency_name}
payment_date: {payment_date}
payment_type: {payment_type}
priority: MEDIUM
confidence: 0.90
status: inbox
created: {now}
tags: [odoo, finance, payment]
---

## Payment: {name}

**{direction}:** {partner_name}
**Amount:** {currency_name} {amount:,.2f}
**Date:** {payment_date}
**Type:** {payment_type.title()}

## Action

Log payment in CRM and update invoice status if applicable.
"""


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


# ── Audit log ─────────────────────────────────────────────────────────────────

def append_audit(audit_log: Path, item_id: str, item_type: str, priority: str, result: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: odoo_intake\n"
        f"  Item ID: {item_id}\n"
        f"  Type: {item_type}\n"
        f"  Priority assigned: {priority}\n"
        f"  Result: {result}\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Main poll ─────────────────────────────────────────────────────────────────

def poll_odoo(settings: dict):
    finance_path = Path(settings["vault"]["finance_queue"])
    audit_log = Path(settings["vault"]["audit_log"])
    vault_path = Path(settings["vault"]["path"])
    seen_file = vault_path / ".seen_odoo.json"
    odoo_cfg = settings.get("odoo", {})
    channel_cfg = settings["channels"]["odoo"]

    url = odoo_cfg.get("url", ODOO_URL)
    db = odoo_cfg.get("db", ODOO_DB)
    user = odoo_cfg.get("user", ODOO_USER)
    password = ODOO_PASSWORD
    overdue_threshold = odoo_cfg.get("overdue_threshold_days", 30)

    finance_path.mkdir(parents=True, exist_ok=True)

    if not password:
        log.error("ODOO_PASSWORD not set. Skipping Odoo poll.")
        return 0

    try:
        uid, models = get_odoo_connection(url, db, user, password)
    except Exception as e:
        log.error("Odoo connection failed: %s", e)
        return 0

    seen = load_seen_ids(seen_file)
    total = 0
    monitor = channel_cfg.get("monitor", ["invoices", "overdue"])

    # Poll invoices (unpaid customer invoices)
    if "invoices" in monitor or "overdue" in monitor:
        try:
            invoices = odoo_search_read(
                models, db, uid, password,
                "account.move",
                [["move_type", "=", "out_invoice"],
                 ["payment_state", "in", ["not_paid", "partial"]],
                 ["state", "=", "posted"]],
                ["id", "name", "partner_id", "amount_total", "currency_id",
                 "payment_state", "invoice_date", "invoice_date_due", "move_type"],
                limit=50
            )
        except Exception as e:
            log.error("Odoo invoice query failed: %s", e)
            invoices = []

        for inv in invoices:
            inv_key = f"inv_{inv['id']}"
            if inv_key in seen:
                continue

            priority, confidence = assess_invoice_priority(inv, overdue_threshold)
            content = build_invoice_task(inv, priority, confidence)
            safe_name = sanitize_filename(f"[{priority}]_invoice_{inv.get('name', str(inv['id']))}")
            task_file = finance_path / f"{safe_name}.md"
            if task_file.exists():
                h = hashlib.md5(str(inv["id"]).encode()).hexdigest()[:6]
                task_file = finance_path / f"{safe_name}_{h}.md"

            task_file.write_text(content, encoding="utf-8")
            seen.add(inv_key)
            total += 1
            append_audit(audit_log, inv_key, "invoice", priority, f"created {task_file.name}")
            log.info("Finance_Queue ← [%s] Invoice %s (%.2f) — %s",
                     priority, inv.get("name", ""), float(inv.get("amount_total", 0)),
                     inv.get("partner_id", ["", "Unknown"])[1])

    # Poll recent payments
    if "payments" in monitor:
        try:
            payments = odoo_search_read(
                models, db, uid, password,
                "account.payment",
                [["state", "=", "posted"]],
                ["id", "name", "partner_id", "amount", "currency_id", "date", "payment_type"],
                limit=20
            )
        except Exception as e:
            log.error("Odoo payments query failed: %s", e)
            payments = []

        for pay in payments:
            pay_key = f"pay_{pay['id']}"
            if pay_key in seen:
                continue

            content = build_payment_task(pay)
            safe_name = sanitize_filename(f"payment_{pay.get('name', str(pay['id']))}")
            task_file = finance_path / f"{safe_name}.md"
            if task_file.exists():
                h = hashlib.md5(str(pay["id"]).encode()).hexdigest()[:6]
                task_file = finance_path / f"{safe_name}_{h}.md"

            task_file.write_text(content, encoding="utf-8")
            seen.add(pay_key)
            total += 1
            append_audit(audit_log, pay_key, "payment", "MEDIUM", f"created {task_file.name}")
            log.info("Finance_Queue ← Payment %s from %s",
                     pay.get("name", ""), pay.get("partner_id", ["", "Unknown"])[1])

    save_seen_ids(seen_file, seen)
    log.info("Odoo poll complete: %d new item(s)", total)
    return total


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Odoo Watcher — Gold Tier")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.once:
        count = poll_odoo(settings)
        print(f"Done. {count} new item(s) added to Finance_Queue.")
    else:
        interval = settings["channels"]["odoo"]["poll_interval_seconds"]
        print(f"Odoo watcher running (poll every {interval}s). Ctrl+C to stop.")
        while True:
            try:
                poll_odoo(settings)
            except Exception as e:
                log.error("Poll failed: %s", e)
            time.sleep(interval)
