"""
CEO Briefing — Platinum Tier Digital FTE
Generates a structured Monday 7AM briefing from all data sources.
Uses Claude API to synthesize financial, social, and operational data.

Saves to: vault/CEO_Briefings/CEO_Briefing_YYYY-MM-DD.md
Updates: Dashboard.md with briefing link

Run:
  python scripts/ceo_briefing.py --settings config/settings.json
  python scripts/ceo_briefing.py --settings config/settings.json --force
"""

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

CLAUDE_MODEL = "claude-sonnet-4-6"

CEO_SYSTEM_PROMPT = """You are a Chief of Staff AI generating a CEO Briefing document.
Your job is to synthesize operational data into a structured, actionable briefing.
Be concise, factual, and prioritize what requires human attention.
Always output valid Markdown with the exact section headers specified.
Quantify everything — use numbers, not vague language.
Flag anomalies and bottlenecks explicitly.
"""


# ── Data gathering ────────────────────────────────────────────────────────────

def gather_financial_data(settings: dict) -> dict:
    """Pull financial summary from Odoo MCP server."""
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, "./mcp_servers/odoo_server.py", "--financial-summary"],
            capture_output=True, text=True, timeout=30,
            cwd=Path(__file__).parent.parent
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
    except Exception as e:
        log.warning("Could not fetch Odoo financial data: %s", e)

    return {"success": False, "error": "Odoo not available", "note": "Using placeholder data"}


def gather_outstanding_invoices(settings: dict) -> dict:
    """Pull outstanding invoices from Odoo."""
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, "./mcp_servers/odoo_server.py", "--get-outstanding"],
            capture_output=True, text=True, timeout=30,
            cwd=Path(__file__).parent.parent
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
    except Exception as e:
        log.warning("Could not fetch outstanding invoices: %s", e)

    return {"success": False, "error": "Odoo not available"}


def gather_queue_stats(settings: dict) -> dict:
    """Count items in each vault queue."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    queues = ["inbox", "needs_action", "pending_approval", "finance_queue",
              "social_queue", "calendar_queue", "active_projects"]
    stats = {}
    for q in queues:
        # Prefer explicit vault key, then fall back to vault_path-based default
        default = str(Path(vault_path) / q.replace('_', ' ').title().replace(' ', '_'))
        path = Path(vault_cfg.get(q, default))
        if path.exists():
            count = len(list(path.glob("*.md")))
            urgent = 0
            for f in path.glob("*.md"):
                content = f.read_text(encoding="utf-8", errors="ignore")
                if "priority: URGENT" in content or "[URGENT]" in f.name:
                    urgent += 1
            stats[q] = {"total": count, "urgent": urgent}
        else:
            stats[q] = {"total": 0, "urgent": 0}
    return stats


def gather_social_metrics(settings: dict) -> dict:
    """Pull social engagement summary."""
    try:
        import subprocess
        result = subprocess.run(
            [sys.executable, "./mcp_servers/social_server.py", "--engagement-summary"],
            capture_output=True, text=True, timeout=30,
            cwd=Path(__file__).parent.parent
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
    except Exception as e:
        log.warning("Could not fetch social metrics: %s", e)

    return {"success": False, "error": "Social metrics not available"}


def gather_audit_log_summary(settings: dict) -> dict:
    """Parse recent audit log for action patterns."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    audit_log = Path(vault_cfg.get("audit_log", str(Path(vault_path) / "audit_log.md")))
    if not audit_log.exists():
        return {"actions": [], "autonomous_count": 0, "error_count": 0}

    try:
        content = audit_log.read_text(encoding="utf-8")
        lines = content.splitlines()

        from datetime import timedelta
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        recent_lines = []
        in_recent = False
        for line in lines:
            if line.startswith("["):
                try:
                    ts_str = line[1:line.index("]")]
                    ts = datetime.fromisoformat(ts_str)
                    if ts >= week_ago:
                        in_recent = True
                    else:
                        in_recent = False
                except (ValueError, IndexError):
                    pass
            if in_recent:
                recent_lines.append(line)

        actions = [l for l in recent_lines if "ACTION:" in l]
        autonomous = [l for l in recent_lines if "AUTONOMOUS_ACTION" in l]
        errors = [l for l in recent_lines if "ERROR_ESCALATED" in l]

        return {
            "total_actions_week": len(actions),
            "autonomous_actions": len(autonomous),
            "errors_escalated": len(errors),
            "action_types": list(set(
                l.split("ACTION:")[-1].strip().split("\n")[0]
                for l in recent_lines if "ACTION:" in l
            ))[:10]
        }
    except Exception as e:
        return {"error": str(e)}


