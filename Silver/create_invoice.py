"""Quick invoice creator — edit the invoices list and run."""
import json, sys
sys.path.insert(0, ".")
from mcp_servers.odoo_server import create_invoice, get_outstanding_invoices

invoices = [
    {"partner_name": "Test Co",      "amount": 2000,  "description": "Web Design",        "due_date": "2026-04-15"},
    {"partner_name": "Acme Corp",    "amount": 5500,  "description": "Software License",  "due_date": "2026-04-01"},
    {"partner_name": "Globe Ltd",    "amount": 800,   "description": "Support Contract",  "due_date": "2026-05-01"},
    {"partner_name": "Stark Industries", "amount": 12000, "description": "Hardware Supply", "due_date": "2026-03-15"},
    {"partner_name": "Wayne Enterprises","amount": 3200,  "description": "Consulting",      "due_date": "2026-04-20"},
]

print("Creating invoices...\n")
for inv in invoices:
    result = create_invoice(**inv)
    if result["success"]:
        print(f"  OK  Invoice #{result['invoice_id']} — {inv['partner_name']} ${inv['amount']}")
    else:
        print(f"  FAIL {inv['partner_name']}: {result['error']}")

print("\n--- Outstanding Invoices ---")
summary = get_outstanding_invoices()
if summary["success"]:
    print(f"Total outstanding: ${summary['total_outstanding']:,.2f}")
    print(f"Overdue: {summary['overdue_count']}  |  Upcoming: {summary['upcoming_count']}")
