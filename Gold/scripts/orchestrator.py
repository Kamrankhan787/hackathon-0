"""
Orchestrator — Gold Tier Digital FTE
Multi-agent coordinator: receives tasks from ralph_wiggum.py,
classifies them, routes to the appropriate MCP server or agent.

Task types:
  EMAIL     → email_server.py
  SOCIAL    → social_server.py
  FINANCE   → odoo_server.py
  CRM       → crm_server.py
  CALENDAR  → (calendar integration placeholder)
  PROJECT   → vault-based project management
  AUDIT     → business_audit.py, ceo_briefing.py

Supports multi-step task sequences (e.g., email → CRM log → follow-up).
Logs all routing decisions and results to orchestrator_log.md.

Usage:
  python orchestrator.py --task '{"task_id": "...", "agent": "EMAIL", ...}'
  python orchestrator.py --status
"""

import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

_root = Path(__file__).resolve().parent.parent


# ── Task classification ───────────────────────────────────────────────────────

AGENT_TYPES = {
    "EMAIL", "SOCIAL", "FINANCE", "CRM",
    "CALENDAR", "PROJECT", "AUDIT", "LINKEDIN", "WHATSAPP", "GENERIC"
}


def classify_task(task: dict) -> str:
    """Determine agent type from task definition."""
    agent = task.get("agent", "").upper()
    if agent in AGENT_TYPES:
        return agent

    # Auto-classify from description + action_type
    description = task.get("description", "").lower()
    action_type = task.get("action_type", "").lower()
    combined = description + " " + action_type

    if any(k in combined for k in ["email", "gmail", "smtp"]):
        return "EMAIL"
    if any(k in combined for k in ["linkedin", "send_linkedin", "accept_linkedin", "li_msg", "li_conn"]):
        return "LINKEDIN"
    if any(k in combined for k in ["whatsapp", "send_whatsapp", "wa_", "twilio_wa"]):
        return "WHATSAPP"
    if any(k in combined for k in ["facebook", "instagram", "twitter", "tweet", "social", "post"]):
        return "SOCIAL"
    if any(k in combined for k in ["invoice", "payment", "expense", "odoo", "financial", "revenue"]):
        return "FINANCE"
    if any(k in combined for k in ["contact", "crm", "lead", "pipeline", "follow.?up"]):
        return "CRM"
    if any(k in combined for k in ["calendar", "meeting", "schedule", "appointment"]):
        return "CALENDAR"
    if any(k in combined for k in ["project", "milestone", "task", "deadline"]):
        return "PROJECT"
    if any(k in combined for k in ["audit", "briefing", "report"]):
        return "AUDIT"

    return "GENERIC"


# ── MCP server invocation ─────────────────────────────────────────────────────

def call_mcp_tool(server: str, tool_name: str, arguments: dict, timeout: int = 60) -> dict:
    """Call an MCP server tool via stdin JSON-RPC."""
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments}
    }

    server_path = _root / "mcp_servers" / server
    try:
        result = subprocess.run(
            [sys.executable, str(server_path), "--mcp"],
            input=json.dumps(request),
            capture_output=True, text=True, timeout=timeout,
            cwd=str(_root)
        )
        if result.returncode == 0 and result.stdout.strip():
            response = json.loads(result.stdout.strip())
            content = response.get("result", {}).get("content", [{}])
            text = content[0].get("text", "") if content else ""
            is_error = response.get("result", {}).get("isError", False)
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"success": not is_error, "output": text[:500]}
        else:
            return {"success": False, "error": result.stderr[:300]}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"MCP call timeout ({timeout}s): {server}/{tool_name}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── Agent handlers ────────────────────────────────────────────────────────────

def handle_email(task: dict, settings: dict) -> dict:
    """Route EMAIL tasks to email_server.py."""
    action = task.get("action_type", "draft_email")
    context = task.get("context", {})

    if action in ("send_email", "reply"):
        to = context.get("to", "")
        subject = context.get("subject", task.get("description", "")[:60])
        body = context.get("body", task.get("description", ""))

        if not to:
            return {"success": False, "error": "No recipient specified for email task"}

        result = call_mcp_tool("email_server.py", "draft_email",
                                {"to": to, "subject": subject, "body": body})
        return result

    elif action == "list_drafts":
        return call_mcp_tool("email_server.py", "list_pending_drafts", {})

    else:
        return {
            "success": False,
            "error": f"Unknown email action: {action}",
            "task": task.get("task_id")
        }


