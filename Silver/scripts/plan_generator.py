"""
Plan Generator — Silver Tier Digital FTE
Uses Claude API to analyze complex tasks and generate Plan.md files
with explicit steps, dependencies, and human approval checkpoints.

Triggered when an item in /Needs_Action is flagged as 'complex'
(multiple steps required, or marked with [COMPLEX] in the title).
"""

import os
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

COMPLEXITY_MARKERS = ["[COMPLEX]", "[MULTI-STEP]", "[PROJECT]", "[PLAN NEEDED]"]
COMPLEXITY_THRESHOLD = 3  # Min number of steps to trigger plan generation


PLAN_SYSTEM_PROMPT = """You are a Silver-tier Digital FTE planning assistant.
Your job is to analyze a task item and produce a structured Plan.md for it.

Rules:
- Break the task into clear, numbered steps.
- Mark each step that requires human approval with: ⚠️ APPROVAL REQUIRED
- Mark each step that is fully automatable with: 🤖 AUTO
- Estimate effort for each step: Quick (< 15 min), Standard (15–60 min), Complex (> 1 hr).
- Identify dependencies between steps.
- Flag any risks or blockers.
- Keep language concise and actionable.

Output format: Markdown. No preamble. Start directly with the plan."""


def extract_task_metadata(task_file: Path) -> dict:
    """Parses YAML frontmatter from a task .md file."""
    content = task_file.read_text(encoding="utf-8")
    meta = {}

    frontmatter_match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
    if frontmatter_match:
        for line in frontmatter_match.group(1).splitlines():
            if ":" in line:
                key, _, val = line.partition(":")
                meta[key.strip()] = val.strip()

    # Also capture the markdown body
    body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
    meta["body"] = body
    meta["title"] = task_file.stem
    return meta


def is_complex(meta: dict, threshold: int) -> bool:
    """Determines if a task warrants plan generation."""
    title = meta.get("title", "").upper()
    if any(marker in title for marker in COMPLEXITY_MARKERS):
        return True

    body = meta.get("body", "")
    # Count action verbs as a rough complexity proxy
    action_verbs = ["reply", "send", "review", "update", "contact", "schedule",
                    "create", "draft", "coordinate", "follow up", "approve", "submit"]
    hit_count = sum(1 for v in action_verbs if v in body.lower())
    return hit_count >= threshold


def generate_plan(task_meta: dict, model: str = "claude-sonnet-4-6") -> str:
    """Calls Claude API to generate a Plan.md for the task."""
    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

    user_message = f"""Task Title: {task_meta.get('title', 'Unknown')}
Priority: {task_meta.get('priority', 'MEDIUM')}
Source: {task_meta.get('source', 'unknown')}
Sender: {task_meta.get('sender', 'unknown')}

Task Details:
{task_meta.get('body', '')}

Please generate a detailed Plan.md for completing this task."""

    message = client.messages.create(
        model=model,
        max_tokens=1500,
        system=PLAN_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}]
    )

    return message.content[0].text


def build_plan_file(task_meta: dict, plan_content: str) -> str:
    created = datetime.now(timezone.utc).isoformat()
    return f"""---
plan_for: {task_meta.get('title', 'Unknown')}
source_id: {task_meta.get('id', '')}
priority: {task_meta.get('priority', 'MEDIUM')}
generated_by: plan_generator
created: {created}
status: pending_approval
tags: [plan, {task_meta.get('priority', 'medium').lower()}]
---

# Plan: {task_meta.get('title', 'Unknown')}

> **Generated:** {created}
> **Source Item:** `{task_meta.get('title', '')}`
> **Priority:** {task_meta.get('priority', 'MEDIUM')}

---

{plan_content}

---

## Approval

- [ ] Human has reviewed this plan
- [ ] Steps marked ⚠️ APPROVAL REQUIRED have been acknowledged
- [ ] Plan approved to execute

**To approve:** Add `approved: true` to the frontmatter and save.
"""


def append_audit(audit_log: Path, task_title: str, plan_file: Path):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: plan_generated\n"
        f"  Task: {task_title}\n"
        f"  Plan: {plan_file.name}\n"
        f"  Result: plan saved, awaiting human approval\n"
        f"  Human approval required: yes\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


def process_needs_action(settings: dict) -> int:
    """Scans /Needs_Action for complex items and generates plans for them."""
    needs_action_path = Path(settings["vault"]["needs_action"])
    pending_approval_path = Path(settings["vault"]["pending_approval"])
    audit_log = Path(settings["vault"]["audit_log"])
    model = settings.get("planning", {}).get("model", "claude-sonnet-4-6")
    threshold = settings.get("planning", {}).get("complexity_threshold", COMPLEXITY_THRESHOLD)
    prefix = settings.get("planning", {}).get("plan_file_prefix", "Plan_")

    pending_approval_path.mkdir(parents=True, exist_ok=True)
    generated = 0

    for task_file in needs_action_path.glob("*.md"):
        # Skip files that already have a plan
        plan_marker_file = pending_approval_path / f"{prefix}{task_file.stem}.md"
        if plan_marker_file.exists():
            log.debug("Plan already exists for %s — skipping", task_file.name)
            continue

        meta = extract_task_metadata(task_file)
        if not is_complex(meta, threshold):
            continue

        log.info("Generating plan for: %s", task_file.name)
        try:
            plan_content = generate_plan(meta, model)
        except Exception as e:
            log.error("Plan generation failed for %s: %s", task_file.name, e)
            continue

        plan_file_content = build_plan_file(meta, plan_content)
        plan_file_path = pending_approval_path / f"{prefix}{task_file.stem}.md"
        plan_file_path.write_text(plan_file_content, encoding="utf-8")

        # Tag source item
        try:
            original = task_file.read_text(encoding="utf-8")
            task_file.write_text(
                original + f"\n\n---\n_Plan generated → [{plan_file_path.name}]({plan_file_path})_\n",
                encoding="utf-8"
            )
        except OSError:
            pass

        append_audit(audit_log, meta["title"], plan_file_path)
        log.info("Plan saved: %s", plan_file_path.name)
        generated += 1

    return generated


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Plan Generator — Silver Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--file", help="Generate plan for a specific task file (path)")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())

    if args.file:
        task_file = Path(args.file)
        meta = extract_task_metadata(task_file)
        plan = generate_plan(meta)
        plan_content = build_plan_file(meta, plan)
        out = Path(settings["vault"]["pending_approval"]) / f"Plan_{task_file.stem}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(plan_content, encoding="utf-8")
        print(f"Plan saved: {out}")
    else:
        count = process_needs_action(settings)
        print(f"Done. {count} plan(s) generated.")
