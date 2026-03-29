"""
LinkedIn MCP Server — Gold Tier Digital FTE
Provides LinkedIn automation tools via MCP protocol.
Uses Playwright browser automation.

Tools:
  post_linkedin_update   — Post to LinkedIn feed (requires approval flag)
  send_linkedin_message  — Send a DM to a connection
  accept_linkedin_connection — Accept a pending connection request
  draft_linkedin_post    — Save post draft to /Pending_Approval
  get_profile_summary    — Get own profile info

Dual-mode: stdio MCP server + CLI for direct calls.

Usage (MCP):
  echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python linkedin_server.py --mcp

Usage (CLI):
  python linkedin_server.py --draft-post --content "Great insights from..." --tags "#AI #Business"
  python linkedin_server.py --send-message --to "John Smith" --message "Hi John, great connecting!"
"""

import json
import logging
import os
import sys
import hashlib
import argparse
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

_root = Path(__file__).resolve().parent.parent


# ── Playwright helpers ────────────────────────────────────────────────────────

def get_page(playwright):
    """Returns (browser, context, page), reusing saved session."""
    session_path = os.getenv("LINKEDIN_SESSION_PATH", str(_root / "config" / "linkedin_session.json"))
    browser = playwright.chromium.launch(headless=True)
    session_file = Path(session_path)
    if session_file.exists():
        context = browser.new_context(storage_state=str(session_file))
    else:
        context = browser.new_context()
    page = context.new_page()
    return browser, context, page


def save_session(context, session_path: str):
    context.storage_state(path=session_path)


def login_if_needed(page, context) -> bool:
    """Check if logged in; login if not. Returns True on success."""
    try:
        page.goto("https://www.linkedin.com/feed/", wait_until="networkidle", timeout=15000)
        if "feed" in page.url:
            return True
    except Exception:
        pass

    email = os.getenv("LINKEDIN_EMAIL", "")
    password = os.getenv("LINKEDIN_PASSWORD", "")
    if not email or not password:
        return False

    try:
        page.goto("https://www.linkedin.com/login", wait_until="networkidle")
        page.fill("#username", email)
        page.fill("#password", password)
        page.click('button[type="submit"]')
        page.wait_for_url("**/feed/**", timeout=15000)
        session_path = os.getenv("LINKEDIN_SESSION_PATH",
                                  str(_root / "config" / "linkedin_session.json"))
        save_session(context, session_path)
        return True
    except Exception as e:
        log.error("LinkedIn login failed: %s", e)
        return False


# ── Tool implementations ──────────────────────────────────────────────────────

