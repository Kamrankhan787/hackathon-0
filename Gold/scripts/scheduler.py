"""
Scheduler — Gold Tier Digital FTE
Extends Silver scheduler with Gold jobs: social watchers, Odoo,
Ralph Wiggum loop, CEO Briefing, Business Audit, audit log retention.

Jobs managed:
  Inherited from Silver:
    gmail_watcher:       polls every 300s
    linkedin_watcher:    polls every 1800s
    plan_generator:      polls /Needs_Action every 600s
    weekly_report:       every Monday at 07:00
    daily_summary:       every day at 08:00

  Gold additions:
    facebook_watcher:    polls every 600s
    instagram_watcher:   polls every 600s
    twitter_watcher:     polls every 300s
    odoo_watcher:        polls every 1800s
    ralph_wiggum_loop:   observe-plan-act every 60s (subprocess)
    ceo_briefing:        check every hour, fire Monday 7AM
    business_audit:      check every hour, fire Friday 5PM
    audit_log_retention: daily prune entries > 90 days
    autonomous_responder: runs continuously (subprocess)

Run with: python scripts/scheduler.py --settings config/settings.json
"""

import json
import logging
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from dotenv import load_dotenv
load_dotenv()

log = logging.getLogger(__name__)


# ── Job definition (identical to Silver) ─────────────────────────────────────

@dataclass
class Job:
    name: str
    interval_seconds: float
    func: Callable
    last_run: Optional[datetime] = None
    fail_count: int = 0
    max_retries: int = 5
    base_delay: float = 60.0
    backoff_multiplier: float = 2.0
    next_retry_at: Optional[datetime] = None
    enabled: bool = True

    def backoff_delay(self) -> float:
        return min(self.base_delay * (self.backoff_multiplier ** self.fail_count), 3600)

    def is_due(self) -> bool:
        if not self.enabled:
            return False
        now = datetime.now(timezone.utc)
        if self.next_retry_at and now < self.next_retry_at:
            return False
        if self.last_run is None:
            return True
        elapsed = (now - self.last_run).total_seconds()
        return elapsed >= self.interval_seconds

    def mark_success(self):
        self.last_run = datetime.now(timezone.utc)
        self.fail_count = 0
        self.next_retry_at = None

    def mark_failure(self):
        self.fail_count += 1
        if self.fail_count >= self.max_retries:
            log.error("Job '%s' exceeded max retries (%d). Disabling.", self.name, self.max_retries)
            self.enabled = False
            return
        delay = self.backoff_delay()
        self.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        log.warning("Job '%s' failed (attempt %d/%d). Retrying in %.0fs.",
                    self.name, self.fail_count, self.max_retries, delay)


# ── Subprocess management ─────────────────────────────────────────────────────

_subprocesses: dict[str, subprocess.Popen] = {}


def ensure_subprocess(name: str, cmd: list[str]):
    """Keep a subprocess alive — restart if it has exited."""
    proc = _subprocesses.get(name)
    if proc and proc.poll() is None:
        return
    log.info("Starting subprocess: %s", name)
    _subprocesses[name] = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )


# ── Silver job functions ──────────────────────────────────────────────────────

def run_gmail_poll(settings: dict):
    from scripts.gmail_watcher import poll_gmail
    poll_gmail(settings)


def run_linkedin_poll(settings: dict):
    from scripts.linkedin_watcher import poll_linkedin
    poll_linkedin(settings)


def run_plan_generator(settings: dict):
    from scripts.plan_generator import process_needs_action
    process_needs_action(settings)


def run_weekly_report(settings: dict):
    now = datetime.now(timezone.utc)
    report_config = settings.get("reporting", {})
    if now.weekday() == report_config.get("weekly_day", 0) and now.hour == report_config.get("weekly_hour", 7):
        from scripts.weekly_report import generate_weekly_report
        generate_weekly_report(settings)


def run_daily_summary(settings: dict):
    now = datetime.now(timezone.utc)
    if now.hour == settings.get("reporting", {}).get("daily_hour", 8):
        _generate_daily_summary(settings)