def gather_business_audit_flags(settings: dict) -> list:
    """Check if there are recent Business Audit flags."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    audit_path = Path(vault_cfg.get(
        "business_audit",
        str(Path(vault_path) / "Business_Audit")
    ))
    if not audit_path.exists():
        return []

    flags = []
    for f in sorted(audit_path.glob("Audit_*.md"), reverse=True)[:1]:
        content = f.read_text(encoding="utf-8", errors="ignore")
        for line in content.splitlines():
            if line.startswith("- FLAG:") or "FLAG:" in line:
                flags.append(line.strip())
    return flags[:10]


# ── Claude synthesis ──────────────────────────────────────────────────────────

def synthesize_briefing(state_snapshot: dict, settings: dict) -> str:
    """Call Claude API to synthesize the CEO Briefing."""
    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    model = settings.get("ralph_wiggum", {}).get("model", CLAUDE_MODEL)

    prompt = f"""Generate a CEO Briefing based on the following operational data snapshot.
Use the exact section structure specified. Be specific with numbers. Flag anomalies.

DATA SNAPSHOT:
{json.dumps(state_snapshot, indent=2, default=str)}

Generate the briefing now. Start with the header line exactly as shown in the format."""

    response = client.messages.create(
        model=model,
        max_tokens=3000,
        system=CEO_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}]
    )
    return response.content[0].text


def build_briefing_format(data: dict, date_str: str, week_num: int, now: datetime) -> str:
    """Build the structured briefing document."""
    financial = data.get("financial", {})
    invoices = data.get("invoices", {})
    queues = data.get("queue_stats", {})
    social = data.get("social", {})
    audit = data.get("audit_summary", {})
    flags = data.get("audit_flags", [])

    revenue = financial.get("total_revenue_mtd", "N/A")
    expenses = financial.get("total_expenses_mtd", "N/A")
    received = financial.get("total_received_mtd", "N/A")
    net = financial.get("net_profit_mtd", "N/A")
    outstanding = financial.get("total_outstanding", "N/A")
    outstanding_count = financial.get("outstanding_invoice_count", "N/A")

    overdue_count = invoices.get("overdue_count", 0)
    overdue_total = sum(float(inv.get("amount_residual", 0)) for inv in invoices.get("overdue", []))

    inbox_total = queues.get("inbox", {}).get("total", 0)
    inbox_urgent = queues.get("inbox", {}).get("urgent", 0)
    na_total = queues.get("needs_action", {}).get("total", 0)
    pending_total = queues.get("pending_approval", {}).get("total", 0)
    finance_total = queues.get("finance_queue", {}).get("total", 0)
    social_total = queues.get("social_queue", {}).get("total", 0)
    projects_total = queues.get("active_projects", {}).get("total", 0)

    total_actions = audit.get("total_actions_week", 0)
    auto_actions = audit.get("autonomous_actions", 0)
    errors = audit.get("errors_escalated", 0)

    flags_section = "\n".join(f"- {f}" for f in flags) if flags else "- No flags this week."

    fb_metrics = social.get("platforms", {}).get("facebook", {})
    ig_metrics = social.get("platforms", {}).get("instagram", {})

    return f"""# CEO Briefing — {date_str}

Generated: {now.isoformat()} | Week: {week_num}

---

## Revenue Summary

| Metric | Value |
|--------|-------|
| Total income (MTD) | ${revenue if isinstance(revenue, str) else f"{revenue:,.2f}"} |
| Payment received (MTD) | ${received if isinstance(received, str) else f"{received:,.2f}"} |
| Outstanding invoices | {outstanding_count} invoices (${outstanding if isinstance(outstanding, str) else f"{outstanding:,.2f}"} total) |
| Overdue invoices | {overdue_count} (${overdue_total:,.2f} overdue) |

---

## Expense Analysis

| Metric | Value |
|--------|-------|
| Total expenses (MTD) | ${expenses if isinstance(expenses, str) else f"{expenses:,.2f}"} |
| Net profit (MTD) | ${net if isinstance(net, str) else f"{net:,.2f}"} |

*Full expense report: run `python scripts/business_audit.py --expense-detail`*

---

## Client Activity

| Queue | Total | Urgent |
|-------|-------|--------|
| Inbox | {inbox_total} | {inbox_urgent} |
| Needs Action | {na_total} | — |
| Pending Approval | {pending_total} | — |
| Finance Queue | {finance_total} | — |
| Social Queue | {social_total} | — |
| Active Projects | {projects_total} | — |

**This week:** {total_actions} total actions | {auto_actions} autonomous | {errors} escalated errors

---

## Social Media Performance

**Facebook:** {fb_metrics.get("metrics", {}).get("page_engaged_users", "N/A")} engaged users this week
**Instagram:** {ig_metrics.get("followers_count", "N/A")} followers | {ig_metrics.get("media_count", "N/A")} posts
**Twitter:** See `vault/Social_Queue/` for pending items

*Full social metrics: run `python mcp_servers/social_server.py --engagement-summary`*

---

## Bottleneck Identification

{flags_section}

{"WARNING: " + str(inbox_urgent) + " URGENT items in Inbox require immediate attention." if inbox_urgent > 0 else "No urgent inbox items."}
{"WARNING: " + str(overdue_count) + " overdue invoices require follow-up." if overdue_count > 0 else "No overdue invoices."}
{"WARNING: " + str(errors) + " escalated errors need investigation." if errors > 0 else "No system errors this week."}

