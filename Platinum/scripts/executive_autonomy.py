"""
executive_autonomy.py — Strategic decision layer above guardrails.
Uses Claude claude-sonnet-4-6 to make high-level business decisions.
Stores pre-approved patterns in /Memory/executive_decisions.md
"""
import os
import re
import json
import argparse
from pathlib import Path
from datetime import datetime
from typing import Optional

try:
    import anthropic
    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False


EXECUTIVE_DECISIONS_FILE = "executive_decisions.md"
STRATEGY_FILE = "strategy_priorities.md"


def load_settings(settings_path: str) -> dict:
    with open(settings_path) as f:
        return json.load(f)


def make_strategic_decision(context: dict, settings: dict) -> dict:
    """
    Call Claude claude-sonnet-4-6 with full business context for strategic decisions.
    Returns {decision, reasoning, confidence, action_required}
    """
    if not ANTHROPIC_AVAILABLE:
        return {
            "decision": "defer",
            "reasoning": "Anthropic library not available",
            "confidence": 0.0,
            "action_required": "install anthropic"
        }

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return {
            "decision": "defer",
            "reasoning": "ANTHROPIC_API_KEY not set",
            "confidence": 0.0,
            "action_required": "set API key"
        }

    client = anthropic.Anthropic(api_key=api_key)

    # Load memory context
    memory_dir = Path(settings.get("vault_folders", {}).get("memory", "vault/Memory"))
    strategy_content = ""
    strategy_file = memory_dir / STRATEGY_FILE
    if strategy_file.exists():
        strategy_content = strategy_file.read_text(encoding="utf-8")

    exec_decisions = memory_dir / EXECUTIVE_DECISIONS_FILE
    past_decisions = ""
    if exec_decisions.exists():
        past_decisions = exec_decisions.read_text(encoding="utf-8")[-3000:]  # last 3000 chars

    prompt = f"""You are the executive decision engine for a Platinum tier Digital FTE (AI Chief of Staff).

Current business context:
{json.dumps(context, indent=2)}

Current strategy priorities:
{strategy_content or "No strategy file found."}

Recent executive decisions (last 3000 chars):
{past_decisions or "No previous decisions."}

Make a strategic business decision about the situation described in the context.
Respond with ONLY valid JSON in this exact format:
{{
  "decision": "approve|reject|defer|escalate|pre_approve_pattern",
  "reasoning": "one-sentence explanation",
  "confidence": 0.0-1.0,
  "action_required": "description of next action or null",
  "pattern_to_pre_approve": "regex pattern if decision is pre_approve_pattern, else null"
}}"""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}]
        )
        raw = response.content[0].text.strip()
        # Extract JSON
        json_match = re.search(r'\{.*\}', raw, re.DOTALL)
        if json_match:
            result = json.loads(json_match.group())
        else:
            result = json.loads(raw)

        # Log decision
        _log_decision(context, result, settings)
        return result
    except Exception as e:
        return {
            "decision": "defer",
            "reasoning": f"API error: {e}",
            "confidence": 0.0,
            "action_required": "retry or escalate to human"
        }


def pre_approve_pattern(pattern: str, reason: str, settings: dict):
    """Store an approved pattern in /Memory/executive_decisions.md"""
    memory_dir = Path(settings.get("vault_folders", {}).get("memory", "vault/Memory"))
    memory_dir.mkdir(parents=True, exist_ok=True)
    decisions_file = memory_dir / EXECUTIVE_DECISIONS_FILE

    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] DECISION: pre_approve_pattern\n"
        f"  Pattern: {pattern}\n"
        f"  Reason: {reason}\n"
        f"  Approved_by: executive_autonomy\n"
    )

    with open(decisions_file, "a") as f:
        f.write(entry)

    print(f"[EXEC] Pre-approved pattern: {pattern}")


def check_pre_approved(task: dict, settings: dict) -> tuple[bool, str]:
    """
    Check if a task matches any pre-approved pattern.
    Returns (is_approved, matching_pattern)
    """
    memory_dir = Path(settings.get("vault_folders", {}).get("memory", "vault/Memory"))
    decisions_file = memory_dir / EXECUTIVE_DECISIONS_FILE

    if not decisions_file.exists():
        return False, ""

    content = decisions_file.read_text(encoding="utf-8")
    task_str = json.dumps(task).lower()

    # Extract pre-approved patterns
    for line in content.splitlines():
        if "Pattern:" in line:
            pattern = line.split("Pattern:", 1)[1].strip()
            try:
                if re.search(pattern, task_str, re.IGNORECASE):
                    return True, pattern
            except re.error:
                pass  # Skip invalid patterns

    return False, ""


def weekly_strategy_review(ceo_briefing_content: str, settings: dict) -> str:
    """
    Review CEO briefing and update strategy priorities.
    Returns summary of updates.
    """
    if not ANTHROPIC_AVAILABLE:
        return "Strategy review unavailable: anthropic library not installed"

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return "Strategy review unavailable: no API key"

    client = anthropic.Anthropic(api_key=api_key)

    memory_dir = Path(settings.get("vault_folders", {}).get("memory", "vault/Memory"))
    memory_dir.mkdir(parents=True, exist_ok=True)

    prompt = f"""Based on this weekly CEO briefing, extract and update the top 5 strategic priorities for the Digital FTE to focus on.

CEO Briefing:
{ceo_briefing_content[:5000]}

Respond with a markdown list of exactly 5 priorities, formatted as:
## Strategic Priorities — Week of {datetime.now().strftime('%Y-%m-%d')}

1. **Priority Name**: Brief description
2. **Priority Name**: Brief description
... etc.

Focus on actionable business priorities the AI Chief of Staff should optimize for."""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=600,
            messages=[{"role": "user", "content": prompt}]
        )
        strategy = response.content[0].text.strip()

        strategy_file = memory_dir / STRATEGY_FILE
        strategy_file.write_text(strategy, encoding="utf-8")
        print(f"[EXEC] Strategy priorities updated: {strategy_file}")
        return strategy
    except Exception as e:
        return f"Strategy review failed: {e}"


def _log_decision(context: dict, decision: dict, settings: dict):
    """Log decision to audit log."""
    audit_log = settings.get("audit_log", "vault/audit_log.md")
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] DECISION: strategic\n"
        f"  Context_type: {context.get('type', 'unknown')}\n"
        f"  Decision: {decision.get('decision', 'unknown')}\n"
        f"  Reasoning: {decision.get('reasoning', '')}\n"
        f"  Confidence: {decision.get('confidence', 0)}\n"
        f"  Human_approval_required: {'yes' if decision.get('decision') == 'escalate' else 'no'}\n"
    )
    try:
        with open(audit_log, "a") as f:
            f.write(entry)
    except Exception:
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Executive autonomy — strategic decisions")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--decide", metavar="JSON", help="JSON context for decision")
    parser.add_argument("--pre-approve", metavar="PATTERN", help="Pre-approve a pattern")
    parser.add_argument("--reason", default="Manually pre-approved", help="Reason for pre-approval")
    parser.add_argument("--check", metavar="JSON", help="Check if task is pre-approved")
    args = parser.parse_args()

    settings = load_settings(args.settings)

    if args.decide:
        context = json.loads(args.decide)
        result = make_strategic_decision(context, settings)
        print(json.dumps(result, indent=2))
    elif args.pre_approve:
        pre_approve_pattern(args.pre_approve, args.reason, settings)
    elif args.check:
        task = json.loads(args.check)
        approved, pattern = check_pre_approved(task, settings)
        print(f"Pre-approved: {approved}, Pattern: {pattern}")