def _generate_daily_summary(settings: dict):
    vault = settings["vault"]
    inbox = Path(vault["inbox"])
    needs_action = Path(vault["needs_action"])
    reports = Path(vault["reports"])
    reports.mkdir(parents=True, exist_ok=True)

    inbox_count = len(list(inbox.glob("*.md"))) if inbox.exists() else 0
    na_count = len(list(needs_action.glob("*.md"))) if needs_action.exists() else 0

    now = datetime.now(timezone.utc)
    content = f"""# Daily Summary — {now.strftime('%Y-%m-%d')}

Generated: {now.isoformat()}

| Folder | Count |
|--------|-------|
| /Inbox | {inbox_count} |
| /Needs_Action | {na_count} |

{"⚠️ Inbox has items requiring triage." if inbox_count > 0 else "✅ Inbox clear."}
{"⚠️ Action items pending." if na_count > 0 else "✅ No pending actions."}
"""
    date_str = now.strftime("%Y-%m-%d")
    (reports / f"Daily_Summary_{date_str}.md").write_text(content, encoding="utf-8")
    log.info("Daily summary generated.")


# ── Gold job functions ────────────────────────────────────────────────────────

def run_facebook_poll(settings: dict):
    from scripts.facebook_watcher import poll_facebook
    poll_facebook(settings)


def run_instagram_poll(settings: dict):
    from scripts.instagram_watcher import poll_instagram
    poll_instagram(settings)


def run_twitter_poll(settings: dict):
    from scripts.twitter_watcher import poll_twitter
    poll_twitter(settings)


def run_odoo_poll(settings: dict):
    from scripts.odoo_watcher import poll_odoo
    poll_odoo(settings)


def run_linkedin_post_automation(settings: dict):
    from scripts.linkedin_post_automation import process_approved_posts
    process_approved_posts(settings)


def run_ceo_briefing(settings: dict):
    """Check if it's time for CEO Briefing (Monday 7AM)."""
    now = datetime.now(timezone.utc)
    report_config = settings.get("reporting", {})
    day = report_config.get("ceo_briefing_day", 0)
    hour = report_config.get("ceo_briefing_hour", 7)
    if now.weekday() == day and now.hour == hour:
        from scripts.ceo_briefing import generate_ceo_briefing
        output = generate_ceo_briefing(settings, force=False)
        if output:
            log.info("CEO Briefing generated: %s", output)


def run_business_audit(settings: dict):
    """Check if it's time for Business Audit (Friday 5PM)."""
    now = datetime.now(timezone.utc)
    report_config = settings.get("reporting", {})
    day = report_config.get("business_audit_day", 4)
    hour = report_config.get("business_audit_hour", 17)
    if now.weekday() == day and now.hour == hour:
        from scripts.business_audit import run_business_audit as do_audit
        output = do_audit(settings, force=False)
        if output:
            log.info("Business Audit generated: %s", output)


def run_audit_log_retention(settings: dict):
    """Prune audit_log.md entries older than retention_days."""
    now = datetime.now(timezone.utc)
    # Only run once per day (check if today's prune already done)
    if now.hour != 2:  # Run at 2 AM
        return

    audit_log = Path(settings["vault"]["audit_log"])
    if not audit_log.exists():
        return

    import re
    retention_days = settings.get("scheduler", {}).get("audit_log_retention_days", 90)
    cutoff = now - timedelta(days=retention_days)

    try:
        content = audit_log.read_text(encoding="utf-8")
        lines = content.splitlines()
        kept_lines = []
        current_block = []
        keep_current = True

        for line in lines:
            if line.startswith("[") and "] ACTION:" in line:
                # Save previous block
                if current_block and keep_current:
                    kept_lines.extend(current_block)
                elif current_block and not keep_current:
                    pass  # Drop old block

                current_block = [line]
                keep_current = True

                try:
                    ts_str = line[1:line.index("]")]
                    ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    keep_current = ts >= cutoff
                except (ValueError, IndexError):
                    keep_current = True  # Keep if unparseable
            else:
                current_block.append(line)

        # Save last block
        if current_block and keep_current:
            kept_lines.extend(current_block)

        # Only write if we actually pruned something
        new_content = "\n".join(kept_lines)
        if len(new_content) < len(content):
            audit_log.write_text(new_content, encoding="utf-8")
            log.info("Audit log retention: pruned entries older than %d days", retention_days)

    except Exception as e:
        log.error("Audit log retention failed: %s", e)


