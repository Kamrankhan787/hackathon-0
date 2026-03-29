"""
cloud_agent.py — Platinum Cloud Observe-Plan-Draft-Delegate-Sync loop.
Extends Gold's ralph_wiggum.py with dual-agent coordination.
5-phase loop: OBSERVE -> PLAN -> DELEGATE -> DRAFT -> SYNC
Loop interval: 90 seconds
Writes ONLY to /Updates/cloud_status.md, NEVER Dashboard.md.
"""
import os
import sys
import json
import time
import argparse
from pathlib import Path
from datetime import datetime

try:
    import anthropic
    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False


def load_settings(settings_path: str) -> dict:
    with open(settings_path) as f:
        return json.load(f)


def parse_frontmatter(content: str) -> dict:
    fm = {}
    if not content.startswith("---"):
        return fm
    end = content.find("\n---", 3)
    if end == -1:
        return fm
    block = content[3:end].strip()
    for line in block.splitlines():
        if ":" in line:
            key, _, val = line.partition(":")
            fm[key.strip()] = val.strip().strip('"').strip("'")
    return fm


def write_frontmatter_field(filepath: Path, key: str, value: str):
    """Update a single frontmatter field in a markdown file."""
    content = filepath.read_text(encoding='utf-8')
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end != -1:
            block = content[3:end]
            import re
            pattern = rf'^{re.escape(key)}:.*$'
            new_line = f"{key}: {value}"
            if re.search(pattern, block, re.MULTILINE):
                block = re.sub(pattern, new_line, block, flags=re.MULTILINE)
            else:
                block = block.rstrip() + f"\n{new_line}"
            content = f"---{block}\n---{content[end+4:]}"
    filepath.write_text(content, encoding='utf-8')


def phase_observe(settings: dict) -> dict:
    """
    OBSERVE: Scan all domain folders, In_Progress/cloud/, Updates/.
    Returns state dict with file counts and pending tasks.
    """
    vault = Path(settings.get('vault_path', 'vault'))
    state = {
        'inbox': {},
        'needs_action': {},
        'in_progress_cloud': [],
        'pending_approval': {},
        'updates': {},
        'timestamp': datetime.now().isoformat(),
    }

    # Scan inbox subfolders
    inbox_base = vault / 'Inbox'
    if inbox_base.exists():
        for subfolder in inbox_base.iterdir():
            if subfolder.is_dir():
                files = list(subfolder.glob('*.md'))
                if files:
                    state['inbox'][subfolder.name] = [f.name for f in files]

    # Scan Needs_Action subfolders
    na_base = vault / 'Needs_Action'
    if na_base.exists():
        for subfolder in na_base.iterdir():
            if subfolder.is_dir():
                files = list(subfolder.glob('*.md'))
                if files:
                    state['needs_action'][subfolder.name] = [f.name for f in files]

    # Scan In_Progress/cloud
    cloud_ip = vault / 'In_Progress' / 'cloud'
    if cloud_ip.exists():
        state['in_progress_cloud'] = [f.name for f in cloud_ip.glob('*.md')]

    # Scan Pending_Approval
    pa_base = vault / 'Pending_Approval'
    if pa_base.exists():
        for subfolder in pa_base.iterdir():
            if subfolder.is_dir():
                files = list(subfolder.glob('*.md'))
                if files:
                    state['pending_approval'][subfolder.name] = len(files)

    # Check Updates
    updates_dir = vault / 'Updates'
    if updates_dir.exists():
        for f in updates_dir.glob('*.md'):
            state['updates'][f.name] = f.stat().st_mtime

    return state


def phase_plan(state: dict, settings: dict) -> list[dict]:
    """
    PLAN: Call Claude claude-sonnet-4-6 with vault state to determine tasks.
    Returns list of planned task dicts.
    """
    if not ANTHROPIC_AVAILABLE:
        return _plan_heuristic(state)

    api_key = os.environ.get('ANTHROPIC_API_KEY', '')
    if not api_key:
        return _plan_heuristic(state)

    client = anthropic.Anthropic(api_key=api_key)

    total_inbox = sum(len(v) for v in state['inbox'].values())
    total_na = sum(len(v) for v in state['needs_action'].values())

    prompt = f"""You are the Cloud Agent for a Platinum tier Digital FTE (AI Chief of Staff).

Current vault state:
- Inbox items: {json.dumps(state['inbox'], indent=2)}
- Needs Action: {json.dumps(state['needs_action'], indent=2)}
- In Progress (cloud): {state['in_progress_cloud']}
- Pending Approval counts: {json.dumps(state['pending_approval'])}

You are the CLOUD agent. You handle: email triage, drafting replies, social content drafting, research, planning.
You NEVER handle: payments, WhatsApp, direct sending.

List the top 5 tasks to do this iteration as JSON array:
[{{"task_type": "...", "domain": "...", "action": "...", "priority": "P1|P2|P3", "autonomous": true|false}}]

Focus on inbox items that need triage or drafting. If nothing urgent, output [].
Respond with ONLY the JSON array."""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=600,
            messages=[{"role": "user", "content": prompt}]
        )
        raw = response.content[0].text.strip()
        import re
        match = re.search(r'\[.*\]', raw, re.DOTALL)
        if match:
            return json.loads(match.group())
        return json.loads(raw)
    except Exception as e:
        print(f"[CLOUD] Plan error: {e}")
        return _plan_heuristic(state)


