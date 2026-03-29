"""
local_scheduler.py — Platinum local job scheduler.
Starts: local_agent, approval_workflow, whatsapp_watcher, filesystem_watcher.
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
    python = sys.executable
    jobs = [
        Job("approval_workflow", 30, [python, "scripts/approval_workflow.py", "--settings", settings_path, "--once"]),
        Job("health_check", 300, [python, "scripts/system_health_monitor.py", "--settings", settings_path, "--report"]),
        Job("vault_sync_pull", 60, [python, "scripts/vault_sync.py", "--settings", settings_path, "--pull"]),
    ]

    # Daily summary at 8AM
    now = datetime.now()
    if now.hour == 8 and now.minute < 10:
        jobs.append(Job("daily_summary", 3600 * 24,
                        [python, "scripts/ceo_briefing.py", "--settings", settings_path]))

    return jobs


def run_job(job: Job) -> bool:
    print(f"[LOCAL_SCHED] Running: {job.name}")
    try:
        result = subprocess.run(job.command, capture_output=True, text=True, timeout=120)
        if result.returncode == 0:
            job.mark_success()
            return True
        else:
            job.mark_failure()
            print(f"[LOCAL_SCHED] FAILED: {job.name} — {result.stderr[:200]}")
            return False
    except subprocess.TimeoutExpired:
        job.mark_failure()
        print(f"[LOCAL_SCHED] TIMEOUT: {job.name}")
        return False
    except Exception as e:
        job.mark_failure()
        print(f"[LOCAL_SCHED] ERROR: {job.name} — {e}")
        return False


def run_scheduler(settings_path: str):
    settings = load_settings(settings_path)
    jobs = build_jobs(settings_path, settings)

    print(f"[LOCAL_SCHED] Local scheduler started with {len(jobs)} jobs")

    # Start local agent as background service
    python = sys.executable
    local_agent_proc = subprocess.Popen(
        [python, "scripts/local_agent.py", "--settings", settings_path],
        cwd=str(Path(settings_path).parent.parent)
    )
    print(f"[LOCAL_SCHED] Local agent started (PID: {local_agent_proc.pid})")

    while True:
        # Monitor local_agent health
        if local_agent_proc.poll() is not None:
            print("[LOCAL_SCHED] Local agent died — restarting")
            local_agent_proc = subprocess.Popen(
                [python, "scripts/local_agent.py", "--settings", settings_path],
                cwd=str(Path(settings_path).parent.parent)
            )

        for job in jobs:
            if job.is_due():
                run_job(job)
        time.sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local Scheduler — Platinum tier")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--list-jobs", action="store_true")
    args = parser.parse_args()

    if args.list_jobs:
        settings = load_settings(args.settings)
        jobs = build_jobs(args.settings, settings)
        for j in jobs:
            print(f"{j.name}: every {j.interval_seconds}s")
    else:
        run_scheduler(args.settings)