# ── Health check ──────────────────────────────────────────────────────────────

def health_check(settings: dict):
    """Verify all vault folders exist and are writable."""
    vault = settings["vault"]
    skip = {"audit_log", "orchestrator_log", "memory_vault", "dashboard"}
    for key, path_str in vault.items():
        if key in skip or not isinstance(path_str, str):
            continue
        p = Path(path_str)
        if not p.exists() and not path_str.endswith(".md"):
            log.warning("Vault folder missing, creating: %s", p)
            p.mkdir(parents=True, exist_ok=True)


# ── Subprocess services ───────────────────────────────────────────────────────

def keep_services_alive(settings: dict):
    """Keep continuously-running subprocess services alive."""
    base = [sys.executable]
    settings_path = str(_root / "config" / "settings.json")

    channels = settings["channels"]

    # WhatsApp webhook
    if channels.get("whatsapp", {}).get("enabled"):
        port = channels["whatsapp"].get("webhook_port", 5000)
        ensure_subprocess(
            "whatsapp_watcher",
            base + [str(_root / "scripts" / "whatsapp_watcher.py"), "--port", str(port)]
        )

    # Filesystem watcher
    if channels.get("filesystem", {}).get("enabled"):
        ensure_subprocess(
            "filesystem_watcher",
            base + [str(_root / "scripts" / "filesystem_watcher.py"),
                    "--settings", settings_path]
        )

    # Silver approval workflow
    ensure_subprocess(
        "approval_workflow",
        base + [str(_root / "scripts" / "approval_workflow.py"),
                "--settings", settings_path]
    )

    # Gold: Autonomous responder
    if settings.get("autonomous", {}).get("enabled", True):
        ensure_subprocess(
            "autonomous_responder",
            base + [str(_root / "scripts" / "autonomous_responder.py"),
                    "--settings", settings_path]
        )

    # Gold: Ralph Wiggum loop
    if settings.get("ralph_wiggum", {}).get("enabled", True):
        ensure_subprocess(
            "ralph_wiggum",
            base + [str(_root / "scripts" / "ralph_wiggum.py"),
                    "--settings", settings_path]
        )


# ── Main scheduler ────────────────────────────────────────────────────────────

