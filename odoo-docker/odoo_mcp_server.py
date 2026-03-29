"""
Odoo MCP Server — Gold Tier (odoo-docker)
==========================================
Connects to the Dockerised Odoo 17 instance at http://localhost:8069
and exposes financial, CRM, sales, and inventory tools via MCP stdio transport.

Tools:
  Financial:
    create_invoice          — Create and post a customer invoice
    get_outstanding_invoices — List unpaid/overdue invoices
    get_financial_summary   — Month-to-date P&L
    log_payment             — Register a payment against an invoice
    get_expense_report      — Expense breakdown for a date range
    send_invoice_reminder   — Email a payment reminder for an overdue invoice

  Customers / CRM:
    create_customer         — Add a new customer contact
    search_customers        — Find customers by name or email
    create_lead             — Create a CRM lead/opportunity
    update_deal_stage       — Move a deal to a new pipeline stage

  Sales & Products:
    get_sales_orders        — List sales orders (optional status filter)
    get_products            — List products (optional name filter)

MCP transport: stdio (JSON-RPC 2.0)

Register in Gold/CLAUDE.md or .claude/settings.json:
  {
    "mcpServers": {
      "odoo-gold": {
        "command": "python",
        "args": ["./odoo-docker/odoo_mcp_server.py", "--mcp"]
      }
    }
  }

CLI usage:
  python odoo_mcp_server.py --financial-summary
  python odoo_mcp_server.py --outstanding
  python odoo_mcp_server.py --mcp   (MCP stdio mode)
"""

import json
import logging
import os
import sys
import xmlrpc.client
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass

log = logging.getLogger(__name__)

ODOO_URL      = os.getenv("ODOO_URL",      "http://localhost:8069")
ODOO_DB       = os.getenv("ODOO_DB",       "odoo")
ODOO_USER     = os.getenv("ODOO_USER",     "admin")
ODOO_PASSWORD = os.getenv("ODOO_PASSWORD", "admin")


# ── Connection helpers ────────────────────────────────────────────────────────

_uid_cache: int | None = None


def _uid() -> int:
    global _uid_cache
    if _uid_cache is None:
        common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common", allow_none=True)
        _uid_cache = common.authenticate(ODOO_DB, ODOO_USER, ODOO_PASSWORD, {})
        if not _uid_cache:
            raise RuntimeError(
                f"Odoo authentication failed — check ODOO_URL/DB/USER/PASSWORD "
                f"(URL={ODOO_URL}, DB={ODOO_DB}, USER={ODOO_USER})"
            )
    return _uid_cache


def _models():
    return xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/object", allow_none=True)


def _call(model: str, method: str, args: list, kwargs: dict = None):
    return _models().execute_kw(ODOO_DB, _uid(), ODOO_PASSWORD, model, method, args, kwargs or {})


# ── Financial tools ───────────────────────────────────────────────────────────

