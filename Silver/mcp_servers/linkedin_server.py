"""
LinkedIn MCP Server — Silver Tier Digital FTE
Uses LinkedIn API v2 (official REST API) for all operations.

Required env vars (set in config/.env):
  LINKEDIN_ACCESS_TOKEN  — OAuth 2.0 Bearer token from LinkedIn Developer App
  LINKEDIN_PERSON_URN    — e.g. urn:li:person:XXXXXXXXXX  (your profile URN)
  LINKEDIN_CLIENT_ID     — from developers.linkedin.com → App → Auth
  LINKEDIN_CLIENT_SECRET — from developers.linkedin.com → App → Auth

Tools:
  post_linkedin_update   — Post to LinkedIn feed via UGC Posts API
  send_linkedin_message  — Send a DM (requires Playwright — not in standard API)
  accept_linkedin_connection — Accept connection (requires Playwright — not in standard API)
  draft_linkedin_post    — Save post draft to /Pending_Approval (no API call)
  get_profile_summary    — Fetch own profile name + headline via API

Usage (MCP):
  echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python linkedin_server.py --mcp

Usage (CLI):
  python linkedin_server.py --draft-post --content "Hello LinkedIn!"
  python linkedin_server.py --profile-summary
  python linkedin_server.py --post --content "Approved post text"
"""

import json
import logging
import os
import sys
import hashlib
import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests
from dotenv import load_dotenv

_root = Path(__file__).resolve().parent.parent
load_dotenv(_root / "config" / ".env")

log = logging.getLogger(__name__)

LINKEDIN_API_BASE = "https://api.linkedin.com/v2"


# ── Credential helpers ────────────────────────────────────────────────────────

def _token() -> str:
    t = os.getenv("LINKEDIN_ACCESS_TOKEN", "")
    if not t:
        raise EnvironmentError(
            "LINKEDIN_ACCESS_TOKEN not set. "
            "Get it from developers.linkedin.com → Your App → Auth → OAuth 2.0 tools."
        )
    return t


def _person_urn() -> str:
    urn = os.getenv("LINKEDIN_PERSON_URN", "")
    if not urn:
        raise EnvironmentError(
            "LINKEDIN_PERSON_URN not set. "
            "Format: urn:li:person:XXXXXXXXXX — get it from /v2/me response."
        )
    return urn


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {_token()}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
    }