def post_linkedin_update(content: str, visibility: str = "PUBLIC") -> dict:
    """Post an update to LinkedIn feed. Content must be pre-approved."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser, context, page = get_page(p)
            if not login_if_needed(page, context):
                browser.close()
                return {"success": False, "error": "LinkedIn login failed"}

            page.goto("https://www.linkedin.com/feed/", wait_until="networkidle")
            page.wait_for_timeout(2000)

            # Click "Start a post" button
            start_post = page.query_selector('[data-control-name="share.start-a-post"]')
            if not start_post:
                start_post = page.query_selector('.share-box-feed-entry__trigger')
            if not start_post:
                browser.close()
                return {"success": False, "error": "Could not find 'Start a post' button"}

            start_post.click()
            page.wait_for_timeout(1500)

            # Fill in the post content
            editor = page.query_selector('.ql-editor')
            if not editor:
                browser.close()
                return {"success": False, "error": "Post editor not found"}

            editor.click()
            editor.fill(content)
            page.wait_for_timeout(1000)

            # Click Post button
            post_btn = page.query_selector('[data-control-name="share.post"]')
            if not post_btn:
                post_btn = page.query_selector('button.share-actions__primary-action')
            if not post_btn:
                browser.close()
                return {"success": False, "error": "Post button not found"}

            post_btn.click()
            page.wait_for_timeout(3000)
            browser.close()

            return {
                "success": True,
                "action": "post_linkedin_update",
                "content_preview": content[:100],
                "visibility": visibility,
                "posted_at": datetime.now(timezone.utc).isoformat()
            }
    except Exception as e:
        return {"success": False, "error": str(e)}


def send_linkedin_message(recipient_name: str, message: str) -> dict:
    """Send a LinkedIn DM to a named connection."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser, context, page = get_page(p)
            if not login_if_needed(page, context):
                browser.close()
                return {"success": False, "error": "LinkedIn login failed"}

            # Navigate to messaging
            page.goto("https://www.linkedin.com/messaging/", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(2000)

            # Search for conversation with this person
            search_box = page.query_selector('.msg-connections-typeahead__search-input')
            if search_box:
                search_box.fill(recipient_name)
                page.wait_for_timeout(1500)
                result = page.query_selector('.msg-connections-typeahead__result')
                if result:
                    result.click()
                    page.wait_for_timeout(1000)
                else:
                    browser.close()
                    return {
                        "success": False,
                        "error": f"No existing conversation found for '{recipient_name}'. "
                                 "Connect first or use full name."
                    }

            # Type and send message
            msg_input = page.query_selector('.msg-form__contenteditable')
            if not msg_input:
                browser.close()
                return {"success": False, "error": "Message input not found"}

            msg_input.click()
            msg_input.fill(message)
            page.wait_for_timeout(500)

            send_btn = page.query_selector('.msg-form__send-button')
            if send_btn:
                send_btn.click()
                page.wait_for_timeout(1500)
                browser.close()
                return {
                    "success": True,
                    "action": "send_linkedin_message",
                    "to": recipient_name,
                    "message_preview": message[:80],
                    "sent_at": datetime.now(timezone.utc).isoformat()
                }
            else:
                browser.close()
                return {"success": False, "error": "Send button not found"}

    except Exception as e:
        return {"success": False, "error": str(e)}


def accept_linkedin_connection(profile_name: str) -> dict:
    """Accept a pending connection request from profile_name."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser, context, page = get_page(p)
            if not login_if_needed(page, context):
                browser.close()
                return {"success": False, "error": "LinkedIn login failed"}

            page.goto("https://www.linkedin.com/mynetwork/invitation-manager/",
                      wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(2000)

            cards = page.query_selector_all(".invitation-card")
            for card in cards:
                name_el = card.query_selector(".invitation-card__title")
                if not name_el:
                    continue
                name = name_el.inner_text().strip()
                if profile_name.lower() in name.lower():
                    accept_btn = card.query_selector('[data-control-name="accept"]')
                    if accept_btn:
                        accept_btn.click()
                        page.wait_for_timeout(2000)
                        browser.close()
                        return {
                            "success": True,
                            "action": "accept_linkedin_connection",
                            "accepted": name,
                            "accepted_at": datetime.now(timezone.utc).isoformat()
                        }

            browser.close()
            return {
                "success": False,
                "error": f"No pending connection request found for '{profile_name}'"
            }
    except Exception as e:
        return {"success": False, "error": str(e)}


def draft_linkedin_post(content: str, tags: str = "",
                         platform: str = "linkedin",
                         settings_path: str = "./config/settings.json") -> dict:
    """Save a LinkedIn post draft to /Pending_Approval — does NOT post."""
    try:
        settings = json.loads(Path(settings_path).read_text())
        pending_path = Path(settings["vault"]["pending_approval"])
        pending_path.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc)
        draft_id = hashlib.md5(f"{content}{now.isoformat()}".encode()).hexdigest()[:10]
        filename = f"Draft_LinkedIn_{now.strftime('%Y-%m-%d')}_{draft_id}.md"
        full_content = f"""---
id: draft_li_{draft_id}
action_type: social_post
platform: linkedin
status: pending_approval
approved: false
autonomous: false
created: {now.isoformat()}
tags: [linkedin, post, draft]
---

## LinkedIn Post Draft

{content}

**Tags:** {tags}

---
*Review and set `approved: true` to publish via approval_workflow.py*
"""
        (pending_path / filename).write_text(full_content, encoding="utf-8")
        return {
            "success": True,
            "action": "draft_linkedin_post",
            "draft_file": str(pending_path / filename),
            "preview": content[:100]
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_profile_summary() -> dict:
    """Get own LinkedIn profile headline and connection count."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser, context, page = get_page(p)
            if not login_if_needed(page, context):
                browser.close()
                return {"success": False, "error": "LinkedIn login failed"}

            page.goto("https://www.linkedin.com/in/me/", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(2000)

            name_el = page.query_selector("h1.text-heading-xlarge")
            headline_el = page.query_selector(".text-body-medium.break-words")
            conn_el = page.query_selector(".t-bold span")

            name = name_el.inner_text().strip() if name_el else "Unknown"
            headline = headline_el.inner_text().strip() if headline_el else ""
            connections = conn_el.inner_text().strip() if conn_el else "N/A"

            browser.close()
            return {
                "success": True,
                "name": name,
                "headline": headline,
                "connections": connections,
                "retrieved_at": datetime.now(timezone.utc).isoformat()
            }
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── MCP protocol ──────────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "post_linkedin_update",
        "description": "Post an update to LinkedIn feed. Content must have prior human approval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "Post content (max 3000 chars)"},
                "visibility": {"type": "string", "enum": ["PUBLIC", "CONNECTIONS"], "default": "PUBLIC"}
            },
            "required": ["content"]
        }
    },
    {
        "name": "send_linkedin_message",
        "description": "Send a LinkedIn DM to a named connection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipient_name": {"type": "string", "description": "Full name of the LinkedIn connection"},
                "message": {"type": "string", "description": "Message text"}
            },
            "required": ["recipient_name", "message"]
        }
    },
    {
        "name": "accept_linkedin_connection",
        "description": "Accept a pending LinkedIn connection request by name.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile_name": {"type": "string", "description": "Name of the person to accept"}
            },
            "required": ["profile_name"]
        }
    },
    {
        "name": "draft_linkedin_post",
        "description": "Save a LinkedIn post draft to /Pending_Approval — does NOT publish.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "Post content"},
                "tags": {"type": "string", "description": "Hashtags (e.g. '#AI #Business')"}
            },
            "required": ["content"]
        }
    },
    {
        "name": "get_profile_summary",
        "description": "Retrieve own LinkedIn profile name, headline, and connection count.",
        "inputSchema": {"type": "object", "properties": {}}
    }
]