def create_invoice(partner_name: str, amount: float, description: str,
                   due_date: str = None) -> dict:
    """Create and post a customer invoice in Odoo."""
    try:
        partner_ids = _call("res.partner", "search", [[["name", "ilike", partner_name]]])
        if not partner_ids:
            partner_id = _call("res.partner", "create",
                               [{"name": partner_name, "customer_rank": 1}])
        else:
            partner_id = partner_ids[0]

        vals = {
            "move_type": "out_invoice",
            "partner_id": partner_id,
            "invoice_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "invoice_line_ids": [(0, 0, {
                "name": description,
                "quantity": 1.0,
                "price_unit": float(amount),
            })]
        }
        if due_date:
            vals["invoice_date_due"] = due_date

        invoice_id = _call("account.move", "create", [vals])
        _call("account.move", "action_post", [[invoice_id]])

        return {
            "success": True,
            "invoice_id": invoice_id,
            "partner": partner_name,
            "amount": amount,
            "message": f"Invoice #{invoice_id} created and posted for {partner_name} — {amount:.2f}",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_outstanding_invoices() -> dict:
    """List all unpaid and overdue customer invoices."""
    try:
        invoices = _call(
            "account.move", "search_read",
            [[["move_type", "=", "out_invoice"],
              ["payment_state", "in", ["not_paid", "partial"]],
              ["state", "=", "posted"]]],
            {"fields": ["name", "partner_id", "amount_total", "amount_residual",
                        "invoice_date_due", "payment_state"], "limit": 100}
        )
        now = datetime.now(timezone.utc)
        overdue, upcoming = [], []
        for inv in invoices:
            due = inv.get("invoice_date_due")
            if due:
                try:
                    due_dt = datetime.strptime(due, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    (overdue if due_dt < now else upcoming).append(inv)
                except ValueError:
                    upcoming.append(inv)
            else:
                upcoming.append(inv)

        return {
            "success": True,
            "total_outstanding": sum(float(i.get("amount_residual", 0)) for i in invoices),
            "overdue_count": len(overdue),
            "upcoming_count": len(upcoming),
            "overdue": overdue,
            "upcoming": upcoming,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_financial_summary() -> dict:
    """Month-to-date P&L: revenue, cash received, expenses, net profit, outstanding AR."""
    try:
        now = datetime.now(timezone.utc)
        month_start = now.strftime("%Y-%m-01")
        today = now.strftime("%Y-%m-%d")

        rev = _call("account.move", "search_read",
                    [[["move_type", "=", "out_invoice"],
                      ["state", "=", "posted"],
                      ["invoice_date", ">=", month_start],
                      ["invoice_date", "<=", today]]],
                    {"fields": ["amount_total", "amount_residual", "payment_state"]})
        total_revenue = sum(float(i["amount_total"]) for i in rev)
        total_received = sum(float(i["amount_total"]) - float(i["amount_residual"]) for i in rev)

        exp = _call("account.move", "search_read",
                    [[["move_type", "=", "in_invoice"],
                      ["state", "=", "posted"],
                      ["invoice_date", ">=", month_start],
                      ["invoice_date", "<=", today]]],
                    {"fields": ["amount_total"]})
        total_expenses = sum(float(i["amount_total"]) for i in exp)

        outstanding = _call("account.move", "search_read",
                            [[["move_type", "=", "out_invoice"],
                              ["payment_state", "in", ["not_paid", "partial"]],
                              ["state", "=", "posted"]]],
                            {"fields": ["amount_residual"]})
        total_outstanding = sum(float(i["amount_residual"]) for i in outstanding)

        return {
            "success": True,
            "period": f"{month_start} to {today}",
            "total_revenue_mtd": total_revenue,
            "total_received_mtd": total_received,
            "total_expenses_mtd": total_expenses,
            "net_profit_mtd": total_revenue - total_expenses,
            "total_outstanding_ar": total_outstanding,
            "invoice_count": len(rev),
            "expense_count": len(exp),
            "outstanding_invoice_count": len(outstanding),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def log_payment(invoice_id: int, amount: float, payment_date: str = None) -> dict:
    """Register a payment against an invoice."""
    try:
        if not payment_date:
            payment_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        invoice_data = _call("account.move", "read",
                             [[invoice_id]],
                             {"fields": ["name", "partner_id", "amount_residual"]})
        if not invoice_data:
            return {"success": False, "error": f"Invoice {invoice_id} not found"}

        journals = _call("account.journal", "search", [[["type", "=", "bank"]]], {"limit": 1})
        journal_id = journals[0] if journals else False

        payment_id = _call("account.payment", "create", [{
            "payment_type": "inbound",
            "partner_type": "customer",
            "partner_id": invoice_data[0]["partner_id"][0],
            "amount": float(amount),
            "date": payment_date,
            "journal_id": journal_id,
        }])
        _call("account.payment", "action_post", [[payment_id]])

        return {
            "success": True,
            "payment_id": payment_id,
            "invoice_id": invoice_id,
            "amount": amount,
            "date": payment_date,
            "message": f"Payment of {amount:.2f} posted for invoice #{invoice_id}",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_expense_report(date_from: str, date_to: str) -> dict:
    """Expense breakdown for a date range."""
    try:
        expenses = _call("account.move", "search_read",
                         [[["move_type", "=", "in_invoice"],
                           ["state", "=", "posted"],
                           ["invoice_date", ">=", date_from],
                           ["invoice_date", "<=", date_to]]],
                         {"fields": ["name", "partner_id", "amount_total", "invoice_date"]})
        return {
            "success": True,
            "period": f"{date_from} to {date_to}",
            "total_expenses": sum(float(e["amount_total"]) for e in expenses),
            "expense_count": len(expenses),
            "expenses": expenses,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def send_invoice_reminder(invoice_id: int) -> dict:
    """Send a payment reminder email for an overdue invoice."""
    try:
        invoice = _call("account.move", "read",
                        [[invoice_id]],
                        {"fields": ["name", "partner_id", "amount_residual",
                                    "invoice_date_due", "state", "payment_state"]})
        if not invoice:
            return {"success": False, "error": f"Invoice {invoice_id} not found"}

        inv = invoice[0]
        if inv["state"] != "posted":
            return {"success": False, "error": "Invoice is not in posted state"}
        if inv["payment_state"] == "paid":
            return {"success": False, "error": "Invoice is already paid"}

        _call("account.move", "action_send_and_print", [[invoice_id]])

        return {
            "success": True,
            "invoice_id": invoice_id,
            "invoice_name": inv["name"],
            "partner": inv["partner_id"][1] if inv["partner_id"] else "Unknown",
            "amount_due": inv["amount_residual"],
            "message": f"Reminder sent for invoice {inv['name']}",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── Customer / CRM tools ──────────────────────────────────────────────────────

def create_customer(name: str, email: str = "", phone: str = "") -> dict:
    """Add a new customer contact in Odoo."""
    try:
        vals: dict = {"name": name, "customer_rank": 1}
        if email:
            vals["email"] = email
        if phone:
            vals["phone"] = phone

        partner_id = _call("res.partner", "create", [vals])
        return {
            "success": True,
            "partner_id": partner_id,
            "name": name,
            "message": f"Customer '{name}' created (ID: {partner_id})",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def search_customers(query: str, limit: int = 20) -> dict:
    """Search customers by name or email."""
    try:
        partners = _call("res.partner", "search_read",
                         [[["customer_rank", ">", 0],
                           "|",
                           ["name", "ilike", query],
                           ["email", "ilike", query]]],
                         {"fields": ["id", "name", "email", "phone", "city",
                                     "customer_rank"], "limit": limit})
        return {
            "success": True,
            "count": len(partners),
            "customers": partners,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def create_lead(name: str, partner_name: str = "", expected_revenue: float = 0.0,
                description: str = "") -> dict:
    """Create a new CRM lead/opportunity."""
    try:
        vals: dict = {"name": name}
        if partner_name:
            partner_ids = _call("res.partner", "search",
                                [[["name", "ilike", partner_name]]], {"limit": 1})
            if partner_ids:
                vals["partner_id"] = partner_ids[0]
            else:
                vals["contact_name"] = partner_name
        if expected_revenue:
            vals["expected_revenue"] = float(expected_revenue)
        if description:
            vals["description"] = description

        lead_id = _call("crm.lead", "create", [vals])
        return {
            "success": True,
            "lead_id": lead_id,
            "name": name,
            "message": f"Lead '{name}' created (ID: {lead_id})",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def update_deal_stage(lead_id: int, stage_name: str) -> dict:
    """Move a CRM deal/lead to a new pipeline stage."""
    try:
        stage_ids = _call("crm.stage", "search", [[["name", "ilike", stage_name]]])
        if not stage_ids:
            all_stages = _call("crm.stage", "search_read",
                               [[]], {"fields": ["name"]})
            names = [s["name"] for s in all_stages]
            return {"success": False,
                    "error": f"Stage '{stage_name}' not found. Available: {names}"}

        _call("crm.lead", "write", [[lead_id], {"stage_id": stage_ids[0]}])
        return {
            "success": True,
            "lead_id": lead_id,
            "stage": stage_name,
            "message": f"Deal #{lead_id} moved to '{stage_name}'",
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── Sales / Product tools ─────────────────────────────────────────────────────

def get_sales_orders(status: str = "all", limit: int = 50) -> dict:
    """List sales orders. status: all | draft | sale | done | cancel"""
    try:
        domain = []
        if status != "all":
            domain = [["state", "=", status]]

        orders = _call("sale.order", "search_read",
                       [domain],
                       {"fields": ["name", "partner_id", "amount_total", "state",
                                   "date_order", "invoice_status"], "limit": limit,
                        "order": "date_order desc"})
        return {
            "success": True,
            "count": len(orders),
            "total_value": sum(float(o["amount_total"]) for o in orders),
            "orders": orders,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_products(name_filter: str = "", limit: int = 50) -> dict:
    """List products, optionally filtered by name."""
    try:
        domain = [["sale_ok", "=", True]]
        if name_filter:
            domain.append(["name", "ilike", name_filter])

        products = _call("product.template", "search_read",
                         [domain],
                         {"fields": ["id", "name", "list_price", "type",
                                     "categ_id", "active"], "limit": limit})
        return {
            "success": True,
            "count": len(products),
            "products": products,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── MCP server ────────────────────────────────────────────────────────────────

TOOLS = {
    "create_invoice": {
        "description": "Create and post a customer invoice in Odoo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "partner_name": {"type": "string", "description": "Customer name"},
                "amount":       {"type": "number", "description": "Invoice amount"},
                "description":  {"type": "string", "description": "Line item description"},
                "due_date":     {"type": "string", "description": "Due date YYYY-MM-DD (optional)"},
            },
            "required": ["partner_name", "amount", "description"],
        },
    },
    "get_outstanding_invoices": {
        "description": "List all unpaid and overdue customer invoices.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "get_financial_summary": {
        "description": "Month-to-date P&L: revenue, expenses, net profit, outstanding AR.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "log_payment": {
        "description": "Register a payment against an Odoo invoice.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "invoice_id":   {"type": "integer", "description": "Odoo invoice ID"},
                "amount":       {"type": "number",  "description": "Payment amount"},
                "payment_date": {"type": "string",  "description": "Payment date YYYY-MM-DD (optional)"},
            },
            "required": ["invoice_id", "amount"],
        },
    },
    "get_expense_report": {
        "description": "Expense breakdown for a date range.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date_from": {"type": "string", "description": "Start date YYYY-MM-DD"},
                "date_to":   {"type": "string", "description": "End date YYYY-MM-DD"},
            },
            "required": ["date_from", "date_to"],
        },
    },
    "send_invoice_reminder": {
        "description": "Send a payment reminder email for an overdue invoice.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "integer", "description": "Odoo invoice ID"},
            },
            "required": ["invoice_id"],
        },
    },
    "create_customer": {
        "description": "Add a new customer contact in Odoo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name":  {"type": "string", "description": "Customer full name"},
                "email": {"type": "string", "description": "Email address (optional)"},
                "phone": {"type": "string", "description": "Phone number (optional)"},
            },
            "required": ["name"],
        },
    },
    "search_customers": {
        "description": "Search customers by name or email.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Name or email to search for"},
                "limit": {"type": "integer", "description": "Max results (default 20)"},
            },
            "required": ["query"],
        },
    },
    "create_lead": {
        "description": "Create a new CRM lead/opportunity in Odoo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name":             {"type": "string", "description": "Lead title"},
                "partner_name":     {"type": "string", "description": "Customer name (optional)"},
                "expected_revenue": {"type": "number", "description": "Expected value (optional)"},
                "description":      {"type": "string", "description": "Lead notes (optional)"},
            },
            "required": ["name"],
        },
    },
    "update_deal_stage": {
        "description": "Move a CRM deal/lead to a new pipeline stage.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "lead_id":    {"type": "integer", "description": "Odoo CRM lead ID"},
                "stage_name": {"type": "string",  "description": "Target stage name (e.g. Won, Lost, Qualified)"},
            },
            "required": ["lead_id", "stage_name"],
        },
    },
    "get_sales_orders": {
        "description": "List sales orders with optional status filter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string",
                           "description": "Filter: all | draft | sale | done | cancel (default: all)",
                           "enum": ["all", "draft", "sale", "done", "cancel"]},
                "limit":  {"type": "integer", "description": "Max results (default 50)"},
            },
        },
    },
    "get_products": {
        "description": "List products available for sale, with optional name filter.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name_filter": {"type": "string",  "description": "Partial name to filter by (optional)"},
                "limit":       {"type": "integer", "description": "Max results (default 50)"},
            },
        },
    },
}