def _plan_heuristic(state: dict) -> list[dict]:
    """Fallback planning without Claude."""
    tasks = []
    for domain, files in state['inbox'].items():
        for f in files[:3]:  # Max 3 per domain per iteration
            tasks.append({
                'task_type': 'email_triage' if domain == 'email' else 'social_triage',
                'domain': domain,
                'action': f'triage_{f}',
                'priority': 'P2',
                'autonomous': True,
                'file': f,
            })
    return tasks


def phase_delegate(planned_tasks: list[dict], settings: dict) -> tuple[list[dict], list[dict]]:
    """
    DELEGATE: Classify each task as cloud or local.
    Returns (cloud_tasks, local_tasks)
    """
    try:
        sys.path.insert(0, str(Path(__file__).parent))
        from cloud_local_delegator import classify_agent
    except ImportError:
        classify_agent = lambda t: 'local' if t.get('domain') in ('payments', 'whatsapp') else 'cloud'

    cloud_tasks = []
    local_tasks = []
    for task in planned_tasks:
        agent = classify_agent(task)
        task['assigned_agent'] = agent
        if agent == 'local':
            local_tasks.append(task)
        else:
            cloud_tasks.append(task)

    return cloud_tasks, local_tasks


def phase_draft(cloud_tasks: list[dict], state: dict, settings: dict) -> list[str]:
    """
    DRAFT: Execute cloud-assigned tasks (triage, planning, drafting).
    Returns list of created/updated file paths.
    """
    vault = Path(settings.get('vault_path', 'vault'))
    created = []

    for task in cloud_tasks[:5]:  # Process max 5 per iteration
        domain = task.get('domain', 'email')
        task_type = task.get('task_type', 'triage')

        # Find the actual file to process
        inbox_files = state.get('inbox', {}).get(domain, [])
        if not inbox_files:
            continue

        inbox_dir = vault / 'Inbox' / domain
        for filename in inbox_files[:1]:  # Process one at a time
            filepath = inbox_dir / filename
            if not filepath.exists():
                continue

            # Claim the task
            try:
                from agent_coordination import claim_task
                ok, claimed_path = claim_task(str(filepath), 'cloud', settings)
                if not ok:
                    continue
                process_path = Path(claimed_path)
            except ImportError:
                process_path = filepath

            # Draft response using Claude or template
            draft = _create_draft(process_path, task_type, settings)
            if draft:
                # Write draft to Pending_Approval
                pa_dir = vault / 'Pending_Approval' / domain
                pa_dir.mkdir(parents=True, exist_ok=True)
                draft_file = pa_dir / f"draft_{process_path.stem}.md"
                draft_file.write_text(draft, encoding='utf-8')
                created.append(str(draft_file))
                print(f"[CLOUD] Drafted: {draft_file.name}")

                # Release claimed task to Done
                try:
                    from agent_coordination import release_task
                    release_task(str(process_path), True, settings, domain)
                except ImportError:
                    pass

    return created


def _create_draft(task_path: Path, task_type: str, settings: dict) -> str:
    """Create a draft response for a task."""
    content = task_path.read_text(encoding='utf-8')
    fm = parse_frontmatter(content)
    ts = datetime.now().isoformat()

    if not ANTHROPIC_AVAILABLE or not os.environ.get('ANTHROPIC_API_KEY'):
        # Template draft
        return f"""---
title: "Draft: {fm.get('title', task_path.stem)}"
original_task: "{task_path.name}"
task_type: draft_reply
domain: "{fm.get('domain', 'email')}"
agent: cloud
target_agent: local
approved: false
requires_approval: true
created: "{ts}"
drafted_by: cloud_agent
---

# Draft Response

**Original:** {fm.get('title', task_path.stem)}
**From:** {fm.get('from', 'unknown')}

## Suggested Reply

Thank you for your message. I have reviewed your inquiry and will respond in detail shortly.

[Cloud agent drafted this -- review and approve for sending]

## Original Content

{content[content.find('---', 3) + 3:].strip() if '---' in content[3:] else content}
"""

    # Use Claude to draft
    api_key = os.environ.get('ANTHROPIC_API_KEY')
    client = anthropic.Anthropic(api_key=api_key)
    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=800,
            messages=[{"role": "user", "content": f"Draft a professional response to this {task_type}:\n\n{content[:2000]}"}]
        )
        draft_body = response.content[0].text.strip()
    except Exception as e:
        draft_body = f"[Draft error: {e}]"

    return f"""---
title: "Draft: {fm.get('title', task_path.stem)}"
original_task: "{task_path.name}"
task_type: draft_reply
domain: "{fm.get('domain', 'email')}"
agent: cloud
target_agent: local
approved: false
requires_approval: true
created: "{ts}"
drafted_by: cloud_agent
---

# Draft Response

**Original:** {fm.get('title', task_path.stem)}

## Suggested Reply

{draft_body}
"""