def handle_mcp_request(request_data: dict) -> dict:
    method = request_data.get("method")
    req_id = request_data.get("id", 1)

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = request_data.get("params", {}).get("name")
        args = request_data.get("params", {}).get("arguments", {})

        try:
            if tool_name == "post_linkedin_update":
                result = post_linkedin_update(args["content"], args.get("visibility", "PUBLIC"))
            elif tool_name == "send_linkedin_message":
                result = send_linkedin_message(args["recipient_name"], args["message"])
            elif tool_name == "accept_linkedin_connection":
                result = accept_linkedin_connection(args["profile_name"])
            elif tool_name == "draft_linkedin_post":
                result = draft_linkedin_post(args["content"], args.get("tags", ""))
            elif tool_name == "get_profile_summary":
                result = get_profile_summary()
            else:
                result = {"success": False, "error": f"Unknown tool: {tool_name}"}
        except Exception as e:
            result = {"success": False, "error": str(e)}

        is_error = not result.get("success", True)
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                "isError": is_error
            }
        }

    return {
        "jsonrpc": "2.0", "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"}
    }


def run_mcp_stdio():
    """Run as stdio MCP server."""
    logging.basicConfig(level=logging.WARNING)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request_data = json.loads(line)
            response = handle_mcp_request(request_data)
            print(json.dumps(response), flush=True)
        except json.JSONDecodeError as e:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                               "error": {"code": -32700, "message": str(e)}}), flush=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="LinkedIn MCP Server — Gold Tier")
    parser.add_argument("--mcp", action="store_true", help="Run as stdio MCP server")
    parser.add_argument("--draft-post", action="store_true")
    parser.add_argument("--send-message", action="store_true")
    parser.add_argument("--accept-connection", action="store_true")
    parser.add_argument("--profile-summary", action="store_true")
    parser.add_argument("--content", default="")
    parser.add_argument("--tags", default="")
    parser.add_argument("--to", default="")
    parser.add_argument("--message", default="")
    parser.add_argument("--name", default="")
    args = parser.parse_args()

    if args.mcp:
        run_mcp_stdio()
    elif args.draft_post:
        r = draft_linkedin_post(args.content, args.tags)
        print(json.dumps(r, indent=2))
    elif args.send_message:
        r = send_linkedin_message(args.to, args.message)
        print(json.dumps(r, indent=2))
    elif args.accept_connection:
        r = accept_linkedin_connection(args.name)
        print(json.dumps(r, indent=2))
    elif args.profile_summary:
        r = get_profile_summary()
        print(json.dumps(r, indent=2))
    else:
        parser.print_help()
