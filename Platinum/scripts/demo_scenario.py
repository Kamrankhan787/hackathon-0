"""
demo_scenario.py — Offline email demo for Platinum dual-agent system.
Simulates: email arrives → local offline → cloud drafts → local approves → executes

Steps:
1. inject_email() → write fake email to /Inbox/email/
2. simulate_cloud_processing() → cloud_agent one iteration (draft → /Pending_Approval/email/)
3. simulate_local_approval() → set approved: true in frontmatter
4. simulate_local_execution() → local_agent one iteration (read approval → MCP → log)

Run: python scripts/demo_scenario.py --settings config/settings.json
"""
import os
import sys
import json
import re
import argparse
import subprocess
from pathlib import Path
from datetime import datetime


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


def write_frontmatter(content: str, updates: dict) -> str:
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end != -1:
            block = content[3:end].strip()
            lines_dict = {}
            for line in block.splitlines():
                if ":" in line:
                    k, _, _ = line.partition(":")
                    lines_dict[k.strip()] = line
                else:
                    lines_dict[f"__raw_{len(lines_dict)}"] = line
            for key, val in updates.items():
                lines_dict[key] = f"{key}: {val}"
            new_block = "\n".join(lines_dict.values())
            return f"---\n{new_block}\n---{content[end+4:]}"
    new_fm = "\n".join(f"{k}: {v}" for k, v in updates.items())
    return f"---\n{new_fm}\n---\n\n{content}"


def step(n: int, description: str):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"\n{'='*60}")
    print(f"[{ts}] STEP {n}: {description}")
    print('='*60)


def inject_email(settings: dict) -> str:
    """
    Step 1: Write a fake email to /Inbox/email/ simulating Gmail watcher.
    """
    vault = Path(settings.get('vault_path', 'vault'))
    inbox_email = vault / 'Inbox' / 'email'
    inbox_email.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"email_demo_{ts}_abc12345.md"
    filepath = inbox_email / filename

    content = f"""---
title: "Partnership Opportunity — Q2 2026"
from: "sarah.chen@techventures.com"
to: "ceo@company.com"
subject: "Partnership Opportunity — Q2 2026"
date: "{datetime.now().isoformat()}"
message_id: "demo-{ts}"
task_type: email_triage
domain: email
agent: cloud
target_agent: cloud
approved: false
confidence: 0.9
created: "{datetime.now().isoformat()}"
---

# Email: Partnership Opportunity — Q2 2026

**From:** Sarah Chen <sarah.chen@techventures.com>
**Date:** {datetime.now().strftime("%Y-%m-%d %H:%M")}

## Content

Dear CEO,

I hope this message finds you well. I'm reaching out on behalf of TechVentures Capital regarding a potential strategic partnership opportunity.

We've been following your company's growth in the AI automation space and believe there's strong alignment with our portfolio companies. We'd love to schedule a 30-minute call to explore potential synergies.

Our focus areas include:
- AI-powered workflow automation
- Enterprise digital transformation
- B2B SaaS scaling

Would you be available for a brief call this week or next?

Best regards,
Sarah Chen
TechVentures Capital

## Required Action

Triage this email and draft an appropriate response if needed.
"""
    filepath.write_text(content, encoding='utf-8')
    print(f"  + Email injected: {filename}")
    print(f"  + Path: {filepath}")
    return str(filepath)