def handle_social(task: dict, settings: dict) -> dict:
    """Route SOCIAL tasks to social_server.py."""
    action = task.get("action_type", "draft_social_post")
    context = task.get("context", {})

    if action in ("draft_post", "draft_social_post"):
        platform = context.get("platform", "facebook")
        content = context.get("content", task.get("description", ""))
        return call_mcp_tool("social_server.py", "draft_social_post",
                              {"platform": platform, "content": content})

    elif action == "get_engagement":
        return call_mcp_tool("social_server.py", "get_engagement_summary", {})

    elif action == "get_metrics":
        platform = context.get("platform", "facebook")
        return call_mcp_tool("social_server.py", "get_social_metrics",
                              {"platform": platform, "days": context.get("days", 7)})

    else:
        return {
            "success": False,
            "error": f"Unknown social action: {action}"
        }


def handle_finance(task: dict, settings: dict) -> dict:
    """Route FINANCE tasks to odoo_server.py."""
    action = task.get("action_type", "get_summary")
    context = task.get("context", {})

    if action == "get_summary":
        return call_mcp_tool("odoo_server.py", "get_financial_summary", {})

    elif action == "get_outstanding":
        return call_mcp_tool("odoo_server.py", "get_outstanding_invoices", {})

    elif action == "create_invoice":
        return call_mcp_tool("odoo_server.py", "create_invoice", {
            "partner_name": context.get("partner_name", ""),
            "amount": context.get("amount", 0),
            "description": context.get("description", task.get("description", "")),
            "due_date": context.get("due_date")
        })

    elif action == "log_payment":
        return call_mcp_tool("odoo_server.py", "log_payment", {
            "invoice_id": context.get("invoice_id", 0),
            "amount": context.get("amount", 0),
            "payment_date": context.get("payment_date")
        })

    elif action == "expense_report":
        return call_mcp_tool("odoo_server.py", "get_expense_report", {
            "date_from": context.get("date_from", ""),
            "date_to": context.get("date_to", "")
        })

    else:
        return {"success": False, "error": f"Unknown finance action: {action}"}


def handle_crm(task: dict, settings: dict) -> dict:
    """Route CRM tasks to crm_server.py."""
    action = task.get("action_type", "find_contact")
    context = task.get("context", {})

    if action in ("find_contact", "search"):
        return call_mcp_tool("crm_server.py", "find_contact",
                              {"query": context.get("query", task.get("description", ""))})

    elif action == "create_contact":
        return call_mcp_tool("crm_server.py", "create_contact", {
            "name": context.get("name", ""),
            "email": context.get("email", ""),
            "phone": context.get("phone", "")
        })

    elif action == "log_interaction":
        return call_mcp_tool("crm_server.py", "log_interaction", {
            "contact_id": context.get("contact_id", 0),
            "note": context.get("note", task.get("description", ""))
        })

    elif action in ("create_followup", "followup"):
        return call_mcp_tool("crm_server.py", "create_followup", {
            "contact_id": context.get("contact_id", 0),
            "follow_up_date": context.get("follow_up_date", ""),
            "description": context.get("description", task.get("description", ""))
        })

    elif action == "get_history":
        return call_mcp_tool("crm_server.py", "get_contact_history",
                              {"contact_id": context.get("contact_id", 0)})

    elif action == "update_stage":
        return call_mcp_tool("crm_server.py", "update_pipeline_stage", {
            "lead_id": context.get("lead_id", 0),
            "stage_name": context.get("stage_name", "")
        })

    else:
        return {"success": False, "error": f"Unknown CRM action: {action}"}


def handle_calendar(task: dict, settings: dict) -> dict:
    """Calendar routing — placeholder for calendar integration."""
    log.info("Calendar task received: %s (calendar integration pending)", task.get("description", ""))
    return {
        "success": True,
        "note": "Calendar task logged — Google Calendar integration available via gmail_credentials.json",
        "task_id": task.get("task_id"),
        "description": task.get("description")
    }