TOOL_FN_MAP = {
    "create_invoice":          lambda a: create_invoice(
        a["partner_name"], a["amount"], a["description"], a.get("due_date")),
    "get_outstanding_invoices": lambda a: get_outstanding_invoices(),
    "get_financial_summary":    lambda a: get_financial_summary(),
    "log_payment":              lambda a: log_payment(
        a["invoice_id"], a["amount"], a.get("payment_date")),
    "get_expense_report":       lambda a: get_expense_report(a["date_from"], a["date_to"]),
    "send_invoice_reminder":    lambda a: send_invoice_reminder(a["invoice_id"]),
    "create_customer":          lambda a: create_customer(
        a["name"], a.get("email", ""), a.get("phone", "")),
    "search_customers":         lambda a: search_customers(a["query"], a.get("limit", 20)),
    "create_lead":              lambda a: create_lead(
        a["name"], a.get("partner_name", ""),
        a.get("expected_revenue", 0.0), a.get("description", "")),
    "update_deal_stage":        lambda a: update_deal_stage(a["lead_id"], a["stage_name"]),
    "get_sales_orders":         lambda a: get_sales_orders(
        a.get("status", "all"), a.get("limit", 50)),
    "get_products":             lambda a: get_products(
        a.get("name_filter", ""), a.get("limit", 50)),
}