def _api_get(path: str, params: dict = None) -> dict:
    url = f"{LINKEDIN_API_BASE}{path}"
    resp = requests.get(url, headers=_headers(), params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


def _api_post(path: str, payload: dict) -> requests.Response:
    url = f"{LINKEDIN_API_BASE}{path}"
    resp = requests.post(url, headers=_headers(), json=payload, timeout=15)
    return resp


# ── Tool implementations ──────────────────────────────────────────────────────

def post_linkedin_update(content: str, visibility: str = "PUBLIC") -> dict:
    """Post an update to LinkedIn feed using UGC Posts API (/v2/ugcPosts)."""
    try:
        author = _person_urn()
        vis_value = "PUBLIC" if visibility.upper() == "PUBLIC" else "CONNECTIONS"
        payload = {
            "author": author,
            "lifecycleState": "PUBLISHED",
            "specificContent": {
                "com.linkedin.ugc.ShareContent": {
                    "shareCommentary": {"text": content},
                    "shareMediaCategory": "NONE"
                }
            },
            "visibility": {
                "com.linkedin.ugc.MemberNetworkVisibility": vis_value
            }
        }
        resp = requests.post(
            "https://api.linkedin.com/v2/ugcPosts",
            headers=_headers(),
            json=payload,
            timeout=15
        )
        if resp.status_code in (200, 201):
            data = resp.json()
            post_id = data.get("id", resp.headers.get("x-restli-id", "unknown"))
            return {
                "success": True,
                "action": "post_linkedin_update",
                "post_id": post_id,
                "content_preview": content[:100],
                "visibility": visibility,
                "posted_at": datetime.now(timezone.utc).isoformat()
            }
        else:
            return {
                "success": False,
                "error": f"LinkedIn API error {resp.status_code}: {resp.text}"
            }
    except EnvironmentError as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def send_linkedin_message(recipient_name: str, message: str) -> dict:
    """
    Send a LinkedIn DM.
    NOTE: LinkedIn Messaging API requires LinkedIn Partner Program access.
    Standard API does not support sending DMs.
    This returns a draft saved to /Pending_Approval with instructions.
    """
    try:
        settings_path = _root / "config" / "settings.json"
        settings = json.loads(settings_path.read_text())
        pending_path = Path(settings["vault"]["pending_approval"])
        pending_path.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc)
        draft_id = hashlib.md5(f"{recipient_name}{message}{now.isoformat()}".encode()).hexdigest()[:10]
        filename = f"Draft_LinkedIn_DM_{now.strftime('%Y%m%d_%H%M%S')}_{draft_id}.md"
        content = f"""---
id: draft_li_dm_{draft_id}
action_type: linkedin_dm
platform: linkedin
recipient: {recipient_name}
status: pending_approval
approved: false
created: {now.isoformat()}
tags: [linkedin, dm, draft]
---

## LinkedIn DM Draft — {recipient_name}

**To:** {recipient_name}
**Message:**

{message}

---
*LinkedIn Messaging API requires LinkedIn Partner access.*
*To send: log into LinkedIn and send this message manually, or use the Playwright fallback.*
*Set `approved: true` once sent.*
"""
        (pending_path / filename).write_text(content, encoding="utf-8")
        return {
            "success": True,
            "action": "send_linkedin_message",
            "note": "LinkedIn DM API requires Partner access. Message drafted to /Pending_Approval.",
            "draft_file": str(pending_path / filename),
            "to": recipient_name
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def accept_linkedin_connection(profile_name: str) -> dict:
    """
    Accept a LinkedIn connection request.
    NOTE: Connection management API requires special LinkedIn partner access.
    Returns instructions for manual action.
    """
    return {
        "success": False,
        "error": (
            "LinkedIn Connection API is not available to standard apps. "
            "Please accept the connection request manually at "
            "https://www.linkedin.com/mynetwork/invitation-manager/"
        ),
        "profile_name": profile_name
    }


def draft_linkedin_post(content: str, tags: str = "",
                         settings_path: str = None) -> dict:
    """Save a LinkedIn post draft to /Pending_Approval — does NOT publish."""
    try:
        sp = settings_path or str(_root / "config" / "settings.json")
        settings = json.loads(Path(sp).read_text())
        pending_path = Path(settings["vault"]["pending_approval"])
        pending_path.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc)
        draft_id = hashlib.md5(f"{content}{now.isoformat()}".encode()).hexdigest()[:10]
        filename = f"Draft_LinkedIn_{now.strftime('%Y%m%d_%H%M%S')}_{draft_id}.md"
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
*Review and set `approved: true` to publish.*
*Run: python mcp_servers/linkedin_server.py --post --content "..."*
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
    """
    Fetch own LinkedIn profile via OpenID Connect userinfo endpoint.
    Works with openid + profile scopes (no r_liteprofile needed).
    The 'sub' field IS your LinkedIn member ID → person URN.
    """
    try:
        # Use OpenID Connect userinfo — works with openid + profile scopes
        resp = requests.get(
            "https://api.linkedin.com/v2/userinfo",
            headers={"Authorization": f"Bearer {_token()}"},
            timeout=15
        )
        resp.raise_for_status()
        data = resp.json()

        sub = data.get("sub", "")          # e.g. "782bbtaQ"
        name = data.get("name", "")
        given = data.get("given_name", "")
        family = data.get("family_name", "")
        email = data.get("email", "")
        picture = data.get("picture", "")

        return {
            "success": True,
            "name": name or f"{given} {family}".strip(),
            "email": email,
            "picture": picture,
            # sub is your raw LinkedIn member ID → use as URN
            "person_urn": f"urn:li:person:{sub}",
            "sub": sub,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "note": f"Set LINKEDIN_PERSON_URN=urn:li:person:{sub} in your .env"
        }
    except EnvironmentError as e:
        return {"success": False, "error": str(e)}
    except requests.HTTPError as e:
        return {"success": False, "error": f"LinkedIn API {e.response.status_code}: {e.response.text}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_recent_post_engagement() -> dict:
    """Fetch recent UGC posts and their engagement counts."""
    try:
        urn = _person_urn()
        import urllib.parse
        encoded_urn = urllib.parse.quote(urn, safe="")
        data = _api_get(
            "/ugcPosts",
            params={"q": "authors", "authors": f"List({encoded_urn})", "count": 10}
        )
        posts = data.get("elements", [])
        result = []
        for post in posts:
            post_urn = post.get("id", "")
            text = ""
            try:
                text = post["specificContent"]["com.linkedin.ugc.ShareContent"]["shareCommentary"]["text"]
            except (KeyError, TypeError):
                pass
            created_at = post.get("created", {}).get("time", 0)
            result.append({
                "post_urn": post_urn,
                "text_preview": text[:120],
                "created_ms": created_at,
                "lifecycle_state": post.get("lifecycleState", ""),
            })
        return {"success": True, "posts": result, "count": len(result)}
    except EnvironmentError as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── MCP protocol ──────────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "post_linkedin_update",
        "description": "Post an update to LinkedIn feed via official API. Content must have prior human approval.",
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
        "description": "Draft a LinkedIn DM and save to /Pending_Approval (standard API does not support sending DMs).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipient_name": {"type": "string"},
                "message": {"type": "string"}
            },
            "required": ["recipient_name", "message"]
        }
    },
    {
        "name": "accept_linkedin_connection",
        "description": "Accept a pending LinkedIn connection request (requires manual action — not in standard API).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile_name": {"type": "string"}
            },
            "required": ["profile_name"]
        }
    },
    {
        "name": "draft_linkedin_post",
        "description": "Save a LinkedIn post draft to /Pending_Approval without publishing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "tags": {"type": "string", "description": "Hashtags (e.g. '#AI #Business')"}
            },
            "required": ["content"]
        }
    },
    {
        "name": "get_profile_summary",
        "description": "Retrieve own LinkedIn profile name, headline, and URN via API.",
        "inputSchema": {"type": "object", "properties": {}}
    },
    {
        "name": "get_recent_post_engagement",
        "description": "Fetch recent LinkedIn posts and their engagement metrics.",
        "inputSchema": {"type": "object", "properties": {}}
    }
]


