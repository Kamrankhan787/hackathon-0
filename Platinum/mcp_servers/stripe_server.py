"""
stripe_server.py — Stripe payments MCP server for Platinum tier.
Dual-mode: stdio JSON-RPC 2.0 (--mcp) + CLI (--charge, --link, etc.)
LOCAL ONLY: This server must never run on the cloud agent.
"""
import os
import sys
import json
import argparse
from datetime import datetime

try:
    import stripe
    STRIPE_AVAILABLE = True
except ImportError:
    STRIPE_AVAILABLE = False


def get_stripe_client():
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    if not key:
        raise ValueError("STRIPE_SECRET_KEY environment variable not set")
    if not STRIPE_AVAILABLE:
        raise ImportError("stripe package not installed: pip install stripe>=7.0.0")
    stripe.api_key = key
    return stripe


def handle_tool(name: str, params: dict) -> dict:
    """Dispatch MCP tool call to the appropriate handler."""
    handlers = {
        "charge_customer": charge_customer,
        "create_payment_link": create_payment_link,
        "list_recent_charges": list_recent_charges,
        "get_customer": get_customer,
        "create_customer": create_customer,
    }
    if name not in handlers:
        return {"success": False, "error": f"Unknown tool: {name}", "data": {}}
    try:
        return handlers[name](**params)
    except Exception as e:
        return {"success": False, "error": str(e), "data": {}}


def charge_customer(amount: int, currency: str = "usd", customer_id: str = None,
                    description: str = "", **kwargs) -> dict:
    """
    Create a Stripe charge or payment intent.
    amount: in cents (e.g. 5000 = $50.00)
    """
    try:
        s = get_stripe_client()
        intent = s.PaymentIntent.create(
            amount=int(amount),
            currency=currency.lower(),
            customer=customer_id or None,
            description=description,
            automatic_payment_methods={"enabled": True},
        )
        return {
            "success": True,
            "data": {
                "payment_intent_id": intent.id,
                "amount": intent.amount,
                "currency": intent.currency,
                "status": intent.status,
                "client_secret": intent.client_secret,
                "customer_id": customer_id,
                "description": description,
                "created": datetime.fromtimestamp(intent.created).isoformat(),
            },
            "error": ""
        }
    except Exception as e:
        return {"success": False, "error": str(e), "data": {}}


def create_payment_link(amount: int, currency: str = "usd", product_name: str = "Service",
                        quantity: int = 1, **kwargs) -> dict:
    """
    Create a Stripe Payment Link for easy sharing.
    Returns a shareable URL.
    """
    try:
        s = get_stripe_client()
        # Create price inline via product
        price = s.Price.create(
            unit_amount=int(amount),
            currency=currency.lower(),
            product_data={"name": product_name},
        )
        link = s.PaymentLink.create(
            line_items=[{"price": price.id, "quantity": quantity}],
        )
        return {
            "success": True,
            "data": {
                "payment_link_id": link.id,
                "url": link.url,
                "active": link.active,
                "product_name": product_name,
                "amount": amount,
                "currency": currency,
                "quantity": quantity,
            },
            "error": ""
        }
    except Exception as e:
        return {"success": False, "error": str(e), "data": {}}


def list_recent_charges(limit: int = 10, **kwargs) -> dict:
    """List the most recent charges."""
    try:
        s = get_stripe_client()
        charges = s.Charge.list(limit=min(int(limit), 100))
        items = []
        for charge in charges.data:
            items.append({
                "id": charge.id,
                "amount": charge.amount,
                "currency": charge.currency,
                "status": charge.status,
                "description": charge.description or "",
                "customer": charge.customer or "",
                "created": datetime.fromtimestamp(charge.created).isoformat(),
                "paid": charge.paid,
            })
        return {"success": True, "data": {"charges": items, "count": len(items)}, "error": ""}
    except Exception as e:
        return {"success": False, "error": str(e), "data": {}}


def get_customer(customer_id: str, **kwargs) -> dict:
    """Retrieve a Stripe customer by ID."""
    try:
        s = get_stripe_client()
        customer = s.Customer.retrieve(customer_id)
        return {
            "success": True,
            "data": {
                "id": customer.id,
                "name": customer.name or "",
                "email": customer.email or "",
                "phone": customer.phone or "",
                "created": datetime.fromtimestamp(customer.created).isoformat(),
                "metadata": dict(customer.metadata or {}),
            },
            "error": ""
        }
    except Exception as e:
        return {"success": False, "error": str(e), "data": {}}