def handle_request(request: dict) -> dict:
    method = request.get("method", "")
    params = request.get("params", {})
    req_id = request.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "odoo-gold", "version": "2.0.0"},
            },
        }

    if method == "notifications/initialized":
        return None  # no response needed

    if method == "tools/list":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "tools": [
                    {"name": name, "description": info["description"],
                     "inputSchema": info["inputSchema"]}
                    for name, info in TOOLS.items()
                ]
            },
        }

    if method == "tools/call":
        tool_name = params.get("name", "")
        args = params.get("arguments", {})
        fn = TOOL_FN_MAP.get(tool_name)
        if fn is None:
            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Unknown tool: {tool_name}"}],
                    "isError": True,
                },
            }
        try:
            result = fn(args)
            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                    "isError": not result.get("success", True),
                },
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {"content": [{"type": "text", "text": str(e)}], "isError": True},
            }

    return {
        "jsonrpc": "2.0", "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def run_mcp_server():
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = handle_request(request)
            if response is not None:
                print(json.dumps(response), flush=True)
        except json.JSONDecodeError as e:
            print(json.dumps({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": f"Parse error: {e}"},
            }), flush=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Odoo MCP Server — Gold Tier (Docker)")
    parser.add_argument("--mcp",               action="store_true",
                        help="Run as MCP server on stdin/stdout")
    parser.add_argument("--outstanding",       action="store_true",
                        help="Print outstanding invoices as JSON")
    parser.add_argument("--financial-summary", action="store_true",
                        help="Print month-to-date financial summary as JSON")
    parser.add_argument("--customers",         metavar="QUERY",
                        help="Search customers by name/email")
    parser.add_argument("--sales-orders",      metavar="STATUS", nargs="?", const="all",
                        help="List sales orders (optional: draft|sale|done|cancel)")
    parser.add_argument("--products",          metavar="FILTER", nargs="?", const="",
                        help="List products (optional name filter)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.mcp:
        run_mcp_server()
    elif args.outstanding:
        print(json.dumps(get_outstanding_invoices(), indent=2))
    elif args.financial_summary:
        print(json.dumps(get_financial_summary(), indent=2))
    elif args.customers:
        print(json.dumps(search_customers(args.customers), indent=2))
    elif args.sales_orders:
        print(json.dumps(get_sales_orders(args.sales_orders), indent=2))
    elif args.products is not None:
        print(json.dumps(get_products(args.products), indent=2))
    else:
        run_mcp_server()
