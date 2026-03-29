"""
CRM MCP Server — Gold Tier Digital FTE
Wraps Odoo res.partner + crm.lead models as MCP tools.

Tools provided:
  - find_contact(query)                   → search contacts by name/email
  - create_contact(name, email, phone)    → create a new contact
  - log_interaction(contact_id, note)     → log a CRM activity/note
  - create_followup(contact_id, date, desc) → schedule a follow-up activity
  - get_contact_history(contact_id)       → get all activities for a contact
  - update_pipeline_stage(lead_id, stage) → move deal in pipeline

MCP transport: stdio (JSON-RPC 2.0)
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


# ── Tool implementations ──────────────────────────────────────────────────────

def find_contact(query: str) -> dict:
    """Search contacts by name or email."""
    try:
        uid, models = get_connection()
        partners = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "res.partner", "search_read",
            [["|", ["name", "ilike", query], ["email", "ilike", query]]],
            {"fields": ["id", "name", "email", "phone", "mobile",
                        "customer_rank", "supplier_rank", "create_date"],
             "limit": 10}
        )
        return {
            "success": True,
            "query": query,
            "count": len(partners),
            "contacts": partners
        }
    except Exception as e:
        log.error("find_contact failed: %s", e)
        return {"success": False, "error": str(e)}


def create_contact(name: str, email: str = "", phone: str = "",
                   company: str = "", notes: str = "") -> dict:
    """Create a new contact in Odoo CRM."""
    try:
        uid, models = get_connection()
        vals = {"name": name, "customer_rank": 1}
        if email:
            vals["email"] = email
        if phone:
            vals["phone"] = phone
        if company:
            # Find or create company
            company_ids = models.execute_kw(
                ODOO_DB, uid, ODOO_PASSWORD,
                "res.partner", "search",
                [[["name", "=", company], ["is_company", "=", True]]]
            )
            if company_ids:
                vals["parent_id"] = company_ids[0]
            else:
                comp_id = models.execute_kw(
                    ODOO_DB, uid, ODOO_PASSWORD,
                    "res.partner", "create",
                    [{"name": company, "is_company": True}]
                )
                vals["parent_id"] = comp_id
        if notes:
            vals["comment"] = notes

        partner_id = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "res.partner", "create", [vals]
        )
        return {
            "success": True,
            "partner_id": partner_id,
            "name": name,
            "email": email,
            "message": f"Contact '{name}' created (ID: {partner_id})"
        }
    except Exception as e:
        log.error("create_contact failed: %s", e)
        return {"success": False, "error": str(e)}


def log_interaction(contact_id: int, note: str, interaction_type: str = "note") -> dict:
    """Log a CRM interaction note for a contact."""
    try:
        uid, models = get_connection()

        # Verify contact exists
        partner = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "res.partner", "read",
            [[contact_id]], {"fields": ["name"]}
        )
        if not partner:
            return {"success": False, "error": f"Contact {contact_id} not found"}

        # Log as a chatter message / internal note
        message_id = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "res.partner", "message_post",
            [[contact_id]],
            {
                "body": note,
                "message_type": "comment",
                "subtype_xmlid": "mail.mt_note"
            }
        )

        now = datetime.now(timezone.utc).isoformat()
        return {
            "success": True,
            "contact_id": contact_id,
            "contact_name": partner[0]["name"],
            "message_id": message_id,
            "logged_at": now,
            "note_preview": note[:100],
            "message": f"Interaction logged for contact ID {contact_id}"
        }
    except Exception as e:
        log.error("log_interaction failed: %s", e)
        return {"success": False, "error": str(e)}


def create_followup(contact_id: int, follow_up_date: str,
                    description: str, activity_type: str = "todo") -> dict:
    """Schedule a follow-up activity for a contact."""
    try:
        uid, models = get_connection()

        # Get activity type ID
        activity_types = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "mail.activity.type", "search_read",
            [[["name", "ilike", activity_type]]],
            {"fields": ["id", "name"], "limit": 1}
        )
        act_type_id = activity_types[0]["id"] if activity_types else False

        activity_id = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "mail.activity", "create",
            [{
                "res_model": "res.partner",
                "res_id": contact_id,
                "activity_type_id": act_type_id,
                "date_deadline": follow_up_date,
                "note": description,
                "summary": description[:100],
                "user_id": uid
            }]
        )

        return {
            "success": True,
            "activity_id": activity_id,
            "contact_id": contact_id,
            "follow_up_date": follow_up_date,
            "description": description,
            "message": f"Follow-up scheduled for contact {contact_id} on {follow_up_date}"
        }
    except Exception as e:
        log.error("create_followup failed: %s", e)
        return {"success": False, "error": str(e)}


def get_contact_history(contact_id: int) -> dict:
    """Get all activities and messages for a contact."""
    try:
        uid, models = get_connection()

        # Get contact info
        partner = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "res.partner", "read",
            [[contact_id]],
            {"fields": ["name", "email", "phone", "create_date", "activity_ids", "message_ids"]}
        )
        if not partner:
            return {"success": False, "error": f"Contact {contact_id} not found"}

        # Get pending activities
        activities = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "mail.activity", "search_read",
            [[["res_model", "=", "res.partner"], ["res_id", "=", contact_id]]],
            {"fields": ["activity_type_id", "date_deadline", "summary", "note", "state"],
             "limit": 20}
        )

        # Get recent messages
        messages = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "mail.message", "search_read",
            [[["res_id", "=", contact_id],
              ["model", "=", "res.partner"],
              ["message_type", "in", ["comment", "email"]]]],
            {"fields": ["date", "body", "author_id", "message_type"],
             "limit": 10,
             "order": "date desc"}
        )

        return {
            "success": True,
            "contact": partner[0],
            "pending_activities": activities,
            "recent_messages": messages,
            "activity_count": len(activities),
            "message_count": len(messages)
        }
    except Exception as e:
        log.error("get_contact_history failed: %s", e)
        return {"success": False, "error": str(e)}


def update_pipeline_stage(lead_id: int, stage_name: str) -> dict:
    """Update a CRM lead/opportunity to a new pipeline stage."""
    try:
        uid, models = get_connection()
        stages = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "crm.stage", "search_read",
            [[["name", "ilike", stage_name]]],
            {"fields": ["id", "name"], "limit": 5}
        )
        if not stages:
            all_stages = models.execute_kw(
                ODOO_DB, uid, ODOO_PASSWORD,
                "crm.stage", "search_read",
                [[]],
                {"fields": ["id", "name"]}
            )
            return {
                "success": False,
                "error": f"Stage '{stage_name}' not found",
                "available_stages": [s["name"] for s in all_stages]
            }

        stage_id = stages[0]["id"]
        models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "crm.lead", "write",
            [[lead_id], {"stage_id": stage_id}]
        )

        # Get lead info for confirmation
        lead = models.execute_kw(
            ODOO_DB, uid, ODOO_PASSWORD,
            "crm.lead", "read",
            [[lead_id]], {"fields": ["name", "partner_id"]}
        )
        lead_name = lead[0]["name"] if lead else f"Lead #{lead_id}"

        return {
            "success": True,
            "lead_id": lead_id,
            "lead_name": lead_name,
            "stage": stages[0]["name"],
            "message": f"'{lead_name}' moved to stage '{stages[0]['name']}'"
        }
    except Exception as e:
        log.error("update_pipeline_stage failed: %s", e)
        return {"success": False, "error": str(e)}


# ── MCP server ────────────────────────────────────────────────────────────────

TOOLS = {
    "find_contact": {
        "description": "Search CRM contacts by name or email.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Name or email to search"}
            },
            "required": ["query"]
        }
    },
    "create_contact": {
        "description": "Create a new contact in the CRM.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "email": {"type": "string"},
                "phone": {"type": "string"},
                "company": {"type": "string"},
                "notes": {"type": "string"}
            },
            "required": ["name"]
        }
    },
    "log_interaction": {
        "description": "Log a CRM interaction note for a contact.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact_id": {"type": "integer", "description": "Odoo partner ID"},
                "note": {"type": "string", "description": "Interaction note"},
                "interaction_type": {"type": "string", "description": "Type: note, call, email"}
            },
            "required": ["contact_id", "note"]
        }
    },
    "create_followup": {
        "description": "Schedule a follow-up activity for a CRM contact.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact_id": {"type": "integer"},
                "follow_up_date": {"type": "string", "description": "Date YYYY-MM-DD"},
                "description": {"type": "string"},
                "activity_type": {"type": "string", "description": "todo, call, email, etc."}
            },
            "required": ["contact_id", "follow_up_date", "description"]
        }
    },
    "get_contact_history": {
        "description": "Get all activities and message history for a contact.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact_id": {"type": "integer", "description": "Odoo partner ID"}
            },
            "required": ["contact_id"]
        }
    },
    "update_pipeline_stage": {
        "description": "Move a CRM deal/opportunity to a new pipeline stage.",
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
                "serverInfo": {"name": "digital-fte-crm", "version": "1.0.0"}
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
            if tool_name == "find_contact":
                result = find_contact(args["query"])
            elif tool_name == "create_contact":
                result = create_contact(
                    args["name"], args.get("email", ""), args.get("phone", ""),
                    args.get("company", ""), args.get("notes", "")
                )
            elif tool_name == "log_interaction":
                result = log_interaction(
                    args["contact_id"], args["note"],
                    args.get("interaction_type", "note")
                )
            elif tool_name == "create_followup":
                result = create_followup(
                    args["contact_id"], args["follow_up_date"],
                    args["description"], args.get("activity_type", "todo")
                )
            elif tool_name == "get_contact_history":
                result = get_contact_history(args["contact_id"])
            elif tool_name == "update_pipeline_stage":
                result = update_pipeline_stage(args["lead_id"], args["stage_name"])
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

    parser = argparse.ArgumentParser(description="CRM MCP Server — Gold Tier")
    parser.add_argument("--mcp", action="store_true")
    parser.add_argument("--find-contact", metavar="QUERY")
    parser.add_argument("--contact-history", metavar="CONTACT_ID", type=int)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.mcp:
        run_mcp_server()
    elif args.find_contact:
        print(json.dumps(find_contact(args.find_contact), indent=2))
    elif args.contact_history:
        print(json.dumps(get_contact_history(args.contact_history), indent=2))
    else:
        run_mcp_server()
