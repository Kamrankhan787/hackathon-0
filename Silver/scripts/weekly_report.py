"""
Weekly Report Generator — Silver Tier Digital FTE
Reads audit_log.md and vault folder states to produce a weekly
performance report with KPIs, trends, and recommendations.

Scheduled: Every Monday at 7:00 AM (via scheduler.py).
Output: /Reports/Weekly_YYYY-MM-DD.md
"""

import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)


# ── Audit log parsing ─────────────────────────────────────────────────────────

def parse_audit_log(audit_log_path: Path, since: datetime) -> list[dict]:
    """Parse audit log entries from the last 7 days."""
    entries = []
    if not audit_log_path.exists():
        return entries

    content = audit_log_path.read_text(encoding="utf-8")
    # Each entry starts with [ISO_TIMESTAMP] ACTION: ...
    pattern = re.compile(
        r"\[(\d{4}-\d{2}-\d{2}T[\d:.+Z-]+)\]\s+ACTION:\s+(\S+)(.*?)(?=\n\[|\Z)",
        re.DOTALL
    )

    for match in pattern.finditer(content):
        try:
            ts = datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
            if ts < since:
                continue
        except ValueError:
            continue

        action = match.group(2)
        details_text = match.group(3)

        details = {}
        for line in details_text.splitlines():
            if ":" in line.strip():
                k, _, v = line.strip().partition(":")
                details[k.strip()] = v.strip()

        entries.append({
            "timestamp": ts,
            "action": action,
            "details": details
        })

    return entries


# ── Vault metrics ─────────────────────────────────────────────────────────────

def count_folder_items(folder: Path) -> dict:
    if not folder.exists():
        return {"total": 0, "urgent": 0, "high": 0, "medium": 0, "low": 0}

    files = list(folder.glob("*.md"))
    counts = {"total": len(files), "urgent": 0, "high": 0, "medium": 0, "low": 0}

    for f in files:
        name_upper = f.name.upper()
        if "[URGENT]" in name_upper:
            counts["urgent"] += 1
        elif "[HIGH]" in name_upper:
            counts["high"] += 1
        elif "[MEDIUM]" in name_upper:
            counts["medium"] += 1
        else:
            counts["low"] += 1

    return counts


def get_channel_breakdown(entries: list[dict]) -> dict:
    channels = defaultdict(int)
    for e in entries:
        action = e["action"]
        if "gmail" in action:
            channels["Gmail"] += 1
        elif "whatsapp" in action:
            channels["WhatsApp"] += 1
        elif "linkedin" in action:
            channels["LinkedIn"] += 1
        elif "filesystem" in action:
            channels["Filesystem"] += 1
        elif "slack" in action:
            channels["Slack"] += 1
    return dict(channels)


def get_triage_accuracy(entries: list[dict]) -> tuple[int, int, float]:
    """Returns (total_auto_triaged, total_overrides, accuracy_rate)."""
    auto_triaged = sum(1 for e in entries if e["action"] == "auto_triage")
    overrides = sum(1 for e in entries if "override" in e["action"].lower())
    if auto_triaged == 0:
        return 0, 0, 0.0
    accuracy = max(0.0, (auto_triaged - overrides) / auto_triaged * 100)
    return auto_triaged, overrides, round(accuracy, 1)


def get_draft_stats(entries: list[dict]) -> tuple[int, int]:
    """Returns (drafts_created, drafts_approved)."""
    created = sum(1 for e in entries if e["action"] == "draft_response")
    approved = sum(1 for e in entries if e["action"] == "approval_workflow"
                   and e["details"].get("Decision") == "approved"
                   and "email" in e["details"].get("Action type", "").lower())
    return created, approved


def get_top_senders(entries: list[dict], top_n: int = 5) -> list[tuple[str, int]]:
    senders = defaultdict(int)
    for e in entries:
        sender = e["details"].get("Sender") or e["details"].get("From", "")
        if sender:
            senders[sender.split("<")[0].strip()] += 1
    return sorted(senders.items(), key=lambda x: x[1], reverse=True)[:top_n]


# ── Report builder ────────────────────────────────────────────────────────────

