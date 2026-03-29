"""
Ralph Wiggum — Observe-Plan-Act Loop — Gold Tier Digital FTE
The autonomous intelligence core of the Gold tier.

Loop (every 60 seconds):
  OBSERVE  → Load state from Dashboard, queues, audit log, orchestrator log
  PLAN     → Call Claude API with state snapshot → get priority task list
  ACT      → Dispatch to orchestrator.py with task + context
  EVALUATE → Check result, retry on failure, escalate on 2nd failure
  LOG      → Write iteration to orchestrator_log.md, update Dashboard

Named after Ralph Wiggum: "I'm helping!"
The loop stays humble — it observes carefully before acting.
"""

import json
import logging
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from groq import Groq
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

RALPH_SYSTEM_PROMPT = """You are Ralph, an autonomous AI executive assistant (observe-plan-act loop).
Your job is to analyse the current state of a business operations vault and return a prioritised task list.

Given a JSON state snapshot, respond with a JSON object containing:
{
  "priority_tasks": [
    {
      "task_id": "unique_id",
      "description": "What needs to be done",
      "agent": "EMAIL|SOCIAL|FINANCE|CRM|CALENDAR|PROJECT|AUDIT",
      "priority": "URGENT|HIGH|MEDIUM|LOW",
      "action_type": "specific_action",
      "context": {"relevant_file": "...", "key_data": "..."},
      "autonomous": true/false,
      "reasoning": "Why this task is prioritised"
    }
  ],
  "autonomous_actions": ["list of task_ids that can proceed autonomously"],
  "escalations": ["list of task_ids that need human review"],
  "state_summary": "1-2 sentence state of the vault right now",
  "loop_health": "NORMAL|WARNING|CRITICAL"
}

Rules:
- Only suggest tasks for items that clearly need attention
- Be conservative with autonomous=true — only set it if you are >90% confident
- If loop_health is CRITICAL, flag it clearly
- Max 5 priority_tasks per loop iteration
- Return ONLY valid JSON, no markdown wrapper
"""


# ── State observation ─────────────────────────────────────────────────────────

def observe_state(settings: dict) -> dict:
    """Collect current state snapshot from all vault sources."""
    vault = settings["vault"]
    now = datetime.now(timezone.utc)

    state = {
        "timestamp": now.isoformat(),
        "queues": {},
        "recent_audit": [],
        "orchestrator_log_tail": [],
        "dashboard_summary": "",
        "pending_approvals": [],
        "urgent_items": [],
        "business_flags": []
    }

    # Queue counts
    queue_map = {
        "inbox": vault.get("inbox", "./vault/Inbox"),
        "needs_action": vault.get("needs_action", "./vault/Needs_Action"),
        "pending_approval": vault.get("pending_approval", "./vault/Pending_Approval"),
        "finance_queue": vault.get("finance_queue", "./vault/Finance_Queue"),
        "social_queue": vault.get("social_queue", "./vault/Social_Queue"),
        "active_projects": vault.get("active_projects", "./vault/Active_Projects"),
    }

    for q_name, q_path in queue_map.items():
        path = Path(q_path)
        if path.exists():
            items = list(path.glob("*.md"))
            urgent = [f.name for f in items
                      if "URGENT" in f.name or _has_urgent_priority(f)]
            state["queues"][q_name] = {
                "total": len(items),
                "urgent": len(urgent),
                "urgent_items": urgent[:3]
            }
            if urgent:
                state["urgent_items"].extend([
                    {"queue": q_name, "file": u} for u in urgent[:2]
                ])
        else:
            state["queues"][q_name] = {"total": 0, "urgent": 0}

    # Recent audit log (last 5 entries)
    audit_log = Path(vault.get("audit_log", "./vault/audit_log.md"))
    if audit_log.exists():
        try:
            content = audit_log.read_text(encoding="utf-8")
            entries = re.findall(r"\[.*?\] ACTION: .*?(?=\n\[|\Z)", content, re.DOTALL)
            state["recent_audit"] = [e[:200] for e in entries[-5:]]
        except Exception:
            pass

    # Orchestrator log tail (last 3 entries)
    orch_log = Path(vault.get("orchestrator_log", "./vault/orchestrator_log.md"))
    if orch_log.exists():
        try:
            content = orch_log.read_text(encoding="utf-8")
            lines = [l for l in content.splitlines() if l.strip()]
            state["orchestrator_log_tail"] = lines[-10:]
        except Exception:
            pass

    # Business Audit flags
    audit_path = Path(vault.get("business_audit", "./vault/Business_Audit"))
    if audit_path.exists():
        for f in sorted(audit_path.glob("Audit_*.md"), reverse=True)[:1]:
            try:
                content = f.read_text(encoding="utf-8")
                flags = [l.strip() for l in content.splitlines()
                         if "FLAG:" in l or l.startswith("⚠️") or l.startswith("🔴")]
                state["business_flags"] = flags[:5]
            except Exception:
                pass

    # Pending approval items (top 3)
    pending_path = Path(vault.get("pending_approval", "./vault/Pending_Approval"))
    if pending_path.exists():
        for f in list(pending_path.glob("*.md"))[:3]:
            state["pending_approvals"].append(f.name)

    return state


