"""
vault_sync.py — Git push/pull wrapper for Platinum dual-agent vault sync.
Cloud and Local agents share state exclusively through this Git-synced vault.
"""
import os
import json
import subprocess
import argparse
from pathlib import Path
from datetime import datetime


def load_sync_config(settings_path: str) -> dict:
    with open(settings_path) as f:
        settings = json.load(f)
    sync_config_path = settings.get("sync", {}).get("config_file", "config/sync.json")
    with open(sync_config_path) as f:
        return json.load(f)


def _run_git(args: list[str], cwd: str, timeout: int = 30) -> tuple[int, str, str]:
    """Run a git command in the vault directory. Returns (returncode, stdout, stderr)."""
    result = subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def sync_push(vault_path: str, message: str, agent: str = "agent", sync_config: dict = None) -> tuple[bool, str]:
    """
    git add → git commit → git push
    On push conflict: pull-rebase first, then retry once.
    Returns (success, detail_message)
    """
    vault = Path(vault_path).resolve()

    if not (vault / ".git").exists():
        return False, f"Not a git repo: {vault}"

    ts = datetime.now().isoformat()
    template = (sync_config or {}).get(
        "commit_message_template",
        "[{agent}] {action} — {timestamp}"
    )
    commit_msg = template.format(agent=agent, action=message, timestamp=ts)

    # git add all vault changes
    rc, out, err = _run_git(["add", "."], cwd=str(vault))
    if rc != 0:
        return False, f"git add failed: {err}"

    # Check if there's anything to commit
    rc, out, err = _run_git(["status", "--porcelain"], cwd=str(vault))
    if not out.strip():
        return True, "Nothing to commit — vault is up to date"

    # git commit
    rc, out, err = _run_git(["commit", "-m", commit_msg], cwd=str(vault))
    if rc != 0:
        return False, f"git commit failed: {err}"

    # git push (with retry on conflict)
    remote_url = (sync_config or {}).get("git_remote_url", "")
    branch = (sync_config or {}).get("branch", "main")
    max_retries = (sync_config or {}).get("max_retries", 3)

    for attempt in range(max_retries):
        rc, out, err = _run_git(["push", "origin", branch], cwd=str(vault))
        if rc == 0:
            _log_sync("push", vault_path, commit_msg, True, sync_config)
            return True, f"Pushed: {commit_msg}"

        # Conflict — try pull-rebase
        strategy = (sync_config or {}).get("conflict_strategy", "pull-rebase")
        if strategy == "pull-rebase":
            rc2, out2, err2 = _run_git(["pull", "--rebase", "origin", branch], cwd=str(vault))
            if rc2 != 0:
                _log_sync("push_conflict_rebase_fail", vault_path, err2, False, sync_config)
                return False, f"Pull-rebase failed: {err2}"
        else:
            _log_sync("push_conflict", vault_path, err, False, sync_config)
            return False, f"Push conflict (attempt {attempt + 1}): {err}"

    _log_sync("push_failed", vault_path, err, False, sync_config)
    return False, f"Push failed after {max_retries} attempts: {err}"


def sync_pull(vault_path: str, sync_config: dict = None) -> tuple[bool, str]:
    """
    git fetch → git pull --rebase
    Returns (success, detail_message)
    """
    vault = Path(vault_path).resolve()

    if not (vault / ".git").exists():
        return False, f"Not a git repo: {vault}"

    branch = (sync_config or {}).get("branch", "main")

    # fetch
    rc, out, err = _run_git(["fetch", "origin"], cwd=str(vault))
    if rc != 0:
        return False, f"git fetch failed: {err}"

    # pull with rebase
    rc, out, err = _run_git(["pull", "--rebase", "origin", branch], cwd=str(vault))
    if rc != 0:
        _log_sync("pull_failed", vault_path, err, False, sync_config)
        return False, f"git pull failed: {err}"

    _log_sync("pull", vault_path, out or "up to date", True, sync_config)
    return True, out or "Already up to date"


def get_pending_changes(vault_path: str) -> list[str]:
    """
    git status — return list of changed file paths.
    """
    vault = Path(vault_path).resolve()
    rc, out, err = _run_git(["status", "--porcelain"], cwd=str(vault))
    if rc != 0:
        return []
    changes = []
    for line in out.splitlines():
        if line.strip():
            # Format: "XY filename"
            changes.append(line[3:].strip())
    return changes