def create_customer(name: str, email: str, phone: str = "", metadata: dict = None, **kwargs) -> dict:
    """Create a new Stripe customer."""
    try:
        s = get_stripe_client()
        customer = s.Customer.create(
            name=name,
            email=email,
            phone=phone or None,
            metadata=metadata or {},
        )
        return {
            "success": True,
            "data": {
                "id": customer.id,
                "name": customer.name,
                "email": customer.email,
                "created": datetime.fromtimestamp(customer.created).isoformat(),
            },
            "error": ""
        }
    except Exception as e:
        return {"success": False, "error": str(e), "data": {}}


# ─── MCP JSON-RPC 2.0 stdio server ───────────────────────────────────────────

TOOLS_LIST = [
    {
        "name": "charge_customer",
        "description": "Create a Stripe payment intent to charge a customer",
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "integer", "description": "Amount in cents (e.g. 5000 = $50.00)"},
                "currency": {"type": "string", "default": "usd", "description": "ISO currency code"},
                "customer_id": {"type": "string", "description": "Stripe customer ID (optional)"},
                "description": {"type": "string", "description": "Payment description"}
            },
            "required": ["amount"]
        }
    },
    {
        "name": "create_payment_link",
        "description": "Create a shareable Stripe Payment Link",
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "integer", "description": "Amount in cents"},
                "currency": {"type": "string", "default": "usd"},
                "product_name": {"type": "string", "description": "Product or service name"},
                "quantity": {"type": "integer", "default": 1}
            },
            "required": ["amount", "product_name"]
        }
    },
    {
        "name": "list_recent_charges",
        "description": "List the most recent Stripe charges",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 10, "description": "Number of charges to return (max 100)"}
            }
        }
    },
    {
        "name": "get_customer",
        "description": "Retrieve a Stripe customer by ID",
        "inputSchema": {
            "type": "object",
            "properties": {
                "customer_id": {"type": "string", "description": "Stripe customer ID"}
            },
            "required": ["customer_id"]
        }
    },
    {
        "name": "create_customer",
        "description": "Create a new Stripe customer",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "email": {"type": "string"},
                "phone": {"type": "string", "description": "Optional phone number"}
            },
            "required": ["name", "email"]
        }
    }
]


def handle_mcp_request(request: dict) -> dict:
    """Handle a single JSON-RPC 2.0 request."""
    method = request.get("method", "")
    req_id = request.get("id")
    params = request.get("params", {})

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_LIST}}

    elif method == "tools/call":
        tool_name = params.get("name", "")
        tool_params = params.get("arguments", {})
        result = handle_tool(tool_name, tool_params)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result)}],
                "isError": not result.get("success", True)
            }
        }

    elif method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "stripe_server", "version": "1.0.0"}
            }
        }

    else:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"}
        }


def run_mcp_server():
    """Run as stdio MCP server — reads JSON-RPC from stdin, writes to stdout."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = handle_mcp_request(request)
            print(json.dumps(response), flush=True)
        except json.JSONDecodeError as e:
            error_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {e}"}
            }
            print(json.dumps(error_resp), flush=True)
        except Exception as e:
            error_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": f"Internal error: {e}"}
            }
            print(json.dumps(error_resp), flush=True)


# ─── CLI entry point ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stripe MCP Server (LOCAL ONLY)")
    parser.add_argument("--mcp", action="store_true", help="Run as stdio MCP server")
    parser.add_argument("--charge", action="store_true", help="Create a payment intent")
    parser.add_argument("--link", action="store_true", help="Create a payment link")
    parser.add_argument("--list-charges", action="store_true", help="List recent charges")
    parser.add_argument("--get-customer", metavar="ID", help="Get customer by ID")
    parser.add_argument("--create-customer", action="store_true", help="Create customer")

    # Shared params
    parser.add_argument("--amount", type=int, help="Amount in cents")
    parser.add_argument("--currency", default="usd")
    parser.add_argument("--customer-id", help="Stripe customer ID")
    parser.add_argument("--description", default="")
    parser.add_argument("--product-name", default="Service")
    parser.add_argument("--quantity", type=int, default=1)
    parser.add_argument("--name", help="Customer name")
    parser.add_argument("--email", help="Customer email")
    parser.add_argument("--limit", type=int, default=10)

    args = parser.parse_args()

    if args.mcp:
        run_mcp_server()
    elif args.charge:
        result = charge_customer(args.amount, args.currency, args.customer_id, args.description)
        print(json.dumps(result, indent=2))
    elif args.link:
        result = create_payment_link(args.amount, args.currency, args.product_name, args.quantity)
        print(json.dumps(result, indent=2))
    elif args.list_charges:
        result = list_recent_charges(args.limit)
        print(json.dumps(result, indent=2))
    elif args.get_customer:
        result = get_customer(args.get_customer)
        print(json.dumps(result, indent=2))
    elif args.create_customer:
        result = create_customer(args.name, args.email)
        print(json.dumps(result, indent=2))
    else:
        parser.print_help()
