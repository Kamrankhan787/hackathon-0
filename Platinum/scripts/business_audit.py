"""
Business Audit — Platinum Tier Digital FTE
Weekly cross-domain business performance audit (runs Friday 5PM).
Scans all vault queues, cross-references audit_log, flags anomalies.

Saves to: vault/Business_Audit/Audit_YYYY-MM-DD.md
Flags items for the next CEO Briefing.

Run:
  python scripts/business_audit.py --settings config/settings.json
  python scripts/business_audit.py --settings config/settings.json --force
"""

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)


# ── Queue analysis ────────────────────────────────────────────────────────────

def analyze_queue(path: Path, queue_name: str) -> dict:
    """Analyze a vault queue folder for stalled/overdue items."""
    if not path.exists():
        return {"name": queue_name, "total": 0, "urgent": 0, "stalled": [], "overdue": []}

    items = list(path.glob("*.md"))
    urgent = []
    stalled = []
    overdue = []
    now = datetime.now(timezone.utc)
    stale_threshold = timedelta(days=3)

    for f in items:
        try:
            content = f.read_text(encoding="utf-8", errors="ignore")
            meta = {}
            fm_match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
            if fm_match:
                for line in fm_match.group(1).splitlines():
                    if ":" in line:
                        k, _, v = line.partition(":")
                        meta[k.strip()] = v.strip()

            priority = meta.get("priority", "MEDIUM")
            created_str = meta.get("created", "")
            due_date = meta.get("due_date", "")

            if priority == "URGENT":
                urgent.append({"file": f.name, "priority": priority, "created": created_str})

            if created_str:
                try:
                    created_dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
                    if (now - created_dt) > stale_threshold:
                        stalled.append({
                            "file": f.name,
                            "priority": priority,
                            "created": created_str,
                            "days_old": (now - created_dt).days
                        })
                except (ValueError, TypeError):
                    pass

            if due_date:
                try:
                    due_dt = datetime.strptime(due_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    if due_dt < now:
                        overdue.append({
                            "file": f.name,
                            "due_date": due_date,
                            "days_overdue": (now - due_dt).days
                        })
                except (ValueError, TypeError):
                    pass

        except Exception as e:
            log.warning("Error analyzing %s: %s", f.name, e)

    return {
        "name": queue_name,
        "total": len(items),
        "urgent_count": len(urgent),
        "stalled_count": len(stalled),
        "overdue_count": len(overdue),
        "urgent": urgent[:5],
        "stalled": stalled[:5],
        "overdue": overdue[:5]
    }


def audit_all_queues(settings: dict) -> dict:
    """Audit all vault queues."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")

    def vault_dir(key: str, default_folder: str) -> str:
        return vault_cfg.get(key, str(Path(vault_path) / default_folder))

    queue_map = {
        "Inbox": vault_dir("inbox", "Inbox"),
        "Needs_Action": vault_dir("needs_action", "Needs_Action"),
        "Pending_Approval": vault_dir("pending_approval", "Pending_Approval"),
        "Finance_Queue": vault_dir("finance_queue", "Finance_Queue"),
        "Social_Queue": vault_dir("social_queue", "Social_Queue"),
        "Calendar_Queue": vault_dir("calendar_queue", "Calendar_Queue"),
        "Active_Projects": vault_dir("active_projects", "Active_Projects"),
    }

    results = {}
    for name, path_str in queue_map.items():
        results[name] = analyze_queue(Path(path_str), name)

    return results


# ── Audit log analysis ────────────────────────────────────────────────────────

def analyze_audit_log(settings: dict) -> dict:
    """Scan audit_log.md for patterns and anomalies over the past week."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    audit_log = Path(vault_cfg.get("audit_log", str(Path(vault_path) / "audit_log.md")))
    if not audit_log.exists():
        return {"error": "audit_log.md not found"}

    try:
        content = audit_log.read_text(encoding="utf-8")
        now = datetime.now(timezone.utc)
        week_ago = now - timedelta(days=7)

        action_counts = {}
        autonomous_count = 0
        error_count = 0
        escalation_count = 0
        recent_errors = []

        current_block = []
        for line in content.splitlines():
            if line.startswith("[") and "] ACTION:" in line:
                current_block = [line]
                try:
                    ts_str = line[1:line.index("]")]
                    ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    if ts >= week_ago:
                        action_type = line.split("ACTION:")[-1].strip()
                        action_counts[action_type] = action_counts.get(action_type, 0) + 1
                        if "AUTONOMOUS_ACTION" in action_type:
                            autonomous_count += 1
                        if "ERROR_ESCALATED" in action_type:
                            error_count += 1
                            recent_errors.append(line[:100])
                        if "escalat" in action_type.lower():
                            escalation_count += 1
                except (ValueError, IndexError):
                    pass

        return {
            "week_start": week_ago.isoformat(),
            "week_end": now.isoformat(),
            "total_actions": sum(action_counts.values()),
            "action_breakdown": action_counts,
            "autonomous_actions": autonomous_count,
            "errors_escalated": error_count,
            "escalations": escalation_count,
            "recent_errors": recent_errors[:5]
        }
    except Exception as e:
        return {"error": str(e)}


# ── Financial anomaly detection ───────────────────────────────────────────────

def detect_financial_anomalies(settings: dict) -> list:
    """Check Finance_Queue for anomalies."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    finance_path = Path(vault_cfg.get(
        "finance_queue",
        str(Path(vault_path) / "Finance_Queue")
    ))
    anomalies = []

    if not finance_path.exists():
        return anomalies

    now = datetime.now(timezone.utc)
    for f in finance_path.glob("*.md"):
        try:
            content = f.read_text(encoding="utf-8", errors="ignore")
            meta = {}
            fm_match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
            if fm_match:
                for line in fm_match.group(1).splitlines():
                    if ":" in line:
                        k, _, v = line.partition(":")
                        meta[k.strip()] = v.strip()

            amount_str = meta.get("amount", "0")
            try:
                amount = float(amount_str)
            except ValueError:
                amount = 0

            due_date = meta.get("due_date", "")
            if due_date:
                try:
                    due_dt = datetime.strptime(due_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    days_overdue = (now - due_dt).days
                    if days_overdue > 30:
                        anomalies.append({
                            "type": "overdue_invoice",
                            "file": f.name,
                            "amount": amount,
                            "days_overdue": days_overdue,
                            "severity": "HIGH" if days_overdue > 60 else "MEDIUM"
                        })
                except (ValueError, TypeError):
                    pass

            alert_above = settings.get("odoo", {}).get("alert_invoice_above", 1000)
            if amount > alert_above:
                anomalies.append({
                    "type": "large_invoice",
                    "file": f.name,
                    "amount": amount,
                    "threshold": alert_above,
                    "severity": "INFO"
                })

        except Exception as e:
            log.warning("Error checking %s: %s", f.name, e)

    return anomalies[:20]


# ── Unanswered communications ──────────────────────────────────────────────────

def find_unanswered_communications(settings: dict) -> list:
    """Find communications that appear unanswered (in Inbox/Needs_Action > 24h)."""
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    paths = [
        Path(vault_cfg.get("inbox", str(Path(vault_path) / "Inbox"))),
        Path(vault_cfg.get("needs_action", str(Path(vault_path) / "Needs_Action")))
    ]

    unanswered = []
    now = datetime.now(timezone.utc)
    threshold = timedelta(hours=24)

    for path in paths:
        if not path.exists():
            continue
        for f in path.glob("*.md"):
            try:
                content = f.read_text(encoding="utf-8", errors="ignore")
                meta = {}
                fm_match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
                if fm_match:
                    for line in fm_match.group(1).splitlines():
                        if ":" in line:
                            k, _, v = line.partition(":")
                            meta[k.strip()] = v.strip()

                created_str = meta.get("created", "")
                if created_str:
                    try:
                        created_dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
                        if (now - created_dt) > threshold:
                            unanswered.append({
                                "file": f.name,
                                "source": meta.get("source", "unknown"),
                                "sender": meta.get("sender", "unknown"),
                                "priority": meta.get("priority", "MEDIUM"),
                                "hours_waiting": round((now - created_dt).total_seconds() / 3600, 1),
                                "queue": path.name
                            })
                    except (ValueError, TypeError):
                        pass
            except Exception:
                pass

    return sorted(unanswered, key=lambda x: x.get("hours_waiting", 0), reverse=True)[:10]


# ── Report generation ─────────────────────────────────────────────────────────

def build_audit_report(settings: dict, queue_results: dict, audit_analysis: dict,
                        financial_anomalies: list, unanswered: list,
                        now: datetime, date_str: str) -> str:
    """Build the markdown audit report."""

    flags = []
    total_items = sum(q.get("total", 0) for q in queue_results.values())
    total_stalled = sum(q.get("stalled_count", 0) for q in queue_results.values())
    total_urgent = sum(q.get("urgent_count", 0) for q in queue_results.values())
    total_overdue = sum(q.get("overdue_count", 0) for q in queue_results.values())

    if total_urgent > 0:
        flags.append(f"FLAG: {total_urgent} URGENT items across all queues")
    if total_stalled > 3:
        flags.append(f"FLAG: {total_stalled} stalled items (>3 days old) across queues")
    if len(unanswered) > 5:
        flags.append(f"FLAG: {len(unanswered)} unanswered communications >24h")
    if financial_anomalies:
        overdue_fin = [a for a in financial_anomalies if a["type"] == "overdue_invoice"]
        if overdue_fin:
            flags.append(f"FLAG: {len(overdue_fin)} overdue invoices in Finance_Queue")
    errors = audit_analysis.get("errors_escalated", 0)
    if errors > 0:
        flags.append(f"FLAG: {errors} ERROR_ESCALATED events in audit log this week")

    flags_text = "\n".join(f"- {f}" for f in flags) if flags else "- No critical flags this week."

    queue_rows = "\n".join(
        f"| {name} | {data.get('total', 0)} | {data.get('urgent_count', 0)} | "
        f"{data.get('stalled_count', 0)} | {data.get('overdue_count', 0)} |"
        for name, data in queue_results.items()
    )

    if financial_anomalies:
        fin_items = "\n".join(
            f"- [{a['severity']}] {a['type']}: {a['file']} "
            f"(amount: ${a.get('amount', 0):,.2f}, "
            f"days overdue: {a.get('days_overdue', 'N/A')})"
            for a in financial_anomalies[:5]
        )
    else:
        fin_items = "- No financial anomalies detected."

    if unanswered:
        unanswered_text = "\n".join(
            f"- [{u['priority']}] {u['sender']} via {u['source']} "
            f"— {u['hours_waiting']}h waiting ({u['queue']})"
            for u in unanswered[:5]
        )
    else:
        unanswered_text = "- No unanswered communications past 24h."

    stalled_items = []
    for name, data in queue_results.items():
        for s in data.get("stalled", []):
            stalled_items.append(f"- [{name}] {s['file']} — {s.get('days_old', '?')} days old")
    stalled_text = "\n".join(stalled_items[:10]) if stalled_items else "- No stalled items."

    return f"""# Business Audit — {date_str}

Generated: {now.isoformat()}
Period: {(now - timedelta(days=7)).strftime('%Y-%m-%d')} to {date_str}

---

## Executive Flags

{flags_text}

---

## Queue Health Overview

| Queue | Total | Urgent | Stalled | Overdue |
|-------|-------|--------|---------|---------|
{queue_rows}
| **TOTAL** | **{total_items}** | **{total_urgent}** | **{total_stalled}** | **{total_overdue}** |

---

## Financial Anomalies

{fin_items}

---

## Unanswered Communications

{unanswered_text}

---

## Stalled Items

{stalled_text}

---

## Automation Performance (Past 7 Days)

| Metric | Count |
|--------|-------|
| Total actions | {audit_analysis.get('total_actions', 'N/A')} |
| Autonomous actions | {audit_analysis.get('autonomous_actions', 'N/A')} |
| Escalated errors | {audit_analysis.get('errors_escalated', 'N/A')} |
| Human escalations | {audit_analysis.get('escalations', 'N/A')} |

---

## Recommendations

1. {"Address " + str(total_urgent) + " URGENT items immediately" if total_urgent > 0 else "Continue monitoring — no urgent items"}
2. {"Review " + str(len(unanswered)) + " unanswered communications" if unanswered else "Communication response time is healthy"}
3. {"Investigate " + str(errors) + " escalated errors in orchestrator_log.md" if errors > 0 else "Automation system healthy"}
4. {"Clear " + str(total_stalled) + " stalled items from queues" if total_stalled > 0 else "Queue flow is healthy"}

---

*Generated by Platinum Tier Digital FTE — Business Audit System*
*Flags will be included in next Monday CEO Briefing*
"""


# ── Main ──────────────────────────────────────────────────────────────────────

def run_business_audit(settings: dict, force: bool = False) -> str:
    """Run the weekly business audit. Returns path to generated file."""
    now = datetime.now(timezone.utc)

    if not force:
        audit_day = settings.get("reporting", {}).get("business_audit_day", 4)  # Friday
        audit_hour = settings.get("reporting", {}).get("business_audit_hour", 17)
        if now.weekday() != audit_day or now.hour != audit_hour:
            log.debug("Not scheduled audit time. Use --force to override.")
            return ""

    log.info("Running Business Audit...")
    date_str = now.strftime("%Y-%m-%d")

    queue_results = audit_all_queues(settings)
    audit_analysis = analyze_audit_log(settings)
    financial_anomalies = detect_financial_anomalies(settings)
    unanswered = find_unanswered_communications(settings)

    report_content = build_audit_report(
        settings, queue_results, audit_analysis,
        financial_anomalies, unanswered, now, date_str
    )

    # Save report — use vault config or vault_path-based default
    vault_cfg = settings.get("vault", {})
    vault_path = settings.get("vault_path", "./vault")
    audit_path = Path(vault_cfg.get(
        "business_audit",
        str(Path(vault_path) / "Business_Audit")
    ))
    audit_path.mkdir(parents=True, exist_ok=True)
    output_file = audit_path / f"Audit_{date_str}.md"
    output_file.write_text(report_content, encoding="utf-8")
    log.info("Business Audit saved: %s", output_file)

    # Audit log entry
    audit_log = Path(vault_cfg.get("audit_log", str(Path(vault_path) / "audit_log.md")))
    total_flags = sum(1 for line in report_content.splitlines() if "FLAG:" in line)
    entry = (
        f"\n[{now.isoformat()}] ACTION: business_audit_generated\n"
        f"  File: {output_file.name}\n"
        f"  Flags found: {total_flags}\n"
        f"  Result: saved to Business_Audit/\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)

    return str(output_file)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Business Audit — Platinum Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--force", action="store_true", help="Run regardless of scheduled time")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())
    output = run_business_audit(settings, force=args.force)

    if output:
        print(f"Business Audit saved: {output}")
    else:
        print("Not scheduled time (Friday 5PM). Use --force to run now.")