def run_scheduler(settings: dict):
    sched_config = settings.get("scheduler", {})
    max_retries = sched_config.get("retry_max_attempts", 5)
    base_delay = sched_config.get("retry_base_delay_seconds", 60)
    backoff_mult = sched_config.get("retry_backoff_multiplier", 2.0)
    health_interval = sched_config.get("health_check_interval_seconds", 300)

    channels = settings["channels"]

    jobs = [
        # ── Silver jobs ───────────────────────────────────────────────────────
        Job(
            name="gmail_poll",
            interval_seconds=channels["gmail"]["poll_interval_seconds"],
            func=lambda: run_gmail_poll(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["gmail"]["enabled"]
        ),
        Job(
            name="linkedin_poll",
            interval_seconds=channels["linkedin"]["poll_interval_seconds"],
            func=lambda: run_linkedin_poll(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["linkedin"]["enabled"]
        ),
        Job(
            name="linkedin_auto_post",
            interval_seconds=channels["linkedin"].get("auto_post_interval_seconds", 60),
            func=lambda: run_linkedin_post_automation(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["linkedin"].get("auto_post_enabled", False)
        ),
        Job(
            name="plan_generator",
            interval_seconds=600,
            func=lambda: run_plan_generator(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
        ),
        Job(
            name="weekly_report",
            interval_seconds=3600,
            func=lambda: run_weekly_report(settings),
            max_retries=3, base_delay=300,
        ),
        Job(
            name="daily_summary",
            interval_seconds=3600,
            func=lambda: run_daily_summary(settings),
            max_retries=3, base_delay=300,
        ),

        # ── Gold jobs ─────────────────────────────────────────────────────────
        Job(
            name="facebook_poll",
            interval_seconds=channels["facebook"]["poll_interval_seconds"],
            func=lambda: run_facebook_poll(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["facebook"]["enabled"]
        ),
        Job(
            name="instagram_poll",
            interval_seconds=channels["instagram"]["poll_interval_seconds"],
            func=lambda: run_instagram_poll(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["instagram"]["enabled"]
        ),
        Job(
            name="twitter_poll",
            interval_seconds=channels["twitter"]["poll_interval_seconds"],
            func=lambda: run_twitter_poll(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["twitter"]["enabled"]
        ),
        Job(
            name="odoo_poll",
            interval_seconds=channels["odoo"]["poll_interval_seconds"],
            func=lambda: run_odoo_poll(settings),
            max_retries=max_retries, base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["odoo"]["enabled"]
        ),
        Job(
            name="ceo_briefing",
            interval_seconds=3600,  # Check hourly, fires Monday 7AM
            func=lambda: run_ceo_briefing(settings),
            max_retries=3, base_delay=300,
        ),
        Job(
            name="business_audit",
            interval_seconds=3600,  # Check hourly, fires Friday 5PM
            func=lambda: run_business_audit(settings),
            max_retries=3, base_delay=300,
        ),
        Job(
            name="audit_log_retention",
            interval_seconds=3600,  # Check hourly, fires at 2AM
            func=lambda: run_audit_log_retention(settings),
            max_retries=2, base_delay=600,
        ),
        Job(
            name="health_check",
            interval_seconds=health_interval,
            func=lambda: health_check(settings),
            max_retries=1, base_delay=60,
        ),
    ]

    gold_job_names = ["facebook_poll", "instagram_poll", "twitter_poll", "odoo_poll",
                      "ceo_briefing", "business_audit", "audit_log_retention"]
    silver_jobs = [j for j in jobs if j.name not in gold_job_names and j.name != "health_check"]
    gold_jobs = [j for j in jobs if j.name in gold_job_names]

    log.info("Gold tier scheduler started.")
    log.info("Silver jobs: %d | Gold jobs: %d | Total: %d",
             len(silver_jobs), len(gold_jobs), len(jobs))

    # Start subprocess services (approval_workflow, ralph_wiggum, autonomous_responder)
    keep_services_alive(settings)

    while True:
        for job in jobs:
            if not job.is_due():
                continue
            log.debug("Running job: %s", job.name)
            try:
                job.func()
                job.mark_success()
            except Exception as e:
                log.error("Job '%s' failed: %s", job.name, e)
                job.mark_failure()

        keep_services_alive(settings)
        time.sleep(10)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    log_dir = _root / "logs"
    log_dir.mkdir(exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(str(log_dir / "scheduler.log"), encoding="utf-8"),
        ]
    )

    parser = argparse.ArgumentParser(description="Gold Tier Scheduler")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--list-jobs", action="store_true", help="List all jobs and exit")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.list_jobs:
        print("Gold Tier Scheduler — Registered Jobs:")
        print("  Silver inherited: gmail_poll, linkedin_poll, plan_generator, weekly_report, daily_summary")
        print("  Gold additions:   facebook_poll, instagram_poll, twitter_poll, odoo_poll")
        print("                    ceo_briefing, business_audit, audit_log_retention")
        print("  Subprocesses:     approval_workflow, autonomous_responder, ralph_wiggum")
        sys.exit(0)

    print("=" * 60)
    print("  Digital FTE — Gold Tier Scheduler")
    print(f"  Started: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    run_scheduler(settings)
