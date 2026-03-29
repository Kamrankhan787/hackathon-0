"""
Odoo MCP Server — Gold Tier Digital FTE
Exposes Odoo financial operations as MCP tools that Claude Code can call.

Tools provided:
  - create_invoice(partner, amount, description, due_date)
  - get_outstanding_invoices()
  - get_financial_summary()
  - log_payment(invoice_id, amount, payment_date)
  - get_expense_report(date_from, date_to)
  - create_customer(name, email, phone)
  - update_deal_stage(lead_id, stage_name)

MCP transport: stdio (JSON-RPC 2.0)

Run directly for CLI use:
  python odoo_server.py --get-outstanding
  python odoo_server.py --financial-summary

Or register in CLAUDE.md as an MCP server.
"""

import json
import logging
import os
import sys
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


# ── Odoo connection ───────────────────────────────────────────────────────────

def get_connection():
    common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common", allow_none=True)
    uid = common.authenticate(ODOO_DB, ODOO_USER, ODOO_PASSWORD, {})
    if not uid:
        raise ValueError("Odoo authentication failed")
    models = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/object", allow_none=True)
    return uid, models


def execute(models, model: str, method: str, *args, **kwargs):
    return models.execute_kw(ODOO_DB, _uid(), ODOO_PASSWORD, model, method, list(args), kwargs)


_uid_cache = None


def _uid():
    global _uid_cache
    if _uid_cache is None:
        common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common", allow_none=True)
        _uid_cache = common.authenticate(ODOO_DB, ODOO_USER, ODOO_PASSWORD, {})
    return _uid_cache


def get_models():
    return xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/object", allow_none=True)


# ── Tool implementations ──────────────────────────────────────────────────────

def create_invoice(partner_name: str, amount: float, description: str,
                   due_date: str = None) -> dict:
    """Create a customer invoice in Odoo."""
    try:
        uid, models = get_connection()

        # Find or create partner
        partner_ids = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "res.partner", "search",
            [[["name", "ilike", partner_name]]]
        )
        if not partner_ids:
            partner_id = models.execute_kw(
                ODOO_DB, uid, ODOO_PASSWORD,
                "res.partner", "create",
                [{"name": partner_name, "customer_rank": 1}]
            )
        else:
            partner_id = partner_ids[0]

        invoice_vals = {
            "move_type": "out_invoice",
            "partner_id": partner_id,
            "invoice_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "invoice_line_ids": [(0, 0, {
                "name": description,
                "quantity": 1.0,
                "price_unit": amount,
            })]
        }
        if due_date:
            invoice_vals["invoice_date_due"] = due_date

        invoice_id = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "create", [invoice_vals]
        )
        # Post (confirm) the invoice
        models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "action_post", [[invoice_id]]
        )

        return {
            "success": True,
            "invoice_id": invoice_id,
            "partner": partner_name,
            "amount": amount,
            "message": f"Invoice #{invoice_id} created for {partner_name} — {amount:.2f}"
        }
    except Exception as e:
        log.error("create_invoice failed: %s", e)
        return {"success": False, "error": str(e)}


def get_outstanding_invoices() -> dict:
    """Get all unpaid/overdue customer invoices."""
    try:
        uid, models = get_connection()
        invoices = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "search_read",
            [[["move_type", "=", "out_invoice"],
              ["payment_state", "in", ["not_paid", "partial"]],
              ["state", "=", "posted"]]],
            {"fields": ["name", "partner_id", "amount_total", "amount_residual",
                        "invoice_date_due", "payment_state"], "limit": 50}
        )

        total_outstanding = sum(float(inv.get("amount_residual", 0)) for inv in invoices)

        now = datetime.now(timezone.utc)
        overdue = []
        upcoming = []
        for inv in invoices:
            due = inv.get("invoice_date_due")
            if due:
                try:
                    due_dt = datetime.strptime(due, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    if due_dt < now:
                        overdue.append(inv)
                    else:
                        upcoming.append(inv)
                except ValueError:
                    upcoming.append(inv)
            else:
                upcoming.append(inv)

        return {
            "success": True,
            "total_outstanding": total_outstanding,
            "overdue_count": len(overdue),
            "upcoming_count": len(upcoming),
            "overdue": overdue,
            "upcoming": upcoming
        }
    except Exception as e:
        log.error("get_outstanding_invoices failed: %s", e)
        return {"success": False, "error": str(e)}


def get_financial_summary() -> dict:
    """Get month-to-date P&L summary."""
    try:
        uid, models = get_connection()
        now = datetime.now(timezone.utc)
        month_start = now.strftime("%Y-%m-01")
        today = now.strftime("%Y-%m-%d")

        # Revenue (posted out_invoices this month)
        revenue_invoices = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "search_read",
            [[["move_type", "=", "out_invoice"],
              ["state", "=", "posted"],
              ["invoice_date", ">=", month_start],
              ["invoice_date", "<=", today]]],
            {"fields": ["amount_total", "amount_residual", "payment_state"]}
        )
        total_revenue = sum(float(inv.get("amount_total", 0)) for inv in revenue_invoices)
        total_received = sum(
            float(inv.get("amount_total", 0)) - float(inv.get("amount_residual", 0))
            for inv in revenue_invoices
        )

        # Expenses (posted in_invoices this month)
        expense_invoices = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "search_read",
            [[["move_type", "=", "in_invoice"],
              ["state", "=", "posted"],
              ["invoice_date", ">=", month_start],
              ["invoice_date", "<=", today]]],
            {"fields": ["amount_total"]}
        )
        total_expenses = sum(float(inv.get("amount_total", 0)) for inv in expense_invoices)

        # Outstanding invoices
        outstanding = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "search_read",
            [[["move_type", "=", "out_invoice"],
              ["payment_state", "in", ["not_paid", "partial"]],
              ["state", "=", "posted"]]],
            {"fields": ["amount_residual"]}
        )
        total_outstanding = sum(float(inv.get("amount_residual", 0)) for inv in outstanding)

        return {
            "success": True,
            "period": f"{month_start} to {today}",
            "total_revenue_mtd": total_revenue,
            "total_received_mtd": total_received,
            "total_expenses_mtd": total_expenses,
            "net_profit_mtd": total_revenue - total_expenses,
            "total_outstanding": total_outstanding,
            "invoice_count": len(revenue_invoices),
            "expense_count": len(expense_invoices),
            "outstanding_invoice_count": len(outstanding)
        }
    except Exception as e:
        log.error("get_financial_summary failed: %s", e)
        return {"success": False, "error": str(e)}


