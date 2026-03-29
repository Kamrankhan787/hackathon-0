"""
cloud_orchestrator.py — Platinum orchestrator with cloud/local routing.
Extends Gold orchestrator: classify -> delegate to cloud or local agent.
"""
import os
import json
import argparse
import subprocess
from pathlib import Path
from datetime import datetime
from typing import Optional

try:
    import anthropic
    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False


TASK_DOMAINS = {
    "EMAIL": ["email", "reply", "inbox", "gmail", "message"],
    "SOCIAL": ["twitter", "facebook", "instagram", "linkedin", "social", "post", "comment"],
    "FINANCE": ["invoice", "payment", "expense", "odoo", "financial", "revenue", "cost"],
    "PAYMENTS": ["stripe", "charge", "payment_link", "bank_transfer", "wire"],
    "CRM": ["contact", "customer", "client", "deal", "pipeline", "crm"],
    "CALENDAR": ["meeting", "schedule", "calendar", "appointment", "event"],
    "PROJECT": ["project", "task", "milestone", "deadline", "sprint"],
    "WHATSAPP": ["whatsapp", "wa", "whats app"],
    "AUDIT": ["audit", "report", "briefing", "weekly", "summary"],
}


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
    """Update or add YAML frontmatter fields."""
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end != -1:
            existing = content[3:end].strip()
            new_fields = "\n".join(f"{k}: {v}" for k, v in updates.items())
            return f"---\n{existing}\n{new_fields}\n---{content[end+4:]}"
    new_fm = "\n".join(f"{k}: {v}" for k, v in updates.items())
    return f"---\n{new_fm}\n---\n\n{content}"


def classify_domain(content: str) -> str:
    """Classify task domain from content."""
    content_lower = content.lower()
    for domain, keywords in TASK_DOMAINS.items():
        for keyword in keywords:
            if keyword in content_lower:
                return domain
    return "EMAIL"  # default


def classify_with_claude(content: str, api_key: str) -> str:
    """Use Claude to classify task domain."""
    client = anthropic.Anthropic(api_key=api_key)
    domains = list(TASK_DOMAINS.keys())
    prompt = f"""Classify this task into exactly one domain: {', '.join(domains)}

Task content:
{content[:1000]}

Respond with ONLY the domain name, nothing else."""

    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=20,
            messages=[{"role": "user", "content": prompt}]
        )
        domain = response.content[0].text.strip().upper()
        return domain if domain in domains else classify_domain(content)
    except Exception:
        return classify_domain(content)


def route_task(task_path: str, settings: dict) -> tuple[str, str, str]:
    """
    Classify task domain, determine agent, route to appropriate folder.
    Returns (domain, agent, new_path)
    """
    task_path = Path(task_path)
    content = task_path.read_text(encoding='utf-8')
    fm = parse_frontmatter(content)

    # Domain classification
    domain = fm.get('domain', classify_domain(content)).upper()

    # Import delegator for agent classification
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).parent))
        from cloud_local_delegator import classify_agent
        task_dict = {
            'task_type': fm.get('task_type', domain.lower()),
            'domain': domain.lower(),
            'action': fm.get('action', ''),
        }
        agent = classify_agent(task_dict)
    except ImportError:
        # Fallback classification
        local_domains = {'PAYMENTS', 'WHATSAPP'}
        agent = 'local' if domain in local_domains else 'cloud'

    vault = Path(settings.get('vault_path', 'vault'))
    domain_lower = domain.lower()

    # Determine destination based on agent
    if agent == 'local':
        # Local tasks go to Pending_Approval for human review
        pending_domains = settings.get('vault_folders', {}).get('pending_approval', {})
        dest_dir = Path(pending_domains.get(domain_lower, f'vault/Pending_Approval/{domain_lower}'))
    else:
        # Cloud tasks go to Needs_Action for cloud processing
        na_folders = settings.get('vault_folders', {}).get('needs_action', {})
        dest_dir = Path(na_folders.get(domain_lower, f'vault/Needs_Action/{domain_lower}'))

    dest_dir.mkdir(parents=True, exist_ok=True)

    # Update frontmatter with routing info
    ts = datetime.now().isoformat()
    updated_content = write_frontmatter(content, {
        'domain': domain_lower,
        'target_agent': agent,
        'routed_at': ts,
        'routed_by': 'cloud_orchestrator',
    })
    task_path.write_text(updated_content, encoding='utf-8')

    # Move task
    dest = dest_dir / task_path.name
    try:
        task_path.rename(dest)
        _log_routing(domain, agent, str(task_path), str(dest), settings)
        return domain, agent, str(dest)
    except OSError as e:
        print(f"[ORCH] Route error: {e}")
        return domain, agent, str(task_path)


def process_inbox(settings: dict) -> list[tuple]:
    """Process all items in all Inbox subfolders. Returns list of (domain, agent, path)."""
    vault = Path(settings.get('vault_path', 'vault'))
    inbox_folders = settings.get('vault_folders', {}).get('inbox', {})
    results = []

    for domain, folder_path in inbox_folders.items():
        folder = Path(folder_path)
        if not folder.exists():
            continue
        for task_file in folder.glob("*.md"):
            try:
                d, a, p = route_task(str(task_file), settings)
                results.append((d, a, p))
                print(f"[ORCH] Routed {task_file.name} -> {a}:{d} -> {p}")
            except Exception as e:
                print(f"[ORCH] Error routing {task_file}: {e}")

    return results


def _log_routing(domain: str, agent: str, original: str, dest: str, settings: dict):
    log_path = settings.get('orchestrator_log', 'vault/orchestrator_log.md')
    ts = datetime.now().isoformat()
    entry = (
        f"\n[{ts}] ACTION: task_routed\n"
        f"  Domain: {domain}\n"
        f"  Target_agent: {agent}\n"
        f"  Original: {original}\n"
        f"  Destination: {dest}\n"
        f"  Human_approval_required: no\n"
    )
    try:
        with open(log_path, 'a') as f:
            f.write(entry)
    except Exception:
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cloud Orchestrator")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--process", action="store_true", help="Process all inbox items")
    parser.add_argument("--route", metavar="PATH", help="Route a specific task")
    args = parser.parse_args()

    settings = load_settings(args.settings)

    if args.process:
        results = process_inbox(settings)
        print(f"Routed {len(results)} tasks")
    elif args.route:
        d, a, p = route_task(args.route, settings)
        print(f"Domain: {d}, Agent: {a}, Path: {p}")
