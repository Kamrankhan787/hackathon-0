"""
Scheduler — Silver Tier Digital FTE
Orchestrates all watcher scripts and scheduled jobs.
Implements exponential backoff retry for failed tasks.

Jobs managed:
  - gmail_watcher:       polls every N seconds (from settings)
  - whatsapp_watcher:    runs as Flask server (subprocess)
  - linkedin_watcher:    polls every N seconds
  - filesystem_watcher:  runs continuously (subprocess)
  - approval_workflow:   runs continuously (subprocess)
  - plan_generator:      polls /Needs_Action every 10 minutes
  - weekly_report:       every Monday at 07:00
  - daily_summary:       every day at 08:00

Run with: python scheduler.py --settings ./config/settings.json
"""

import json
import logging
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

# Ensure Silver/ root is on sys.path so "from scripts.X import" works
# regardless of whether this file is run as `python scripts/scheduler.py`
# or `python -m scripts.scheduler`
_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)


# ── Job definitions ───────────────────────────────────────────────────────────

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
        # In retry backoff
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
        now = datetime.now(timezone.utc)
        from datetime import timedelta
        self.next_retry_at = now + timedelta(seconds=delay)
        log.warning(
            "Job '%s' failed (attempt %d/%d). Retrying in %.0fs.",
            self.name, self.fail_count, self.max_retries, delay
        )


# ── Subprocess jobs ───────────────────────────────────────────────────────────

_subprocesses: dict[str, subprocess.Popen] = {}


def ensure_subprocess(name: str, cmd: list[str]):
    """Keep a subprocess alive — restart if it has exited."""
    proc = _subprocesses.get(name)
    if proc and proc.poll() is None:
        return  # Still running

    log.info("Starting subprocess: %s", name)
    _subprocesses[name] = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )


def log_subprocess_output(name: str):
    proc = _subprocesses.get(name)
    if not proc:
        return
    while True:
        line = proc.stdout.readline()
        if not line:
            break
        log.info("[%s] %s", name, line.rstrip())


# ── Individual job functions ──────────────────────────────────────────────────

def run_gmail_poll(settings: dict):
    from scripts.gmail_watcher import poll_gmail
    poll_gmail(settings)


def run_linkedin_poll(settings: dict):
    from scripts.linkedin_watcher import poll_linkedin
    poll_linkedin(settings)


def run_linkedin_post_automation(settings: dict):
    from scripts.linkedin_post_automation import process_approved_posts
    process_approved_posts(settings)


def run_plan_generator(settings: dict):
    from scripts.plan_generator import process_needs_action
    process_needs_action(settings)


def run_weekly_report(settings: dict):
    now = datetime.now(timezone.utc)
    # Only run on configured day/hour
    report_config = settings.get("reporting", {})
    target_day = report_config.get("weekly_day", 0)   # 0 = Monday
    target_hour = report_config.get("weekly_hour", 7)

    if now.weekday() == target_day and now.hour == target_hour:
        from scripts.weekly_report import generate_weekly_report
        generate_weekly_report(settings)


def run_daily_summary(settings: dict):
    now = datetime.now(timezone.utc)
    daily_hour = settings.get("reporting", {}).get("daily_hour", 8)
    if now.hour == daily_hour:
        _generate_daily_summary(settings)


def _generate_daily_summary(settings: dict):
    """Quick daily summary of inbox/needs_action counts."""
    from datetime import timedelta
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


def keep_services_alive(settings: dict):
    """Ensure continuously-running subprocesses stay up."""
    base = [sys.executable]
    root = str(_root)
    settings_path = str(_root / "config" / "settings.json")

    if settings["channels"]["whatsapp"]["enabled"]:
        port = settings["channels"]["whatsapp"].get("webhook_port", 5000)
        ensure_subprocess(
            "whatsapp_watcher",
            base + [str(_root / "scripts" / "whatsapp_watcher.py"), "--port", str(port)]
        )

    if settings["channels"]["filesystem"]["enabled"]:
        ensure_subprocess(
            "filesystem_watcher",
            base + [str(_root / "scripts" / "filesystem_watcher.py"),
                    "--settings", settings_path]
        )

    ensure_subprocess(
        "approval_workflow",
        base + [str(_root / "scripts" / "approval_workflow.py"),
                "--settings", settings_path]
    )


# ── Health check ──────────────────────────────────────────────────────────────

def health_check(settings: dict):
    """Verify vault folders exist and are writable."""
    vault = settings["vault"]
    for key, path_str in vault.items():
        if key == "audit_log" or key == "memory_vault" or key == "dashboard":
            continue
        p = Path(path_str)
        if not p.exists():
            log.warning("Vault folder missing, creating: %s", p)
            p.mkdir(parents=True, exist_ok=True)


# ── Main scheduler loop ───────────────────────────────────────────────────────

def run_scheduler(settings: dict):
    sched_config = settings.get("scheduler", {})
    max_retries = sched_config.get("retry_max_attempts", 5)
    base_delay = sched_config.get("retry_base_delay_seconds", 60)
    backoff_mult = sched_config.get("retry_backoff_multiplier", 2.0)
    health_interval = sched_config.get("health_check_interval_seconds", 300)

    channels = settings["channels"]

    jobs = [
        Job(
            name="gmail_poll",
            interval_seconds=channels["gmail"]["poll_interval_seconds"],
            func=lambda: run_gmail_poll(settings),
            max_retries=max_retries,
            base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["gmail"]["enabled"]
        ),
        Job(
            name="linkedin_poll",
            interval_seconds=channels["linkedin"]["poll_interval_seconds"],
            func=lambda: run_linkedin_poll(settings),
            max_retries=max_retries,
            base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["linkedin"]["enabled"]
        ),
        Job(
            name="linkedin_auto_post",
            interval_seconds=channels["linkedin"].get("auto_post_interval_seconds", 60),
            func=lambda: run_linkedin_post_automation(settings),
            max_retries=max_retries,
            base_delay=base_delay,
            backoff_multiplier=backoff_mult,
            enabled=channels["linkedin"].get("auto_post_enabled", False)
        ),
        Job(
            name="plan_generator",
            interval_seconds=600,  # every 10 min
            func=lambda: run_plan_generator(settings),
            max_retries=max_retries,
            base_delay=base_delay,
            backoff_multiplier=backoff_mult,
        ),
        Job(
            name="weekly_report",
            interval_seconds=3600,  # check hourly, fires only on correct day/hour
            func=lambda: run_weekly_report(settings),
            max_retries=3,
            base_delay=300,
        ),
        Job(
            name="daily_summary",
            interval_seconds=3600,  # check hourly
            func=lambda: run_daily_summary(settings),
            max_retries=3,
            base_delay=300,
        ),
        Job(
            name="health_check",
            interval_seconds=health_interval,
            func=lambda: health_check(settings),
            max_retries=1,
            base_delay=60,
        ),
    ]

    log.info("Silver tier scheduler started. %d jobs registered.", len(jobs))

    # Start subprocess-based services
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

        # Keep subprocess services alive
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

    parser = argparse.ArgumentParser(description="Silver Tier Scheduler")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    print("=" * 60)
    print("  Digital FTE — Silver Tier Scheduler")
    print(f"  Started: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 60)

    run_scheduler(settings)