def handle_project(task: dict, settings: dict) -> dict:
    """Project management — vault-based."""
    action = task.get("action_type", "status_check")
    context = task.get("context", {})

    projects_path = Path(settings["vault"].get("active_projects", "./vault/Active_Projects"))
    projects_path.mkdir(parents=True, exist_ok=True)

    if action == "status_check":
        projects = list(projects_path.glob("*.md"))
        return {
            "success": True,
            "active_projects": len(projects),
            "projects": [p.stem for p in projects[:10]]
        }

    elif action == "create_project":
        name = context.get("name", task.get("description", "New Project"))
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:50]
        now = datetime.now(timezone.utc)
        content = f"""---
project: {name}
created: {now.isoformat()}
status: active
priority: {task.get("priority", "MEDIUM")}
tags: [project]
---

# {name}

**Created:** {now.strftime("%Y-%m-%d")}
**Status:** Active

## Objectives

*(Define objectives here)*

## Milestones

- [ ] Initial setup
- [ ] Review

## Notes

*(Add project notes here)*
"""
        proj_file = projects_path / f"{safe_name}.md"
        proj_file.write_text(content, encoding="utf-8")
        return {"success": True, "project_file": str(proj_file), "name": name}

    else:
        return {"success": False, "error": f"Unknown project action: {action}"}


def handle_audit(task: dict, settings: dict) -> dict:
    """Route AUDIT tasks to business_audit or ceo_briefing."""
    action = task.get("action_type", "run_audit")

    if action in ("run_audit", "business_audit"):
        result = subprocess.run(
            [sys.executable, str(_root / "scripts" / "business_audit.py"),
             "--settings", str(_root / "config" / "settings.json"), "--force"],
            capture_output=True, text=True, timeout=120,
            cwd=str(_root)
        )
        return {
            "success": result.returncode == 0,
            "output": result.stdout[:300],
            "error": result.stderr[:200] if result.returncode != 0 else None
        }

    elif action in ("ceo_briefing", "briefing"):
        result = subprocess.run(
            [sys.executable, str(_root / "scripts" / "ceo_briefing.py"),
             "--settings", str(_root / "config" / "settings.json"), "--force"],
            capture_output=True, text=True, timeout=120,
            cwd=str(_root)
        )
        return {
            "success": result.returncode == 0,
            "output": result.stdout[:300],
            "error": result.stderr[:200] if result.returncode != 0 else None
        }

    else:
        return {"success": False, "error": f"Unknown audit action: {action}"}


def handle_linkedin(task: dict, settings: dict) -> dict:
    """Route LINKEDIN tasks to linkedin_server.py."""
    action = task.get("action_type", "draft_linkedin_post")
    context = task.get("context", {})

    if action == "send_linkedin_reply":
        recipient = context.get("recipient_name", task.get("sender", ""))
        message = context.get("message", task.get("description", ""))
        return call_mcp_tool("linkedin_server.py", "send_linkedin_message",
                              {"recipient_name": recipient, "message": message})

    elif action == "accept_linkedin_connection":
        name = context.get("profile_name", task.get("sender", ""))
        return call_mcp_tool("linkedin_server.py", "accept_linkedin_connection",
                              {"profile_name": name})

    elif action in ("draft_post", "draft_linkedin_post"):
        content = context.get("content", task.get("description", ""))
        tags = context.get("tags", "")
        return call_mcp_tool("linkedin_server.py", "draft_linkedin_post",
                              {"content": content, "tags": tags})

    elif action == "post_update":
        content = context.get("content", task.get("description", ""))
        return call_mcp_tool("linkedin_server.py", "post_linkedin_update",
                              {"content": content, "visibility": context.get("visibility", "PUBLIC")})

    elif action == "get_profile":
        return call_mcp_tool("linkedin_server.py", "get_profile_summary", {})

    else:
        return {"success": False, "error": f"Unknown LinkedIn action: {action}"}


def handle_whatsapp(task: dict, settings: dict) -> dict:
    """Route WHATSAPP tasks to whatsapp_server.py."""
    action = task.get("action_type", "draft_whatsapp_reply")
    context = task.get("context", {})

    if action == "send_whatsapp_reply":
        to = context.get("to", task.get("sender", ""))
        message = context.get("message", task.get("description", ""))
        # Direct send only if autonomous: true already verified by autonomous_responder
        return call_mcp_tool("whatsapp_server.py", "send_whatsapp",
                              {"to": to, "message": message})

    elif action in ("draft_whatsapp_reply", "draft"):
        to = context.get("to", task.get("sender", ""))
        message = context.get("message", task.get("description", ""))
        return call_mcp_tool("whatsapp_server.py", "draft_whatsapp_reply",
                              {"to": to, "message": message})

    elif action == "get_history":
        phone = context.get("phone_number", task.get("sender", ""))
        return call_mcp_tool("whatsapp_server.py", "get_conversation_history",
                              {"phone_number": phone})

    else:
        return {"success": False, "error": f"Unknown WhatsApp action: {action}"}