def update_cloud_status(iteration: int, state: dict, cloud_tasks: list, local_tasks: list,
                         created: list, settings: dict):
    """Write status to /Updates/cloud_status.md ONLY (not Dashboard.md)."""
    vault = Path(settings.get('vault_path', 'vault'))
    status_path = vault / 'Updates' / 'cloud_status.md'
    status_path.parent.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().isoformat()
    total_inbox = sum(len(v) for v in state['inbox'].values())

    content = f"""---
last_updated: {ts}
agent: cloud
iteration: {iteration}
---

# Cloud Agent Status

> Written by Cloud Agent only. Local Agent reads this.

## Current State

- **Loop iteration:** {iteration}
- **Last run:** {ts}
- **Status:** ACTIVE
- **Inbox items found:** {total_inbox}
- **Cloud tasks this iteration:** {len(cloud_tasks)}
- **Local tasks queued:** {len(local_tasks)}
- **Drafts created:** {len(created)}

## Recent Cloud Activity

{chr(10).join(f"- {Path(p).name}" for p in created[-5:]) or "- Nothing drafted this iteration"}

## Pending for Local Agent

{chr(10).join(f"- {t.get('domain', 'unknown')}: {t.get('task_type', 'unknown')}" for t in local_tasks) or "- Nothing pending for local"}

## Vault State Summary

{chr(10).join(f"- Inbox/{k}: {len(v)} items" for k, v in state['inbox'].items()) or "- Inbox empty"}
"""
    status_path.write_text(content, encoding='utf-8')


def run_loop(settings_path: str, max_iterations: int = 0):
    """Main cloud agent loop."""
    settings = load_settings(settings_path)
    interval = settings.get('agents', {}).get('cloud', {}).get('loop_interval', 90)
    iteration = 0

    print(f"[CLOUD] Cloud Agent started (interval: {interval}s)")

    while True:
        iteration += 1
        print(f"\n[CLOUD] === Iteration {iteration} @ {datetime.now().isoformat()} ===")

        try:
            # Phase 1: OBSERVE
            print("[CLOUD] Phase 1: OBSERVE")
            state = phase_observe(settings)

            # Phase 2: PLAN
            print("[CLOUD] Phase 2: PLAN")
            planned = phase_plan(state, settings)
            print(f"[CLOUD] Planned {len(planned)} tasks")

            # Phase 3: DELEGATE
            print("[CLOUD] Phase 3: DELEGATE")
            cloud_tasks, local_tasks = phase_delegate(planned, settings)
            print(f"[CLOUD] Cloud: {len(cloud_tasks)}, Local: {len(local_tasks)}")

            # Phase 4: DRAFT
            print("[CLOUD] Phase 4: DRAFT")
            created = phase_draft(cloud_tasks, state, settings)
            print(f"[CLOUD] Created {len(created)} drafts")

            # Update cloud status
            update_cloud_status(iteration, state, cloud_tasks, local_tasks, created, settings)

            # Phase 5: SYNC
            print("[CLOUD] Phase 5: SYNC")
            try:
                from vault_sync import sync_push, load_sync_config
                sync_config = load_sync_config(settings_path)
                vault_path = settings.get('vault_path', 'vault')
                ok, msg = sync_push(vault_path, f"cloud_agent iteration {iteration}", "cloud", sync_config)
                print(f"[CLOUD] Sync: {'OK' if ok else 'FAIL'} -- {msg}")
            except Exception as e:
                print(f"[CLOUD] Sync error: {e}")

            # Log to audit
            _log_iteration(iteration, len(planned), len(created), settings)

        except Exception as e:
            print(f"[CLOUD] Loop error: {e}")
            import traceback
            traceback.print_exc()

        if max_iterations and iteration >= max_iterations:
            print(f"[CLOUD] Reached max iterations ({max_iterations}), stopping")
            break

        time.sleep(interval)


def _log_iteration(iteration: int, planned: int, created: int, settings: dict):
    audit_log = settings.get('audit_log', 'vault/audit_log.md')
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: cloud_agent_iteration\n"
        f"  Source: cloud_agent\n"
        f"  Iteration: {iteration}\n"
        f"  Planned_tasks: {planned}\n"
        f"  Drafts_created: {created}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, 'a') as f:
            f.write(entry)
    except Exception:
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cloud Agent -- Platinum tier")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--once", action="store_true", help="Run one iteration and exit")
    parser.add_argument("--max-iterations", type=int, default=0)
    args = parser.parse_args()

    run_loop(args.settings, max_iterations=1 if args.once else args.max_iterations)
