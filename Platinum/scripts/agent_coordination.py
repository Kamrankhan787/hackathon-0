"""
agent_coordination.py — Claim-by-move task ownership for Platinum dual-agent system.
Cloud and Local agents race to claim tasks by atomically moving files to /In_Progress/<agent>/
"""
import os
import shutil
import json
import argparse
from pathlib import Path
from datetime import datetime


def load_settings(settings_path: str) -> dict:
    with open(settings_path) as f:
        return json.load(f)


def claim_task(task_path: str, agent: str, settings: dict) -> tuple[bool, str]:
    """
    Atomic claim: move task file to /In_Progress/<agent>/
    Returns (success, new_path_or_error)
    First agent to move wins — file rename is atomic on most OS.
    """
    task_path = Path(task_path)
    if not task_path.exists():
        return False, f"Task not found: {task_path}"

    vault = Path(settings.get("vault_path", "vault"))
    in_progress_dir = vault / "In_Progress" / agent
    in_progress_dir.mkdir(parents=True, exist_ok=True)

    dest = in_progress_dir / task_path.name

    # Check if already claimed by any agent
    if is_claimed(str(task_path), settings):
        return False, f"Task already claimed: {task_path.name}"

    try:
        # Atomic rename/move — first writer wins
        task_path.rename(dest)
        _log_claim(agent, str(task_path), str(dest), settings)
        return True, str(dest)
    except (OSError, FileNotFoundError) as e:
        return False, f"Claim failed (likely race): {e}"


def release_task(task_path: str, success: bool, settings: dict, domain: str = "done") -> str:
    """
    Move task from /In_Progress/<agent>/ to /Done or back to queue on failure.
    Returns destination path.
    """
    task_path = Path(task_path)
    vault = Path(settings.get("vault_path", "vault"))

    if success:
        dest_dir = vault / "Done"
    else:
        # Move back to Needs_Action/email or appropriate queue
        dest_dir = vault / "Needs_Action" / domain

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / task_path.name

    # Avoid overwrite
    if dest.exists():
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = dest_dir / f"{task_path.stem}_{ts}{task_path.suffix}"

    try:
        task_path.rename(dest)
        return str(dest)
    except OSError as e:
        print(f"[COORD] Release failed: {e}")
        return str(task_path)


def get_owned_tasks(agent: str, settings: dict) -> list[str]:
    """List all files currently in /In_Progress/<agent>/"""
    vault = Path(settings.get("vault_path", "vault"))
    in_progress_dir = vault / "In_Progress" / agent
    if not in_progress_dir.exists():
        return []
    return [str(p) for p in in_progress_dir.glob("*.md")]


def is_claimed(task_path: str, settings: dict) -> bool:
    """Check if a task file has been claimed by any agent."""
    task_name = Path(task_path).name
    vault = Path(settings.get("vault_path", "vault"))
    in_progress = vault / "In_Progress"
    for agent_dir in in_progress.iterdir():
        if agent_dir.is_dir():
            if (agent_dir / task_name).exists():
                return True
    return False


def get_task_owner(task_path: str, settings: dict) -> str | None:
    """Return which agent owns a task, or None if unclaimed."""
    task_name = Path(task_path).name
    vault = Path(settings.get("vault_path", "vault"))
    in_progress = vault / "In_Progress"
    for agent_dir in in_progress.iterdir():
        if agent_dir.is_dir():
            if (agent_dir / task_name).exists():
                return agent_dir.name
    return None


def _log_claim(agent: str, original: str, dest: str, settings: dict):
    audit_log = settings.get("audit_log", "vault/audit_log.md")
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: task_claimed\n"
        f"  Agent: {agent}\n"
        f"  Original: {original}\n"
        f"  Claimed_to: {dest}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, "a") as f:
            f.write(entry)
    except Exception:
        pass


def _run_tests(settings: dict):
    """Self-test claim-by-move logic."""
    import tempfile
    vault = Path(settings.get("vault_path", "vault"))

    # Create a temp task
    test_inbox = vault / "Inbox" / "email"
    test_inbox.mkdir(parents=True, exist_ok=True)
    test_file = test_inbox / "test_claim_task.md"
    test_file.write_text("---\ntitle: Test Claim\n---\nTest content\n")

    print(f"[TEST] Created test task: {test_file}")

    # Test claim
    ok, result = claim_task(str(test_file), "cloud", settings)
    print(f"[TEST] Claim result: ok={ok}, path={result}")
    assert ok, f"Claim should succeed: {result}"

    # Test is_claimed
    claimed = is_claimed(str(test_file), settings)
    print(f"[TEST] is_claimed (original path): {claimed}")

    # Test double-claim fails
    cloud_path = result
    ok2, result2 = claim_task(cloud_path, "local", settings)
    print(f"[TEST] Double claim: ok={ok2} (should be False)")
    assert not ok2, "Double claim should fail"

    # Test release
    released = release_task(cloud_path, True, settings)
    print(f"[TEST] Released to: {released}")

    print("[TEST] All agent_coordination tests PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Agent coordination — claim-by-move")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--test", action="store_true", help="Run self-tests")
    parser.add_argument("--list", metavar="AGENT", help="List tasks owned by agent")
    parser.add_argument("--claim", metavar="PATH", help="Claim a task file")
    parser.add_argument("--agent", default="cloud", help="Agent name for --claim")
    args = parser.parse_args()

    with open(args.settings) as f:
        settings = json.load(f)

    if args.test:
        _run_tests(settings)
    elif args.list:
        tasks = get_owned_tasks(args.list, settings)
        print(f"Tasks owned by {args.list}:")
        for t in tasks:
            print(f"  {t}")
    elif args.claim:
        ok, result = claim_task(args.claim, args.agent, settings)
        print(f"Claim: ok={ok}, result={result}")
