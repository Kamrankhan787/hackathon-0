"""
cloud_scheduler.py — Platinum cloud job scheduler.
Extends Gold scheduler: adds health_check, vault_sync, executive_review jobs.
"""
import os
import sys
import json
import time
import argparse
import subprocess
from pathlib import Path
from datetime import datetime, timedelta
from dataclasses import dataclass, field


@dataclass
class Job:
    name: str
    interval_seconds: int
    command: list[str]
    last_run: datetime = field(default_factory=lambda: datetime.min)
    last_success: datetime = field(default_factory=lambda: datetime.min)
    failure_count: int = 0
    max_failures: int = 5

    def is_due(self) -> bool:
        backoff = min(self.interval_seconds * (2 ** self.failure_count), 3600)
        return (datetime.now() - self.last_run).total_seconds() >= backoff

    def mark_success(self):
        self.last_run = datetime.now()
        self.last_success = datetime.now()
        self.failure_count = 0

    def mark_failure(self):
        self.last_run = datetime.now()
        self.failure_count = min(self.failure_count + 1, self.max_failures)


def load_settings(settings_path: str) -> dict:
    with open(settings_path) as f:
        return json.load(f)


def build_jobs(settings_path: str, settings: dict) -> list[Job]:
    """Build the list of cloud scheduler jobs."""
    python = sys.executable
    jobs = [
        # Inherited from Gold
        Job("gmail_poll", 60, [python, "scripts/cloud_gmail_watcher.py", "--settings", settings_path, "--once"]),
        Job("social_poll", 120, [python, "scripts/cloud_social_watcher.py", "--settings", settings_path, "--once"]),
        Job("cloud_orchestrator", 90, [python, "scripts/cloud_orchestrator.py", "--settings", settings_path, "--process"]),

        # Platinum cloud jobs
        Job("health_check", 300, [python, "scripts/system_health_monitor.py", "--settings", settings_path, "--report"]),
        Job("vault_sync", 120, [python, "scripts/vault_sync.py", "--settings", settings_path, "--pull"]),
    ]

    # Weekly jobs (run once per week)
    now = datetime.now()
    if now.weekday() == 0 and now.hour == 7:  # Monday 7AM
        jobs.append(Job("ceo_briefing", 3600 * 24 * 7, [python, "scripts/ceo_briefing.py", "--settings", settings_path]))
        jobs.append(Job("executive_review", 3600 * 24 * 7, [python, "scripts/executive_autonomy.py", "--settings", settings_path]))

    if now.weekday() == 4 and now.hour == 17:  # Friday 5PM
        jobs.append(Job("business_audit", 3600 * 24 * 7, [python, "scripts/business_audit.py", "--settings", settings_path]))

    return jobs


def run_job(job: Job) -> bool:
    """Run a job subprocess. Returns True on success."""
    print(f"[SCHED] Running job: {job.name}")
    try:
        result = subprocess.run(job.command, capture_output=True, text=True, timeout=300)
        if result.returncode == 0:
            job.mark_success()
            print(f"[SCHED] Job OK: {job.name}")
            return True
        else:
            job.mark_failure()
            print(f"[SCHED] Job FAILED: {job.name} -- {result.stderr[:200]}")
            return False
    except subprocess.TimeoutExpired:
        job.mark_failure()
        print(f"[SCHED] Job TIMEOUT: {job.name}")
        return False
    except Exception as e:
        job.mark_failure()
        print(f"[SCHED] Job ERROR: {job.name} -- {e}")
        return False


def run_scheduler(settings_path: str):
    """Main scheduler loop."""
    settings = load_settings(settings_path)
    jobs = build_jobs(settings_path, settings)

    print(f"[SCHED] Cloud scheduler started with {len(jobs)} jobs")
    for job in jobs:
        print(f"  - {job.name}: every {job.interval_seconds}s")

    # Start cloud agent as background process
    python = sys.executable
    cloud_agent_proc = subprocess.Popen(
        [python, "scripts/cloud_agent.py", "--settings", settings_path],
        cwd=str(Path(settings_path).parent.parent)
    )
    print(f"[SCHED] Cloud agent started (PID: {cloud_agent_proc.pid})")

    while True:
        for job in jobs:
            if job.is_due():
                run_job(job)
        time.sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cloud Scheduler -- Platinum tier")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--list-jobs", action="store_true", help="List configured jobs")
    args = parser.parse_args()

    if args.list_jobs:
        settings = load_settings(args.settings)
        jobs = build_jobs(args.settings, settings)
        for j in jobs:
            print(f"{j.name}: every {j.interval_seconds}s")
    else:
        run_scheduler(args.settings)