---

## Action Items (Priority Order)

1. {"Review " + str(inbox_urgent) + " URGENT inbox items" if inbox_urgent > 0 else "Monitor inbox (no urgent items)"}
2. {"Follow up on " + str(overdue_count) + " overdue invoices ($" + f"{overdue_total:,.2f}" + ")" if overdue_count > 0 else "No overdue invoice follow-up needed"}
3. {"Review " + str(pending_total) + " items pending approval" if pending_total > 0 else "No pending approvals"}
4. {"Address " + str(errors) + " system errors in orchestrator_log.md" if errors > 0 else "System operating normally"}

---

## Week Ahead

- Next CEO Briefing: Next Monday 7:00 AM
- Next Business Audit: Friday 5:00 PM
- Review active projects: {projects_total} in progress

---

*Generated by Platinum Tier Digital FTE — CEO Briefing System*
*Data sources: Odoo XMLRPC, Vault queues, Audit log, Social metrics*
"""


# ── Main ──────────────────────────────────────────────────────────────────────

def generate_ceo_briefing(settings: dict, force: bool = False) -> str:
    """Generate the CEO Briefing. Returns path to generated file."""
    now = datetime.now(timezone.utc)

    if not force:
        briefing_day = settings.get("reporting", {}).get("ceo_briefing_day", 0)
        briefing_hour = settings.get("reporting", {}).get("ceo_briefing_hour", 7)
        if now.weekday() != briefing_day or now.hour != briefing_hour:
            log.debug("Not the scheduled briefing time. Use --force to override.")
            return ""

    log.info("Generating CEO Briefing...")

    state_snapshot = {
        "generated_at": now.isoformat(),
        "financial": gather_financial_data(settings),
        "invoices": gather_outstanding_invoices(settings),
        "queue_stats": gather_queue_stats(settings),
        "social": gather_social_metrics(settings),
        "audit_summary": gather_audit_log_summary(settings),
        "audit_flags": gather_business_audit_flags(settings)
    }

    date_str = now.strftime("%Y-%m-%d")
    week_num = now.isocalendar()[1]

    briefing_content = ""
    try:
        if os.getenv("ANTHROPIC_API_KEY"):
            claude_content = synthesize_briefing(state_snapshot, settings)
            if "# CEO Briefing" not in claude_content:
                claude_content = f"# CEO Briefing — {date_str}\n\nGenerated: {now.isoformat()} | Week: {week_num}\n\n" + claude_content
            briefing_content = claude_content
        else:
            log.warning("ANTHROPIC_API_KEY not set — using template-based briefing")
            briefing_content = build_briefing_format(state_snapshot, date_str, week_num, now)
    except Exception as e:
        log.warning("Claude synthesis failed (%s) — falling back to template", e)
        briefing_content = build_briefing_format(state_snapshot, date_str, week_num, now)

    # Save briefing — use vault config or vault_path-based default
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    briefings_path = Path(vault_cfg.get(
        "ceo_briefings",
        str(Path(vault_path) / "CEO_Briefings")
    ))
    briefings_path.mkdir(parents=True, exist_ok=True)
    output_file = briefings_path / f"CEO_Briefing_{date_str}.md"
    output_file.write_text(briefing_content, encoding="utf-8")
    log.info("CEO Briefing saved: %s", output_file)

    _update_dashboard(settings, output_file, date_str, now)

    # Audit log
    audit_log = Path(vault_cfg.get("audit_log", str(Path(vault_path) / "audit_log.md")))
    entry = (
        f"\n[{now.isoformat()}] ACTION: ceo_briefing_generated\n"
        f"  File: {output_file.name}\n"
        f"  Week: {week_num}\n"
        f"  Result: saved to CEO_Briefings/\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)

    return str(output_file)


def _update_dashboard(settings: dict, briefing_file: Path, date_str: str, now: datetime):
    """Update Dashboard.md with the latest CEO Briefing link."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    dashboard = Path(vault_cfg.get("dashboard", str(Path(vault_path) / "Dashboard.md")))
    if not dashboard.exists():
        return

    content = dashboard.read_text(encoding="utf-8")
    briefing_section = f"\n## Latest CEO Briefing\n\n[{date_str} Briefing]({briefing_file})\nGenerated: {now.isoformat()}\n"

    if "## Latest CEO Briefing" in content:
        import re
        content = re.sub(
            r"## Latest CEO Briefing.*?(?=\n## |\Z)",
            briefing_section.strip() + "\n\n",
            content, flags=re.DOTALL
        )
    else:
        content += "\n" + briefing_section

    dashboard.write_text(content, encoding="utf-8")


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="CEO Briefing Generator — Platinum Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--force", action="store_true", help="Generate regardless of scheduled time")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())
    output = generate_ceo_briefing(settings, force=args.force)

    if output:
        print(f"CEO Briefing generated: {output}")
    else:
        print("Not scheduled time. Use --force to generate now.")