def _has_urgent_priority(filepath: Path) -> bool:
    try:
        content = filepath.read_text(encoding="utf-8", errors="ignore")
        return "priority: URGENT" in content
    except Exception:
        return False


# ── Planning (Claude API) ─────────────────────────────────────────────────────

def plan_tasks(state_snapshot: dict, settings: dict) -> dict:
    """Call Claude API with state snapshot. Returns parsed task plan."""
    rw_config = settings.get("ralph_wiggum", {})
    model = rw_config.get("model", "claude-sonnet-4-6")
    max_tokens = rw_config.get("max_tokens", 2000)

    client = Groq(api_key=os.getenv("GROQ_API_KEY"))

    try:
        response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        max_tokens=max_tokens,
        messages=[{"role": "system", "content": RALPH_SYSTEM_PROMPT}, {
                "role": "user",
                "content": json.dumps(state_snapshot, default=str)
            }]
        )
        raw = response.choices[0].message.content.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\n?", "", raw)
            raw = re.sub(r"\n?```$", "", raw)

        plan = json.loads(raw)
        return plan
    except json.JSONDecodeError as e:
        log.error("Ralph plan JSON parse error: %s\nRaw: %.200s", e, raw if 'raw' in dir() else "")
        return {
            "priority_tasks": [],
            "autonomous_actions": [],
            "escalations": [],
            "state_summary": "Plan parsing failed",
            "loop_health": "WARNING"
        }
    except Exception as e:
        log.error("Ralph planning failed: %s", e)
        return {
            "priority_tasks": [],
            "autonomous_actions": [],
            "escalations": [],
            "state_summary": f"Planning error: {str(e)[:100]}",
            "loop_health": "WARNING"
        }


# ── Acting (dispatch to orchestrator) ────────────────────────────────────────

