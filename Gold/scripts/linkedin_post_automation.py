"""
LinkedIn Post Automation — Gold Tier Digital FTE
Monitors /Pending_Approval for LinkedIn post drafts and publishes them.

Autonomous mode (auto_post_enabled: true in settings):
  Posts ALL drafts with action_type=social_post + platform=linkedin
  without waiting for approved: true.

Manual-approval mode (auto_post_enabled: false):
  Only posts drafts where approved: true is set in frontmatter.

Poll loop (every 60 seconds):
  1. Scan vault/Pending_Approval for *.md files
  2. Filter by action_type: social_post, platform: linkedin
  3. Post via LinkedIn API (oauth token from LINKEDIN_ACCESS_TOKEN)
  4. Move published drafts to vault/Done/
  5. Log all actions to vault/audit_log.md

Usage:
  python linkedin_post_automation.py --settings config/settings.json
  python linkedin_post_automation.py --once   # single pass then exit
"""

import json
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

_HERE = Path(__file__).resolve().parent.parent


# ── Frontmatter helpers ───────────────────────────────────────────────────────

def parse_frontmatter(content: str) -> dict:
    """Extract YAML-like frontmatter from a markdown file."""
    match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
    if not match:
        return {}
    meta = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
    return meta


def extract_post_body(content: str) -> str:
    """Extract the post content from between frontmatter and the separator."""
    body = re.sub(r"^---\n.*?\n---\n", "", content, flags=re.DOTALL).strip()
    body = re.sub(r"^##\s+LinkedIn Post Draft\n+", "", body).strip()
    body = re.split(r"\n---\n", body)[0].strip()
    body = re.sub(r"\n\n\*\*Tags:\*\*.*$", "", body, flags=re.DOTALL).strip()
    return body


# ── Audit logging ─────────────────────────────────────────────────────────────

def log_audit(audit_log: Path, action: str, details: dict):
    now = datetime.now(timezone.utc).isoformat()
    lines = [f"\n[{now}] ACTION: {action}"]
    for k, v in details.items():
        lines.append(f"  {k}: {v}")
    lines.append("  Human approval required: no")
    entry = "\n".join(lines) + "\n"
    try:
        with open(audit_log, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception as e:
        log.warning("Could not write audit log: %s", e)


# ── Core processing ───────────────────────────────────────────────────────────

def process_approved_posts(settings: dict) -> int:
    """Scan Pending_Approval and post LinkedIn drafts. Returns count posted."""
    vault = settings["vault"]
    pending_path = Path(vault["pending_approval"])
    done_path = Path(vault["done"])
    audit_log = Path(vault["audit_log"])

    auto_post_enabled = settings.get("channels", {}).get("linkedin", {}).get("auto_post_enabled", False)

    if not pending_path.exists():
        return 0

    done_path.mkdir(parents=True, exist_ok=True)
    posted = 0

    for draft_file in list(pending_path.glob("*.md")):
        try:
            content = draft_file.read_text(encoding="utf-8")
        except Exception as e:
            log.warning("Could not read %s: %s", draft_file.name, e)
            continue

        meta = parse_frontmatter(content)

        if meta.get("action_type") != "social_post":
            continue
        if meta.get("platform") != "linkedin":
            continue

        if not auto_post_enabled:
            if meta.get("approved", "false").lower() != "true":
                continue

        post_body = extract_post_body(content)
        if not post_body:
            log.warning("Draft %s has empty post body — skipping", draft_file.name)
            continue

        mode = "autonomous" if auto_post_enabled else "approved"
        log.info("Publishing LinkedIn post [%s] from draft: %s", mode, draft_file.name)

        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mcp_servers"))
            from linkedin_server import post_linkedin_update
            result = post_linkedin_update(post_body)
        except ImportError as e:
            log.error("Could not import linkedin_server: %s", e)
            result = {"success": False, "error": str(e)}

        if result.get("success"):
            destination = done_path / f"Published_{draft_file.name}"
            published_note = (
                f"\n\n---\n\n**Published:** {result.get('posted_at', datetime.now(timezone.utc).isoformat())}\n"
                f"**Status:** posted\n"
                f"**Post ID:** {result.get('post_id', 'unknown')}\n"
            )
            try:
                destination.write_text(content + published_note, encoding="utf-8")
                draft_file.unlink()
            except Exception as e:
                log.error("Could not move published draft: %s", e)

            log_audit(audit_log, "LINKEDIN_POST_PUBLISHED", {
                "Draft": draft_file.name,
                "Preview": post_body[:80],
                "Post ID": result.get("post_id", "unknown"),
                "Posted at": result.get("posted_at", "unknown"),
                "Mode": mode
            })
            log.info("LinkedIn post published (mode=%s) → Done/", mode)
            posted += 1

        else:
            error = result.get("error", "unknown error")
            log.error("Failed to publish LinkedIn post %s: %s", draft_file.name, error)
            log_audit(audit_log, "LINKEDIN_POST_FAILED", {
                "Draft": draft_file.name,
                "Error": error[:200],
                "Action": "Draft left in Pending_Approval for retry"
            })

    return posted


# ── Main loop ─────────────────────────────────────────────────────────────────

def run(settings: dict, once: bool = False):
    interval = settings.get("channels", {}).get("linkedin", {}).get(
        "auto_post_interval_seconds", 60
    )
    auto_post_enabled = settings.get("channels", {}).get("linkedin", {}).get("auto_post_enabled", False)
    log.info("LinkedIn Post Automation started (mode=%s, interval=%ds)",
             "autonomous" if auto_post_enabled else "manual-approval", interval)

    while True:
        try:
            count = process_approved_posts(settings)
            if count:
                log.info("Posted %d LinkedIn draft(s) this cycle", count)
            else:
                log.debug("No LinkedIn drafts ready to post")
        except Exception as e:
            log.error("Error in post automation cycle: %s", e)

        if once:
            break
        time.sleep(interval)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
    )

    parser = argparse.ArgumentParser(description="LinkedIn Post Automation — Gold Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())
    run(settings, once=args.once)
