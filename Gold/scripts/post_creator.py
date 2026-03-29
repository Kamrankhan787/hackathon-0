"""
Post Creator — Gold Tier Digital FTE
───────────────────────────────────────────────────────────────────────────────
User-facing script to create LinkedIn posts and draft emails directly.

The script creates a draft in /Pending_Approval. You then:
  1. Open the file in Obsidian (or any editor)
  2. Review the content
  3. Change `approved: false` → `approved: true`
  4. Save — approval_workflow.py will detect it and execute within 30 seconds

USAGE:
  # Create a LinkedIn post draft
  python scripts/post_creator.py linkedin "Your post content here #AI #Business"

  # Create an email draft
  python scripts/post_creator.py email \\
      --to "john@example.com" \\
      --subject "Following up on our meeting" \\
      --body "Hi John, great chatting yesterday..."

  # Create a LinkedIn message draft
  python scripts/post_creator.py linkedin-message \\
      --to "Jane Smith" \\
      --body "Hi Jane, loved your recent post on AI..."

  # Create a WhatsApp reply draft
  python scripts/post_creator.py whatsapp \\
      --to "+1234567890" \\
      --body "Thanks for reaching out! I'll get back to you shortly."

  # List all pending drafts waiting for approval
  python scripts/post_creator.py list

  # Check approval_workflow status
  python scripts/post_creator.py status
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

_root = Path(__file__).resolve().parent.parent

DEFAULT_SETTINGS = str(_root / "config" / "settings.json")


def load_settings(settings_path: str = DEFAULT_SETTINGS) -> dict:
    return json.loads(Path(settings_path).read_text())


def create_linkedin_post(content: str, tags: str = "", settings_path: str = DEFAULT_SETTINGS) -> dict:
    """Create a LinkedIn post draft in /Pending_Approval."""
    settings = load_settings(settings_path)
    pending_path = Path(settings["vault"]["pending_approval"])
    pending_path.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    draft_id = now.strftime("%Y%m%d_%H%M%S")
    filename = f"Draft_LinkedIn_Post_{draft_id}.md"

    full_content = content
    if tags:
        full_content = f"{content}\n\n{tags}"

    file_content = f"""---
action_type: linkedin_post
platform: linkedin
status: pending_approval
approved: false
autonomous: false
created: {now.isoformat()}
tags: [linkedin, post, draft]
---

## LinkedIn Post Draft

{full_content}

---

## Approval Instructions

Review the post above.

**To POST on LinkedIn:** Change `approved: false` → `approved: true`, then save.
**To EDIT:** Modify the content above before approving.
**To CANCEL:** Delete this file or leave `approved: false`.

The approval_workflow.py will post it within 30 seconds of approval.
"""
    draft_file = pending_path / filename
    draft_file.write_text(file_content, encoding="utf-8")
    return {
        "success": True,
        "type": "linkedin_post",
        "draft_file": str(draft_file),
        "preview": full_content[:100]
    }


def create_email_draft(to: str, subject: str, body: str,
                        settings_path: str = DEFAULT_SETTINGS) -> dict:
    """Create an email draft in /Pending_Approval."""
    settings = load_settings(settings_path)
    pending_path = Path(settings["vault"]["pending_approval"])
    pending_path.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    safe_subject = "".join(c if c.isalnum() or c in "-_" else "_" for c in subject)[:40]
    filename = f"Draft_email_{safe_subject}_{now.strftime('%Y%m%d_%H%M%S')}.md"

    file_content = f"""---
action_type: email_send
to: {to}
subject: {subject}
created: {now.isoformat()}
approved: false
autonomous: false
status: pending_approval
tags: [email, draft, pending_approval]
---

## Email Draft

**To:** {to}
**Subject:** {subject}

---

{body}

---

## Approval Instructions

Review the email above.

**To SEND:** Change `approved: false` → `approved: true`, then save.
**To EDIT:** Modify To/Subject/body above before approving.
**To CANCEL:** Delete this file or leave `approved: false`.