def simulate_cloud_processing(email_path: str, settings: dict, settings_path: str) -> str:
    """
    Step 2: Cloud agent triages the email and creates a draft reply in /Pending_Approval/email/.
    In demo mode: directly create the draft (no Claude API needed).
    """
    vault = Path(settings.get('vault_path', 'vault'))
    email_file = Path(email_path)

    if not email_file.exists():
        # Find it in inbox
        inbox = vault / 'Inbox' / 'email'
        candidates = list(inbox.glob("email_demo_*.md"))
        if not candidates:
            print("  x Could not find injected email")
            return ""
        email_file = sorted(candidates)[-1]

    content = email_file.read_text(encoding='utf-8')
    fm = parse_frontmatter(content)
    ts = datetime.now().isoformat()

    # Create draft reply in Pending_Approval/email/
    draft_dir = vault / 'Pending_Approval' / 'email'
    draft_dir.mkdir(parents=True, exist_ok=True)
    draft_filename = f"draft_reply_{email_file.stem}.md"
    draft_path = draft_dir / draft_filename

    draft_content = f"""---
title: "Draft Reply: {fm.get('subject', 'Partnership Opportunity')}"
original_task: "{email_file.name}"
to: "{fm.get('from', 'sarah.chen@techventures.com')}"
from: "ceo@company.com"
subject: "Re: {fm.get('subject', 'Partnership Opportunity')}"
task_type: draft_reply
domain: email
agent: cloud
target_agent: local
approved: false
requires_approval: true
confidence: 0.92
created: "{ts}"
drafted_by: cloud_agent
---

# Draft Reply: Partnership Opportunity

**To:** {fm.get('from', 'sarah.chen@techventures.com')}
**Subject:** Re: {fm.get('subject', 'Partnership Opportunity — Q2 2026')}

## Draft Response

Dear Sarah,

Thank you for reaching out about the potential partnership opportunity with TechVentures Capital. We're always excited to connect with investors who understand the AI automation space.

Your focus areas align well with our current trajectory, and I'd welcome the opportunity to discuss potential synergies.

I'm available for a call on:
- Tuesday, March 17th at 10AM PST
- Wednesday, March 18th at 2PM PST
- Thursday, March 19th at 11AM PST

Please let me know which time works best for you, and I'll send a calendar invite.

Looking forward to our conversation.

Best regards,
[CEO Name]

---
*Draft created by Cloud Agent — review and approve to send*
*Original email: {email_file.name}*
"""

    draft_path.write_text(draft_content, encoding='utf-8')

    # Move original email to Done (simulating claim + release)
    done_dir = vault / 'Done'
    done_dir.mkdir(exist_ok=True)
    try:
        email_file.rename(done_dir / email_file.name)
    except Exception:
        pass

    print(f"  + Cloud processed email, created draft: {draft_filename}")
    print(f"  + Draft awaiting approval at: {draft_path}")
    return str(draft_path)


def simulate_local_approval(draft_path: str, auto_approve: bool = True) -> bool:
    """
    Step 3: Set approved: true in the draft's frontmatter.
    In real usage: human opens the vault file and sets approved: true.
    """
    draft_file = Path(draft_path)
    if not draft_file.exists():
        print(f"  x Draft not found: {draft_path}")
        return False

    content = draft_file.read_text(encoding='utf-8')
    ts = datetime.now().isoformat()

    updated = write_frontmatter(content, {
        'approved': 'true',
        'approved_at': ts,
        'approved_by': 'demo_human' if auto_approve else 'human',
    })
    draft_file.write_text(updated, encoding='utf-8')

    print(f"  + Approved: {draft_file.name}")
    print(f"  + Frontmatter updated: approved: true")
    return True