def handle_mcp_request(request_data: dict) -> dict:
    method = request_data.get("method")
    req_id = request_data.get("id", 1)

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "digital-fte-linkedin-silver", "version": "2.0.0"}
            }
        }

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
            elif tool_name == "get_recent_post_engagement":
                result = get_recent_post_engagement()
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

    parser = argparse.ArgumentParser(description="LinkedIn MCP Server — Silver Tier (API v2)")
    parser.add_argument("--mcp", action="store_true", help="Run as stdio MCP server")
    parser.add_argument("--post", action="store_true", help="Post approved content to LinkedIn")
    parser.add_argument("--draft-post", action="store_true", help="Save draft to /Pending_Approval")
    parser.add_argument("--profile-summary", action="store_true", help="Show own profile info")
    parser.add_argument("--get-urn", action="store_true", help="Print your person URN (useful for .env setup)")
    parser.add_argument("--engagement", action="store_true", help="Show recent post engagement")
    parser.add_argument("--content", default="", help="Post content")
    parser.add_argument("--tags", default="", help="Hashtags")
    args = parser.parse_args()

    if args.mcp:
        run_mcp_stdio()
    elif args.post:
        r = post_linkedin_update(args.content)
        print(json.dumps(r, indent=2))
    elif args.draft_post:
        r = draft_linkedin_post(args.content, args.tags)
        print(json.dumps(r, indent=2))
    elif args.profile_summary or args.get_urn:
        r = get_profile_summary()
        print(json.dumps(r, indent=2))
    elif args.engagement:
        r = get_recent_post_engagement()
        print(json.dumps(r, indent=2))
    else:
        parser.print_help()