The approval_workflow.py will send it within 30 seconds of approval.
"""
    draft_file = pending_path / filename
    draft_file.write_text(file_content, encoding="utf-8")
    return {
        "success": True,
        "type": "email",
        "draft_file": str(draft_file),
        "to": to,
        "subject": subject
    }


def create_linkedin_message(to_name: str, body: str,
                              settings_path: str = DEFAULT_SETTINGS) -> dict:
    """Create a LinkedIn DM draft in /Pending_Approval."""
    settings = load_settings(settings_path)
    pending_path = Path(settings["vault"]["pending_approval"])
    pending_path.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in to_name)[:30]
    filename = f"Draft_LinkedIn_Message_{safe_name}_{now.strftime('%Y%m%d_%H%M%S')}.md"

    file_content = f"""---
action_type: linkedin_message
recipient: {to_name}
to: {to_name}
created: {now.isoformat()}
approved: false
autonomous: false
status: pending_approval
tags: [linkedin, message, draft]
---

## LinkedIn Message Draft

**To:** {to_name}

---

{body}

---

## Approval Instructions

**To SEND:** Change `approved: false` → `approved: true`, then save.
**To EDIT:** Modify the message above before approving.
**To CANCEL:** Delete this file.

The approval_workflow.py will send the message within 30 seconds of approval.
"""
    draft_file = pending_path / filename
    draft_file.write_text(file_content, encoding="utf-8")
    return {
        "success": True,
        "type": "linkedin_message",
        "draft_file": str(draft_file),
        "to": to_name
    }


def create_whatsapp_draft(to: str, body: str,
                           settings_path: str = DEFAULT_SETTINGS) -> dict:
    """Create a WhatsApp message draft in /Pending_Approval."""
    settings = load_settings(settings_path)
    pending_path = Path(settings["vault"]["pending_approval"])
    pending_path.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    safe_to = to.replace("+", "").replace(" ", "")[:15]
    filename = f"Draft_WhatsApp_{safe_to}_{now.strftime('%Y%m%d_%H%M%S')}.md"

    file_content = f"""---
action_type: send_whatsapp_reply
to: {to}
channel: whatsapp
created: {now.isoformat()}
approved: false
autonomous: false
status: pending_approval
tags: [whatsapp, draft, pending_approval]
---

## WhatsApp Message Draft

**To:** {to}

---

{body}

---

## Approval Instructions