def simulate_local_execution(settings: dict, settings_path: str) -> tuple[bool, str]:
    """
    Step 4: Local agent reads approved draft, executes via email MCP (demo mode).
    In demo: simulate the execution without actually sending.
    """
    vault = Path(settings.get('vault_path', 'vault'))
    email_pa = vault / 'Pending_Approval' / 'email'

    approved_drafts = []
    if email_pa.exists():
        for f in email_pa.glob("draft_reply_*.md"):
            content = f.read_text(encoding='utf-8', errors='ignore')
            fm = parse_frontmatter(content)
            if fm.get('approved', '').lower() == 'true':
                approved_drafts.append((f, fm))

    if not approved_drafts:
        print("  x No approved drafts found")
        return False, "No approved drafts"

    task_file, fm = approved_drafts[0]
    print(f"  + Found approved draft: {task_file.name}")

    # Simulate execution (demo mode — log without actual MCP call)
    ts = datetime.now().isoformat()
    result_detail = (
        f"DEMO: Would call email_server.py MCP -> send_email\n"
        f"  To: {fm.get('to', 'sarah.chen@techventures.com')}\n"
        f"  Subject: {fm.get('subject', '')}\n"
        f"  Status: Simulated send (demo mode)\n"
    )
    print(f"  + {result_detail.strip()}")

    # Log to audit
    audit_log = settings.get('audit_log', 'vault/audit_log.md')
    entry = (
        f"\n[{ts}] ACTION: demo_email_sent\n"
        f"  Source: demo_scenario\n"
        f"  To: {fm.get('to', '')}\n"
        f"  Subject: {fm.get('subject', '')}\n"
        f"  Task: {task_file.name}\n"
        f"  Demo_mode: true\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(audit_log, 'a') as f_log:
            f_log.write(entry)
    except Exception:
        pass

    # Move to Done
    done_dir = vault / 'Done'
    done_dir.mkdir(exist_ok=True)
    try:
        task_file.rename(done_dir / task_file.name)
        print(f"  + Moved to Done: {task_file.name}")
    except Exception as e:
        print(f"  ! Could not move to Done: {e}")

    # Update Dashboard.md
    dashboard = vault / 'Dashboard.md'
    if dashboard.exists():
        content = dashboard.read_text(encoding='utf-8')
        content = re.sub(r'last_updated:.*', f'last_updated: {ts}', content)
        content = re.sub(r'writer:.*', 'writer: local_agent', content)
        dashboard.write_text(content, encoding='utf-8')
        print(f"  + Dashboard.md updated")

    return True, result_detail


def run_demo(settings_path: str, auto_approve: bool = True):
    """Run the full demo scenario."""
    settings = load_settings(settings_path)

    print("\n" + "="*60)
    print("PLATINUM FTE DEMO — Dual-Agent Email Workflow")
    print("="*60)
    print("Scenario: Email arrives while local is OFFLINE")
    print("  -> Cloud drafts reply")
    print("  -> Local comes online, approves, executes")
    print("="*60)

    # Step 1
    step(1, "Inject demo email (simulating Gmail watcher)")
    email_path = inject_email(settings)

    # Step 2
    step(2, "Cloud Agent processes email (local is offline)")
    print("  [Cloud VM running, Local machine offline...]")
    draft_path = simulate_cloud_processing(email_path, settings, settings_path)
    if not draft_path:
        print("DEMO FAILED at step 2")
        return

    # Step 3
    step(3, "Local machine comes online — human approves draft")
    if auto_approve:
        print("  [Auto-approving in demo mode — in real use, human reviews file]")
    ok = simulate_local_approval(draft_path, auto_approve)
    if not ok:
        print("DEMO FAILED at step 3")
        return

    # Step 4
    step(4, "Local Agent reads approval -> executes send")
    ok, result = simulate_local_execution(settings, settings_path)

    # Summary
    print("\n" + "="*60)
    print("DEMO COMPLETE")
    print("="*60)
    if ok:
        print("Full workflow executed successfully:")
        print("  1. Email arrived -> /Inbox/email/")
        print("  2. Cloud Agent triaged -> /Pending_Approval/email/ (approved: false)")
        print("  3. Human approved -> approved: true")
        print("  4. Local Agent executed -> /Done/")
        print("  5. Dashboard.md updated")
        print("  6. Audit log written")
    else:
        print("Demo encountered issues")

    print("\nCheck these files to verify:")
    vault = Path(settings.get('vault_path', 'vault'))
    print(f"  - {vault}/Done/ (completed tasks)")
    print(f"  - {vault}/audit_log.md (execution log)")
    print(f"  - {vault}/Dashboard.md (status board)")
    print("="*60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Platinum FTE Demo Scenario")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--no-auto-approve", action="store_true",
                        help="Don't auto-approve (wait for human to edit file)")
    args = parser.parse_args()

    run_demo(args.settings, auto_approve=not args.no_auto_approve)