def log_payment(invoice_id: int, amount: float, payment_date: str = None) -> dict:
    """Register a payment against an invoice."""
    try:
        uid, models = get_connection()
        if not payment_date:
            payment_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        payment_vals = {
            "amount": amount,
            "date": payment_date,
        }

        # Use the register_payment wizard
        invoice_data = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "read",
            [[invoice_id]],
            {"fields": ["name", "partner_id", "amount_residual"]}
        )
        if not invoice_data:
            return {"success": False, "error": f"Invoice {invoice_id} not found"}

        # Create payment directly
        journal_ids = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.journal", "search",
            [[["type", "=", "bank"]]],
            {"limit": 1}
        )
        journal_id = journal_ids[0] if journal_ids else False

        payment_id = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.payment", "create",
            [{
                "payment_type": "inbound",
                "partner_type": "customer",
                "partner_id": invoice_data[0]["partner_id"][0],
                "amount": amount,
                "date": payment_date,
                "journal_id": journal_id,
            }]
        )
        models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.payment", "action_post",
            [[payment_id]]
        )

        return {
            "success": True,
            "payment_id": payment_id,
            "invoice_id": invoice_id,
            "amount": amount,
            "date": payment_date,
            "message": f"Payment of {amount:.2f} logged for invoice #{invoice_id}"
        }
    except Exception as e:
        log.error("log_payment failed: %s", e)
        return {"success": False, "error": str(e)}


def get_expense_report(date_from: str, date_to: str) -> dict:
    """Get expense breakdown for a date range."""
    try:
        uid, models = get_connection()
        expenses = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "account.move", "search_read",
            [[["move_type", "=", "in_invoice"],
              ["state", "=", "posted"],
              ["invoice_date", ">=", date_from],
              ["invoice_date", "<=", date_to]]],
            {"fields": ["name", "partner_id", "amount_total", "invoice_date",
                        "invoice_line_ids"]}
        )

        total = sum(float(e.get("amount_total", 0)) for e in expenses)

        return {
            "success": True,
            "period": f"{date_from} to {date_to}",
            "total_expenses": total,
            "expense_count": len(expenses),
            "expenses": expenses
        }
    except Exception as e:
        log.error("get_expense_report failed: %s", e)
        return {"success": False, "error": str(e)}


def create_customer(name: str, email: str = "", phone: str = "") -> dict:
    """Create a new customer contact in Odoo."""
    try:
        uid, models = get_connection()
        vals = {"name": name, "customer_rank": 1}
        if email:
            vals["email"] = email
        if phone:
            vals["phone"] = phone

        partner_id = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "res.partner", "create", [vals]
        )
        return {
            "success": True,
            "partner_id": partner_id,
            "name": name,
            "message": f"Customer '{name}' created (ID: {partner_id})"
        }
    except Exception as e:
        log.error("create_customer failed: %s", e)
        return {"success": False, "error": str(e)}


def update_deal_stage(lead_id: int, stage_name: str) -> dict:
    """Update a CRM lead/deal to a new stage."""
    try:
        uid, models = get_connection()
        stage_ids = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "crm.stage", "search",
            [[["name", "ilike", stage_name]]]
        )
        if not stage_ids:
            return {"success": False, "error": f"Stage '{stage_name}' not found in Odoo CRM"}

        models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "crm.lead", "write",
            [[lead_id], {"stage_id": stage_ids[0]}]
        )
        return {
            "success": True,
            "lead_id": lead_id,
            "stage": stage_name,
            "message": f"Deal #{lead_id} moved to '{stage_name}'"
        }
    except Exception as e:
        log.error("update_deal_stage failed: %s", e)
        return {"success": False, "error": str(e)}