**To SEND:** Change `approved: false` → `approved: true`, then save.
**To EDIT:** Modify the message above before approving.
**To CANCEL:** Delete this file.
"""
    draft_file = pending_path / filename
    draft_file.write_text(file_content, encoding="utf-8")
    return {
        "success": True,
        "type": "whatsapp",
        "draft_file": str(draft_file),
        "to": to
    }


def list_pending(settings_path: str = DEFAULT_SETTINGS):
    """List all drafts waiting for approval."""
    settings = load_settings(settings_path)
    pending_path = Path(settings["vault"]["pending_approval"])

    if not pending_path.exists() or not list(pending_path.glob("*.md")):
        print("No pending drafts. /Pending_Approval is empty.")
        return

    import re
    print(f"\n{'─'*60}")
    print(f"  Pending Approvals ({pending_path})")
    print(f"{'─'*60}")

    for f in sorted(pending_path.glob("*.md")):
        content = f.read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
        meta = {}
        if match:
            for line in match.group(1).splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    meta[k.strip()] = v.strip()

        action = meta.get("action_type", "unknown")
        to = meta.get("to", meta.get("recipient", ""))
        approved = meta.get("approved", "false")
        created = meta.get("created", "")[:16]

        print(f"  {f.name}")
        print(f"    Type: {action}  |  To: {to or '—'}  |  Created: {created}")
        print(f"    Approved: {approved}")
        print()


def show_status(settings_path: str = DEFAULT_SETTINGS):
    """Show system status."""
    settings = load_settings(settings_path)
    vault_path = settings["vault"]

    print(f"\n{'═'*60}")
    print("  Gold Tier Digital FTE — Status")
    print(f"{'═'*60}")

    for label, key in [
        ("Inbox",            "inbox"),
        ("Needs Action",     "needs_action"),
        ("Pending Approval", "pending_approval"),
        ("Done",             "done"),
    ]:
        folder = Path(vault_path[key])
        count = len(list(folder.glob("*.md"))) if folder.exists() else 0
        indicator = "⚠" if count > 0 and key in ("needs_action", "pending_approval") else " "
        print(f"  {indicator} {label:<20} {count:>4} items   ({folder})")

    print(f"\n  To approve a draft: open the file, set approved: true, save.")
    print(f"  approval_workflow.py checks every 30 seconds.")
    print(f"{'═'*60}\n")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Post Creator — Gold Tier Digital FTE",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument("--settings", default=DEFAULT_SETTINGS)

    subparsers = parser.add_subparsers(dest="command")

    # linkedin
    li = subparsers.add_parser("linkedin", help="Create a LinkedIn post draft")
    li.add_argument("content", help="Post content")
    li.add_argument("--tags", default="", help="Hashtags (e.g. '#AI #Business')")

    # email
    em = subparsers.add_parser("email", help="Create an email draft")
    em.add_argument("--to", required=True, help="Recipient email address")
    em.add_argument("--subject", required=True, help="Email subject")
    em.add_argument("--body", required=True, help="Email body text")

    # linkedin-message
    lm = subparsers.add_parser("linkedin-message", help="Create a LinkedIn DM draft")
    lm.add_argument("--to", required=True, help="Recipient full name on LinkedIn")
    lm.add_argument("--body", required=True, help="Message content")

    # whatsapp
    wa = subparsers.add_parser("whatsapp", help="Create a WhatsApp message draft")
    wa.add_argument("--to", required=True, help="Recipient phone number (e.g. +1234567890)")
    wa.add_argument("--body", required=True, help="Message content")

    # list
    subparsers.add_parser("list", help="List all pending approval drafts")

    # status
    subparsers.add_parser("status", help="Show system status")

    args = parser.parse_args()

    if args.command == "linkedin":
        result = create_linkedin_post(args.content, args.tags, args.settings)
        if result["success"]:
            print(f"\n✅ LinkedIn post draft created!")
            print(f"   File: {result['draft_file']}")
            print(f"   Preview: {result['preview'][:80]}...")
            print(f"\n   Open the file → set approved: true → save to post.")
        else:
            print(f"❌ Failed: {result.get('error')}")

    elif args.command == "email":
        result = create_email_draft(args.to, args.subject, args.body, args.settings)
        if result["success"]:
            print(f"\n✅ Email draft created!")
            print(f"   To: {result['to']}")
            print(f"   Subject: {result['subject']}")
            print(f"   File: {result['draft_file']}")
            print(f"\n   Open the file → set approved: true → save to send.")
        else:
            print(f"❌ Failed: {result.get('error')}")

    elif args.command == "linkedin-message":
        result = create_linkedin_message(args.to, args.body, args.settings)
        if result["success"]:
            print(f"\n✅ LinkedIn message draft created!")
            print(f"   To: {result['to']}")
            print(f"   File: {result['draft_file']}")
            print(f"\n   Open the file → set approved: true → save to send.")
        else:
            print(f"❌ Failed: {result.get('error')}")

    elif args.command == "whatsapp":
        result = create_whatsapp_draft(args.to, args.body, args.settings)
        if result["success"]:
            print(f"\n✅ WhatsApp draft created!")
            print(f"   To: {result['to']}")
            print(f"   File: {result['draft_file']}")
            print(f"\n   Open the file → set approved: true → save to send.")
        else:
            print(f"❌ Failed: {result.get('error')}")

    elif args.command == "list":
        list_pending(args.settings)

    elif args.command == "status":
        show_status(args.settings)

    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