def init_repo(vault_path: str, remote_url: str, sync_config: dict = None) -> tuple[bool, str]:
    """
    git init + remote add + initial commit + push
    Returns (success, message)
    """
    vault = Path(vault_path).resolve()

    if (vault / ".git").exists():
        return False, "Already a git repo"

    # git init
    rc, out, err = _run_git(["init", "-b", "main"], cwd=str(vault))
    if rc != 0:
        # Try without -b for older git
        rc, out, err = _run_git(["init"], cwd=str(vault))
        if rc != 0:
            return False, f"git init failed: {err}"

    # Set author
    author_name = (sync_config or {}).get("commit_author_name", "Digital FTE Platinum")
    author_email = (sync_config or {}).get("commit_author_email", "platinum-agent@digitalfte.local")
    _run_git(["config", "user.name", author_name], cwd=str(vault))
    _run_git(["config", "user.email", author_email], cwd=str(vault))

    # Add remote
    rc, out, err = _run_git(["remote", "add", "origin", remote_url], cwd=str(vault))
    if rc != 0:
        return False, f"git remote add failed: {err}"

    # Initial commit
    rc, out, err = _run_git(["add", "."], cwd=str(vault))
    rc, out, err = _run_git(["commit", "-m", "Initial Platinum vault commit"], cwd=str(vault))
    if rc != 0:
        return False, f"Initial commit failed: {err}"

    branch = (sync_config or {}).get("branch", "main")
    rc, out, err = _run_git(["push", "-u", "origin", branch], cwd=str(vault))
    if rc != 0:
        return False, f"Initial push failed: {err}"

    return True, f"Repo initialized and pushed to {remote_url}"


def _log_sync(action: str, vault_path: str, detail: str, success: bool, sync_config: dict):
    """Append to vault/Updates/sync_log.md"""
    try:
        log_path = Path(vault_path) / "Updates" / "sync_log.md"
        ts = datetime.now().isoformat()
        status = "OK" if success else "FAIL"
        entry = f"[{ts}] {status} {action}: {detail[:200]}\n"
        with open(log_path, "a") as f:
            f.write(entry)
    except Exception:
        pass


def _run_test(settings_path: str):
    """Test vault sync without requiring a remote."""
    with open(settings_path) as f:
        settings = json.load(f)

    sync_config_path = settings.get("sync", {}).get("config_file", "config/sync.json")
    with open(sync_config_path) as f:
        sync_config = json.load(f)

    vault_path = settings.get("vault_path", "vault")
    vault = Path(vault_path).resolve()

    print(f"[TEST] Vault path: {vault}")
    print(f"[TEST] Git repo exists: {(vault / '.git').exists()}")

    if not (vault / ".git").exists():
        print("[TEST] Initializing local-only git repo for test...")
        rc, out, err = _run_git(["init", "-b", "main"], cwd=str(vault))
        if rc != 0:
            rc, out, err = _run_git(["init"], cwd=str(vault))
        _run_git(["config", "user.email", "test@test.local"], cwd=str(vault))
        _run_git(["config", "user.name", "Test"], cwd=str(vault))

    # Test get_pending_changes
    changes = get_pending_changes(vault_path)
    print(f"[TEST] Pending changes: {len(changes)} files")
    for c in changes[:5]:
        print(f"  - {c}")

    # Test local commit (no push)
    rc, out, err = _run_git(["add", "."], cwd=str(vault))
    rc, out, err = _run_git(["commit", "-m", "Test commit from vault_sync --test"], cwd=str(vault))
    print(f"[TEST] Local commit: rc={rc}, {out or err}")

    print("[TEST] vault_sync test complete (no remote push attempted)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Vault Git sync wrapper")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--test", action="store_true", help="Test local git operations")
    parser.add_argument("--push", metavar="MSG", help="Push with message")
    parser.add_argument("--pull", action="store_true", help="Pull from remote")
    parser.add_argument("--status", action="store_true", help="Show pending changes")
    parser.add_argument("--init", metavar="URL", help="Initialize repo with remote URL")
    parser.add_argument("--agent", default="local", help="Agent name for commit message")
    args = parser.parse_args()

    if args.test:
        _run_test(args.settings)
    else:
        with open(args.settings) as f:
            settings = json.load(f)
        sync_config_path = settings.get("sync", {}).get("config_file", "config/sync.json")
        with open(sync_config_path) as f:
            sync_config = json.load(f)
        vault_path = settings.get("vault_path", "vault")

        if args.push:
            ok, msg = sync_push(vault_path, args.push, args.agent, sync_config)
            print(f"Push: {'OK' if ok else 'FAIL'} — {msg}")
        elif args.pull:
            ok, msg = sync_pull(vault_path, sync_config)
            print(f"Pull: {'OK' if ok else 'FAIL'} — {msg}")
        elif args.status:
            changes = get_pending_changes(vault_path)
            print(f"Pending changes ({len(changes)} files):")
            for c in changes:
                print(f"  {c}")
        elif args.init:
            ok, msg = init_repo(vault_path, args.init, sync_config)
            print(f"Init: {'OK' if ok else 'FAIL'} — {msg}")
