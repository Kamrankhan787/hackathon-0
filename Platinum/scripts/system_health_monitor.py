"""
system_health_monitor.py — Monitor watcher/agent health from audit_log.md.
Alerts on inactivity thresholds and writes health reports.
"""
import re
import json
import subprocess
import argparse
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional


WATCHERS = [
    "gmail_watcher", "social_watcher", "whatsapp_watcher",
    "filesystem_watcher", "approval_workflow", "cloud_agent", "local_agent"
]


def check_watcher_health(settings: dict) -> dict[str, dict]:
    """
    Read audit_log.md and find last activity timestamp per watcher.
    Returns dict of {watcher: {status, last_seen, minutes_ago}}
    """
    audit_log = Path(settings.get("audit_log", "vault/audit_log.md"))
    warn_threshold = settings.get("health_check", {}).get("warning_threshold_minutes", 10)
    crit_threshold = settings.get("health_check", {}).get("critical_threshold_minutes", 30)
    watchers = settings.get("health_check", {}).get("watchers", WATCHERS)

    now = datetime.now()
    last_seen: dict[str, Optional[datetime]] = {w: None for w in watchers}

    if audit_log.exists():
        content = audit_log.read_text(encoding="utf-8", errors="ignore")
        # Parse entries: [ISO_TIMESTAMP] ... SOURCE: watcher_name
        for line in content.splitlines():
            ts_match = re.match(r'\[(\d{4}-\d{2}-\d{2}T[\d:.]+)\]', line)
            if ts_match:
                try:
                    ts = datetime.fromisoformat(ts_match.group(1))
                except ValueError:
                    continue
                for watcher in watchers:
                    if watcher in line:
                        if last_seen[watcher] is None or ts > last_seen[watcher]:
                            last_seen[watcher] = ts

    result = {}
    for watcher in watchers:
        if last_seen[watcher] is None:
            result[watcher] = {
                "status": "UNKNOWN",
                "last_seen": None,
                "minutes_ago": None
            }
        else:
            minutes_ago = (now - last_seen[watcher]).total_seconds() / 60
            if minutes_ago > crit_threshold:
                status = "CRITICAL"
            elif minutes_ago > warn_threshold:
                status = "WARNING"
            else:
                status = "OK"
            result[watcher] = {
                "status": status,
                "last_seen": last_seen[watcher].isoformat(),
                "minutes_ago": round(minutes_ago, 1)
            }

    return result


def write_health_report(vault: str, health: dict[str, dict], settings: dict):
    """Write health status to /Updates/health_status.md"""
    updates_dir = Path(vault) / "Updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    report_path = updates_dir / "health_status.md"

    now = datetime.now().isoformat()
    overall = "OK"
    for info in health.values():
        if info["status"] == "CRITICAL":
            overall = "CRITICAL"
            break
        elif info["status"] in ("WARNING", "UNKNOWN") and overall == "OK":
            overall = "WARNING"

    lines = [
        f"# System Health Report",
        f"",
        f"**Generated:** {now}",
        f"**Overall Status:** {overall}",
        f"",
        f"## Watcher Status",
        f"",
        f"| Watcher | Status | Last Seen | Minutes Ago |",
        f"|---------|--------|-----------|-------------|",
    ]

    for watcher, info in health.items():
        status = info["status"]
        last_seen = info["last_seen"] or "Never"
        mins = str(info["minutes_ago"]) if info["minutes_ago"] is not None else "N/A"
        icon = {"OK": "✓", "WARNING": "⚠", "CRITICAL": "✗", "UNKNOWN": "?"}.get(status, "?")
        lines.append(f"| {watcher} | {icon} {status} | {last_seen} | {mins} |")

    lines.extend([
        f"",
        f"## Alerts",
        f"",
    ])

    alerts = []
    for watcher, info in health.items():
        if info["status"] in ("WARNING", "CRITICAL"):
            alerts.append(f"- **{info['status']}**: {watcher} last seen {info['minutes_ago']} minutes ago")
        elif info["status"] == "UNKNOWN":
            alerts.append(f"- **UNKNOWN**: {watcher} has no audit log entries")

    if alerts:
        lines.extend(alerts)
    else:
        lines.append("- No alerts — all watchers healthy")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return str(report_path)


def restart_if_dead(service: str, cmd: list[str], health: dict[str, dict]) -> bool:
    """
    Restart a service if CRITICAL. Only meant for local agent use.
    Returns True if restart was attempted.
    """
    if health.get(service, {}).get("status") != "CRITICAL":
        return False

    print(f"[HEALTH] CRITICAL: restarting {service} with: {' '.join(cmd)}")
    try:
        subprocess.Popen(cmd)
        return True
    except Exception as e:
        print(f"[HEALTH] Restart failed for {service}: {e}")
        return False


def get_summary(health: dict[str, dict]) -> str:
    """Return a one-line health summary."""
    counts = {"OK": 0, "WARNING": 0, "CRITICAL": 0, "UNKNOWN": 0}
    for info in health.values():
        counts[info["status"]] = counts.get(info["status"], 0) + 1
    return f"OK:{counts['OK']} WARN:{counts['WARNING']} CRIT:{counts['CRITICAL']} UNK:{counts['UNKNOWN']}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="System health monitor")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--report", action="store_true", help="Write health report to vault")
    args = parser.parse_args()

    with open(args.settings) as f:
        settings = json.load(f)

    health = check_watcher_health(settings)
    print(f"[HEALTH] {get_summary(health)}")
    for watcher, info in health.items():
        print(f"  {watcher}: {info['status']} (last: {info.get('last_seen', 'never')})")

    if args.report:
        vault = settings.get("vault_path", "vault")
        path = write_health_report(vault, health, settings)
        print(f"[HEALTH] Report written to {path}")