# ── MCP server ────────────────────────────────────────────────────────────────

TOOLS = {
    "create_invoice": {
        "description": "Create and post a customer invoice in Odoo.",
        "parameters": {
            "type": "object",
            "properties": {
                "partner_name": {"type": "string", "description": "Customer name"},
                "amount": {"type": "number", "description": "Invoice amount"},
                "description": {"type": "string", "description": "Line item description"},
                "due_date": {"type": "string", "description": "Due date YYYY-MM-DD (optional)"}
            },
            "required": ["partner_name", "amount", "description"]
        }
    },
    "get_outstanding_invoices": {
        "description": "Get all unpaid and overdue customer invoices.",
        "parameters": {"type": "object", "properties": {}}
    },
    "get_financial_summary": {
        "description": "Get month-to-date financial summary: revenue, expenses, outstanding.",
        "parameters": {"type": "object", "properties": {}}
    },
    "log_payment": {
        "description": "Register a payment against an invoice.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "integer", "description": "Odoo invoice ID"},
                "amount": {"type": "number", "description": "Payment amount"},
                "payment_date": {"type": "string", "description": "Payment date YYYY-MM-DD (optional)"}
            },
            "required": ["invoice_id", "amount"]
        }
    },
    "get_expense_report": {
        "description": "Get expense breakdown for a date range.",
        "parameters": {
            "type": "object",
            "properties": {
                "date_from": {"type": "string", "description": "Start date YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "End date YYYY-MM-DD"}
            },
            "required": ["date_from", "date_to"]
        }
    },
    "create_customer": {
        "description": "Create a new customer contact in Odoo.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "email": {"type": "string"},
                "phone": {"type": "string"}
            },
            "required": ["name"]
        }
    },
    "update_deal_stage": {
        "description": "Move a CRM deal/lead to a new pipeline stage.",
        "parameters": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "integer", "description": "Odoo CRM lead ID"},
                "stage_name": {"type": "string", "description": "Target stage name"}
            },
            "required": ["lead_id", "stage_name"]
        }
    }
}


def handle_mcp_request(request: dict) -> dict:
    method = request.get("method", "")
    params = request.get("params", {})
    req_id = request.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "digital-fte-odoo", "version": "1.0.0"}
            }
        }

    if method == "tools/list":
        tools_list = [
            {"name": name, "description": info["description"], "inputSchema": info["parameters"]}
            for name, info in TOOLS.items()
        ]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools_list}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        args = params.get("arguments", {})

        try:
            if tool_name == "create_invoice":
                result = create_invoice(
                    args["partner_name"], args["amount"], args["description"],
                    args.get("due_date")
                )
            elif tool_name == "get_outstanding_invoices":
                result = get_outstanding_invoices()
            elif tool_name == "get_financial_summary":
                result = get_financial_summary()
            elif tool_name == "log_payment":
                result = log_payment(args["invoice_id"], args["amount"], args.get("payment_date"))
            elif tool_name == "get_expense_report":
                result = get_expense_report(args["date_from"], args["date_to"])
            elif tool_name == "create_customer":
                result = create_customer(args["name"], args.get("email", ""), args.get("phone", ""))
            elif tool_name == "update_deal_stage":
                result = update_deal_stage(args["lead_id"], args["stage_name"])
            else:
                result = {"success": False, "error": f"Unknown tool: {tool_name}"}

            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                    "isError": not result.get("success", True)
                }
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {"content": [{"type": "text", "text": str(e)}], "isError": True}
            }

    return {
        "jsonrpc": "2.0", "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"}
    }


def run_mcp_server():
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = handle_mcp_request(request)
            print(json.dumps(response), flush=True)
        except json.JSONDecodeError as e:
            print(json.dumps({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": f"Parse error: {e}"}
            }), flush=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Odoo MCP Server — Gold Tier")
    parser.add_argument("--mcp", action="store_true", help="Run as MCP server (stdin/stdout)")
    parser.add_argument("--get-outstanding", action="store_true")
    parser.add_argument("--financial-summary", action="store_true")
    parser.add_argument("--create-invoice", metavar="JSON")
    parser.add_argument("--create-customer", metavar="JSON")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.mcp:
        run_mcp_server()
    elif args.get_outstanding:
        print(json.dumps(get_outstanding_invoices(), indent=2))
    elif args.financial_summary:
        print(json.dumps(get_financial_summary(), indent=2))
    elif args.create_invoice:
        data = json.loads(args.create_invoice)
        print(json.dumps(create_invoice(**data), indent=2))
    elif args.create_customer:
        data = json.loads(args.create_customer)
        print(json.dumps(create_customer(**data), indent=2))
    else:
        run_mcp_server()