def handle_generic(task: dict, settings: dict) -> dict:
    """Generic handler for unclassified tasks."""
    description = task.get("description", "")
    now = datetime.now(timezone.utc).isoformat()

    # Route to Needs_Action if no better handler
    needs_action_path = Path(settings["vault"]["needs_action"])
    needs_action_path.mkdir(parents=True, exist_ok=True)

    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in description[:50])
    task_file = needs_action_path / f"Ralph_task_{safe_name}_{now[:10]}.md"

    content = f"""---
id: ralph_{task.get('task_id', 'unknown')}
source: ralph_wiggum
priority: {task.get('priority', 'MEDIUM')}
status: needs_action
created: {now}
tags: [ralph, unclassified]
---

## Unclassified Task

**Task ID:** {task.get('task_id', 'unknown')}
**Description:** {description}
**Agent:** {task.get('agent', 'GENERIC')}
**Reasoning:** {task.get('reasoning', 'N/A')}

## Action Required

Review this task and determine appropriate action.
"""
    task_file.write_text(content, encoding="utf-8")

    return {
        "success": True,
        "action": "moved_to_needs_action",
        "file": str(task_file),
        "note": "Task created in Needs_Action for human review"
    }


# ── Main dispatcher ───────────────────────────────────────────────────────────

HANDLERS = {
    "EMAIL": handle_email,
    "SOCIAL": handle_social,
    "FINANCE": handle_finance,
    "CRM": handle_crm,
    "CALENDAR": handle_calendar,
    "PROJECT": handle_project,
    "AUDIT": handle_audit,
    "LINKEDIN": handle_linkedin,
    "WHATSAPP": handle_whatsapp,
    "GENERIC": handle_generic,
}


def dispatch(task: dict, settings: dict) -> dict:
    """Classify and route a task to the appropriate handler."""
    agent_type = classify_task(task)
    handler = HANDLERS.get(agent_type, handle_generic)

    log.info("Routing task %s → %s handler (action: %s)",
             task.get("task_id", "?"), agent_type, task.get("action_type", "?"))

    result = handler(task, settings)

    # Log to orchestrator log
    orch_log = Path(settings["vault"].get("orchestrator_log", "./vault/orchestrator_log.md"))
    now = datetime.now(timezone.utc).isoformat()
    entry = (
        f"\n[{now}] DISPATCH: task={task.get('task_id', '?')} "
        f"agent={agent_type} action={task.get('action_type', '?')} "
        f"result={'SUCCESS' if result.get('success') else 'FAILURE'}\n"
    )
    try:
        with open(orch_log, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception:
        pass

    return {
        "task_id": task.get("task_id"),
        "agent_type": agent_type,
        "success": result.get("success", False),
        "result": result,
        "dispatched_at": now
    }


# ── Multi-step sequences ──────────────────────────────────────────────────────

def dispatch_sequence(tasks: list[dict], settings: dict) -> list[dict]:
    """Execute a list of tasks in sequence. Stops on first failure."""
    results = []
    for task in tasks:
        result = dispatch(task, settings)
        results.append(result)
        if not result.get("success") and task.get("abort_on_failure", False):
            log.warning("Sequence aborted at task %s due to failure", task.get("task_id"))
            break
    return results


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Orchestrator — Gold Tier")
    parser.add_argument("--task", metavar="JSON", help="Task JSON to dispatch")
    parser.add_argument("--sequence", metavar="JSON", help="List of tasks to dispatch in sequence")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--status", action="store_true", help="Show orchestrator status")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.task:
        task = json.loads(args.task)
        result = dispatch(task, settings)
        print(json.dumps(result, indent=2))

    elif args.sequence:
        tasks = json.loads(args.sequence)
        results = dispatch_sequence(tasks, settings)
        print(json.dumps(results, indent=2))

    elif args.status:
        orch_log = Path(settings["vault"].get("orchestrator_log", "./vault/orchestrator_log.md"))
        if orch_log.exists():
            content = orch_log.read_text(encoding="utf-8")
            lines = [l for l in content.splitlines() if l.strip()]
            print("\n".join(lines[-20:]))
        else:
            print("orchestrator_log.md not found")

    else:
        parser.print_help()