def dispatch_task(task: dict, settings: dict) -> dict:
    """Dispatch a single task to orchestrator.py."""
    try:
        import importlib.util
        orch_path = Path(__file__).parent / "orchestrator.py"

        payload = json.dumps({
            "task": task,
            "settings_path": "./config/settings.json"
        })

        result = subprocess.run(
            [sys.executable, str(orch_path), "--task", payload],
            capture_output=True, text=True, timeout=60,
            cwd=Path(__file__).parent.parent
        )

        if result.returncode == 0:
            try:
                return json.loads(result.stdout)
            except json.JSONDecodeError:
                return {"success": True, "output": result.stdout[:300]}
        else:
            return {"success": False, "error": result.stderr[:300]}

    except subprocess.TimeoutExpired:
        return {"success": False, "error": "Task dispatch timeout (60s)"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def act_on_tasks(tasks: list, autonomous_ids: list, settings: dict) -> list[dict]:
    """Execute priority tasks. Returns list of results."""
    results = []
    for task in tasks[:5]:  # Max 5 per loop
        task_id = task.get("task_id", "unknown")
        is_autonomous = task_id in autonomous_ids

        if not is_autonomous:
            # Non-autonomous: log intent, don't execute
            log.info("Task %s (%s) requires human approval — skipping autonomous dispatch",
                     task_id, task.get("description", "")[:50])
            results.append({
                "task_id": task_id,
                "dispatched": False,
                "reason": "requires_human_approval",
                "description": task.get("description", "")
            })
            continue

        log.info("Dispatching autonomous task %s: %s", task_id, task.get("description", "")[:60])
        result = dispatch_task(task, settings)
        results.append({
            "task_id": task_id,
            "dispatched": True,
            "autonomous": True,
            "result": result
        })

        if not result.get("success"):
            log.warning("Task %s failed: %s", task_id, result.get("error", "unknown"))

    return results


# ── Evaluation ────────────────────────────────────────────────────────────────

def evaluate_results(results: list[dict], plan: dict,
                     settings: dict, audit_log: Path) -> dict:
    """Check results, handle failures, update state."""
    success_count = sum(1 for r in results if r.get("dispatched") and r.get("result", {}).get("success"))
    fail_count = sum(1 for r in results if r.get("dispatched") and not r.get("result", {}).get("success"))
    skipped_count = sum(1 for r in results if not r.get("dispatched"))

    escalation_count = len(plan.get("escalations", []))
    loop_health = plan.get("loop_health", "NORMAL")

    # Log any failed tasks
    for r in results:
        if r.get("dispatched") and not r.get("result", {}).get("success"):
            error = r.get("result", {}).get("error", "unknown")
            entry = (
                f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: ERROR_ESCALATED\n"
                f"  Task ID: {r['task_id']}\n"
                f"  Error: {error[:200]}\n"
                f"  Human approval required: yes\n"
            )
            try:
                with open(audit_log, "a", encoding="utf-8") as f:
                    f.write(entry)
            except Exception:
                pass

    return {
        "success": success_count,
        "failed": fail_count,
        "skipped": skipped_count,
        "escalations": escalation_count,
        "loop_health": loop_health
    }


# ── Loop logging ──────────────────────────────────────────────────────────────

def log_iteration(orch_log: Path, iteration: int, state: dict,
                  plan: dict, act_results: list, eval_result: dict):
    """Append loop iteration to orchestrator_log.md."""
    now = datetime.now(timezone.utc).isoformat()
    task_count = len(plan.get("priority_tasks", []))
    health = eval_result.get("loop_health", "NORMAL")

    entry = (
        f"\n[{now}] LOOP #{iteration} | Health: {health}\n"
        f"  State: {plan.get('state_summary', 'N/A')[:120]}\n"
        f"  Tasks planned: {task_count} | "
        f"Dispatched: {eval_result['success']} | "
        f"Failed: {eval_result['failed']} | "
        f"Skipped: {eval_result['skipped']} | "
        f"Escalations: {eval_result['escalations']}\n"
    )
    try:
        with open(orch_log, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception as e:
        log.warning("Could not write to orchestrator_log: %s", e)


def update_dashboard(settings: dict, eval_result: dict, plan: dict, iteration: int):
    """Update Dashboard.md orchestrator status section."""
    dashboard = Path(settings["vault"]["dashboard"])
    if not dashboard.exists():
        return

    now = datetime.now(timezone.utc).isoformat()
    health = eval_result.get("loop_health", "NORMAL")
    health_emoji = {"NORMAL": "✅", "WARNING": "⚠️", "CRITICAL": "🔴"}.get(health, "❓")

    status_section = (
        f"\n## Ralph Wiggum Loop Status\n\n"
        f"{health_emoji} **Loop Health:** {health}\n"
        f"**Last Run:** {now}\n"
        f"**Iteration:** #{iteration}\n"
        f"**Summary:** {plan.get('state_summary', 'N/A')[:100]}\n"
    )

    try:
        content = dashboard.read_text(encoding="utf-8")
        if "## Ralph Wiggum Loop Status" in content:
            content = re.sub(
                r"## Ralph Wiggum Loop Status.*?(?=\n## |\Z)",
                status_section.strip() + "\n\n",
                content, flags=re.DOTALL
            )
        else:
            content += "\n" + status_section
        dashboard.write_text(content, encoding="utf-8")
    except Exception as e:
        log.warning("Could not update Dashboard.md: %s", e)


# ── Main loop ─────────────────────────────────────────────────────────────────

def run_ralph_wiggum(settings: dict):
    """The main observe-plan-act loop."""
    rw_config = settings.get("ralph_wiggum", {})
    loop_interval = rw_config.get("loop_interval_seconds", 60)
    audit_log = Path(settings["vault"]["audit_log"])
    orch_log = Path(settings["vault"]["orchestrator_log"])

    if not os.getenv("GROQ_API_KEY"):
        log.error("GROQ_API_KEY not set — Ralph Wiggum loop requires Claude API")
        return

    iteration = 0
    log.info("Ralph Wiggum loop starting (interval=%ds)", loop_interval)

    while True:
        iteration += 1
        loop_start = datetime.now(timezone.utc)

        try:
            # 1. OBSERVE
            log.debug("Loop #%d — OBSERVE", iteration)
            state = observe_state(settings)

            # 2. PLAN
            log.debug("Loop #%d — PLAN", iteration)
            plan = plan_tasks(state, settings)

            # 3. ACT
            log.debug("Loop #%d — ACT", iteration)
            act_results = act_on_tasks(
                plan.get("priority_tasks", []),
                plan.get("autonomous_actions", []),
                settings
            )

            # 4. EVALUATE
            log.debug("Loop #%d — EVALUATE", iteration)
            eval_result = evaluate_results(act_results, plan, settings, audit_log)

            # 5. LOG
            if rw_config.get("log_every_iteration", True):
                log_iteration(orch_log, iteration, state, plan, act_results, eval_result)

            update_dashboard(settings, eval_result, plan, iteration)

            health = eval_result.get("loop_health", "NORMAL")
            log.info(
                "Loop #%d complete | %s | tasks=%d dispatched=%d failed=%d escalations=%d",
                iteration, health,
                len(plan.get("priority_tasks", [])),
                eval_result["success"],
                eval_result["failed"],
                eval_result["escalations"]
            )

        except Exception as e:
            log.error("Ralph Wiggum loop #%d error: %s", iteration, e)
            try:
                with open(orch_log, "a", encoding="utf-8") as f:
                    f.write(f"\n[{datetime.now(timezone.utc).isoformat()}] LOOP #{iteration} ERROR: {str(e)[:200]}\n")
            except Exception:
                pass

        # Sleep for remaining interval
        elapsed = (datetime.now(timezone.utc) - loop_start).total_seconds()
        sleep_time = max(0, loop_interval - elapsed)
        time.sleep(sleep_time)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
    )

    parser = argparse.ArgumentParser(description="Ralph Wiggum Observe-Plan-Act Loop — Gold Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--observe-only", action="store_true",
                        help="Run one observe cycle and print state, then exit")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.observe_only:
        state = observe_state(settings)
        print(json.dumps(state, indent=2, default=str))
    else:
        print("=" * 60)
        print("  Digital FTE — Ralph Wiggum Loop")
        print(f"  Started: {datetime.now(timezone.utc).isoformat()}")
        print("=" * 60)
        run_ralph_wiggum(settings)