def build_report(settings: dict, week_start: datetime, week_end: datetime,
                 entries: list[dict]) -> str:
    vault = settings["vault"]

    # Folder state
    inbox = count_folder_items(Path(vault["inbox"]))
    needs_action = count_folder_items(Path(vault["needs_action"]))
    drafts = count_folder_items(Path(vault["drafts"]))
    done = count_folder_items(Path(vault["done"]))
    archive = count_folder_items(Path(vault["archive"]))

    # Metrics
    channel_breakdown = get_channel_breakdown(entries)
    total_received = sum(1 for e in entries if "intake" in e["action"])
    auto_triaged, overrides, accuracy = get_triage_accuracy(entries)
    drafts_created, drafts_approved = get_draft_stats(entries)
    top_senders = get_top_senders(entries)

    # Plans generated
    plans_generated = sum(1 for e in entries if e["action"] == "plan_generated")
    approved_actions = sum(1 for e in entries if e["action"] == "approval_workflow"
                          and e["details"].get("Decision") == "approved")
    rejected_actions = sum(1 for e in entries if e["action"] == "approval_workflow"
                          and e["details"].get("Decision") == "rejected")

    # Recommendations
    recommendations = []
    if accuracy < 80 and auto_triaged > 5:
        recommendations.append("Triage accuracy below 80% — review and update triage rules in `memory_vault.md`.")
    if inbox["urgent"] > 0:
        recommendations.append(f"{inbox['urgent']} URGENT item(s) still in Inbox — address immediately.")
    if needs_action["total"] > 20:
        recommendations.append("Backlog growing — consider delegating or archiving stale items.")
    if drafts_created > 0 and drafts_approved == 0:
        recommendations.append("Drafts created but none approved this week — review pending drafts.")
    if not recommendations:
        recommendations.append("System operating within targets. Consider upgrading to Gold tier for autonomous sending.")

    # Channel breakdown table
    channel_rows = "\n".join(
        f"| {ch} | {cnt} |" for ch, cnt in channel_breakdown.items()
    ) or "| — | 0 |"

    # Top senders table
    sender_rows = "\n".join(
        f"| {sender[:40]} | {cnt} |" for sender, cnt in top_senders
    ) or "| — | 0 |"

    report_date = week_end.strftime("%Y-%m-%d")
    report = f"""# 📊 Weekly Performance Report

**Period:** {week_start.strftime('%Y-%m-%d')} → {week_end.strftime('%Y-%m-%d')}
**Generated:** {datetime.now(timezone.utc).isoformat()}
**Tier:** Silver

---

## 1. Volume Metrics

| Metric | Count |
|--------|-------|
| Total items received | {total_received} |
| Auto-triaged | {auto_triaged} |
| Human overrides | {overrides} |
| Plans generated | {plans_generated} |
| Approvals granted | {approved_actions} |
| Approvals rejected | {rejected_actions} |

### By Channel

| Channel | Items |
|---------|-------|
{channel_rows}

---

## 2. Triage Accuracy

| Metric | Value |
|--------|-------|
| Auto-triaged | {auto_triaged} |
| Overrides | {overrides} |
| **Accuracy Rate** | **{accuracy}%** |
| Target | 80% |
| Status | {"✅ On target" if accuracy >= 80 else "⚠️ Below target"} |

---

## 3. Response Drafting

| Metric | Count |
|--------|-------|
| Drafts created | {drafts_created} |
| Drafts approved | {drafts_approved} |
| Approval rate | {f"{drafts_approved/drafts_created*100:.0f}%" if drafts_created > 0 else "—"} |

---

## 4. Backlog Health

| Folder | Total | URGENT | HIGH | MEDIUM | LOW |
|--------|-------|--------|------|--------|-----|
| /Inbox | {inbox['total']} | {inbox['urgent']} | {inbox['high']} | {inbox['medium']} | {inbox['low']} |
| /Needs_Action | {needs_action['total']} | {needs_action['urgent']} | {needs_action['high']} | {needs_action['medium']} | {needs_action['low']} |
| /Drafts | {drafts['total']} | — | — | — | — |
| /Done (this week) | {done['total']} | — | — | — | — |
| /Archive | {archive['total']} | — | — | — | — |

---

## 5. Top Senders This Week

| Sender | Items |
|--------|-------|
{sender_rows}

---

## 6. Recommendations

{"".join(f"- {r}\n" for r in recommendations)}

---

*Report generated by `weekly_report.py` — Silver Tier Digital FTE*
"""
    return report


def append_audit(audit_log: Path, report_file: Path):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: weekly_report_generated\n"
        f"  Report: {report_file.name}\n"
        f"  Result: saved to /Reports\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Main ──────────────────────────────────────────────────────────────────────

def generate_weekly_report(settings: dict) -> Path:
    now = datetime.now(timezone.utc)
    week_start = now - timedelta(days=7)
    week_end = now

    audit_log = Path(settings["vault"]["audit_log"])
    reports_path = Path(settings["vault"]["reports"])
    reports_path.mkdir(parents=True, exist_ok=True)

    entries = parse_audit_log(audit_log, since=week_start)
    report_content = build_report(settings, week_start, week_end, entries)

    report_filename = f"Weekly_{now.strftime('%Y-%m-%d')}.md"
    report_file = reports_path / report_filename
    report_file.write_text(report_content, encoding="utf-8")

    # Update dashboard recent reports
    dashboard_path = Path(settings["vault"]["dashboard"])
    if dashboard_path.exists():
        dashboard = dashboard_path.read_text(encoding="utf-8")
        placeholder = "| — | No reports generated yet | — |"
        new_row = f"| {now.strftime('%Y-%m-%d')} | [{report_filename}]({report_file}) | Weekly |"
        if placeholder in dashboard:
            dashboard = dashboard.replace(placeholder, new_row)
        else:
            dashboard = dashboard.replace(
                "| Date       | Report",
                f"{new_row}\n| Date       | Report"
            )
        dashboard_path.write_text(dashboard, encoding="utf-8")

    append_audit(audit_log, report_file)
    log.info("Weekly report saved: %s", report_file)
    return report_file


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Weekly Report Generator — Silver Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())
    report_file = generate_weekly_report(settings)
    print(f"Report saved: {report_file}")
