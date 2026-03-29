"""
Social Media MCP Server — Gold Tier Digital FTE
Exposes Facebook, Instagram, and Twitter posting as MCP tools.

Tools provided:
  - post_facebook(message, page_id)          → post to Facebook page
  - post_instagram(image_url, caption, ig_id) → post to Instagram
  - post_twitter(text)                        → post a tweet
  - draft_social_post(platform, content)      → save to /Pending_Approval
  - get_engagement_summary()                  → aggregate engagement metrics
  - get_social_metrics(platform, days)        → platform-specific metrics

MCP transport: stdio (JSON-RPC 2.0)

All actual posting requires guardrail check first.
draft_social_post always saves for human approval.
"""

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v19.0"
PAGE_TOKEN = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "")
PAGE_ID = os.getenv("FACEBOOK_PAGE_ID", "")
IG_USER_ID = os.getenv("INSTAGRAM_USER_ID", "")

TWITTER_BEARER = os.getenv("TWITTER_BEARER_TOKEN", "")
TWITTER_API_KEY = os.getenv("TWITTER_API_KEY", "")
TWITTER_API_SECRET = os.getenv("TWITTER_API_SECRET", "")
TWITTER_ACCESS_TOKEN = os.getenv("TWITTER_ACCESS_TOKEN", "")
TWITTER_ACCESS_SECRET = os.getenv("TWITTER_ACCESS_TOKEN_SECRET", "")

SETTINGS_PATH = os.getenv("SETTINGS_PATH", "./config/settings.json")
GUARDRAILS_PATH = os.getenv("GUARDRAILS_PATH", "./config/guardrails.json")


# ── Guardrail check ───────────────────────────────────────────────────────────

def check_social_guardrails(platform: str, content: str) -> tuple[bool, str]:
    """Returns (allowed, reason). Checks guardrails before posting."""
    try:
        guardrails = json.loads(Path(GUARDRAILS_PATH).read_text())
    except Exception:
        return False, "Could not load guardrails — blocked for safety"

    if not guardrails.get("social_auto_post_enabled", False):
        return False, f"social_auto_post_enabled=false — all {platform} posts require human approval"

    # Check content filters
    content_lower = content.lower()
    block_kws = guardrails.get("content_filters", {}).get("block_keywords", [])
    for kw in block_kws:
        if kw.lower() in content_lower:
            return False, f"Blocked keyword detected: '{kw}'"

    channel_rules = guardrails.get("channel_rules", {}).get(platform, {})
    if channel_rules.get("require_approval_for_all_posts", True):
        return False, f"{platform} channel requires approval for all posts"

    return True, "PASS"


# ── Facebook ──────────────────────────────────────────────────────────────────

def post_facebook(message: str, page_id: str = None) -> dict:
    """Post a message to a Facebook page (requires guardrail pass)."""
    pid = page_id or PAGE_ID
    allowed, reason = check_social_guardrails("facebook", message)
    if not allowed:
        log.warning("Facebook post blocked by guardrails: %s", reason)
        return draft_social_post("facebook", message,
                                  note=f"Auto-blocked: {reason}")

    if not PAGE_TOKEN or not pid:
        return {"success": False, "error": "FACEBOOK_PAGE_ACCESS_TOKEN or PAGE_ID not configured"}

    try:
        resp = requests.post(
            f"{GRAPH_BASE}/{pid}/feed",
            data={"message": message, "access_token": PAGE_TOKEN},
            timeout=30
        )
        resp.raise_for_status()
        data = resp.json()
        post_id = data.get("id", "")
        log.info("Facebook post published: %s", post_id)
        return {"success": True, "post_id": post_id, "platform": "facebook", "message": message[:100]}
    except requests.RequestException as e:
        log.error("Facebook post failed: %s", e)
        return {"success": False, "error": str(e)}


def post_instagram(image_url: str, caption: str, ig_id: str = None) -> dict:
    """Post an image with caption to Instagram (requires guardrail pass)."""
    igid = ig_id or IG_USER_ID
    allowed, reason = check_social_guardrails("instagram", caption)
    if not allowed:
        return draft_social_post("instagram", caption,
                                  note=f"Auto-blocked: {reason}. image_url={image_url}")

    if not PAGE_TOKEN or not igid:
        return {"success": False, "error": "FACEBOOK_PAGE_ACCESS_TOKEN or INSTAGRAM_USER_ID not configured"}

    try:
        # Step 1: Create container
        container_resp = requests.post(
            f"{GRAPH_BASE}/{igid}/media",
            data={
                "image_url": image_url,
                "caption": caption,
                "access_token": PAGE_TOKEN
            },
            timeout=30
        )
        container_resp.raise_for_status()
        container_id = container_resp.json().get("id")

        # Step 2: Publish
        publish_resp = requests.post(
            f"{GRAPH_BASE}/{igid}/media_publish",
            data={"creation_id": container_id, "access_token": PAGE_TOKEN},
            timeout=30
        )
        publish_resp.raise_for_status()
        media_id = publish_resp.json().get("id", "")

        log.info("Instagram post published: %s", media_id)
        return {"success": True, "media_id": media_id, "platform": "instagram", "caption": caption[:100]}
    except requests.RequestException as e:
        log.error("Instagram post failed: %s", e)
        return {"success": False, "error": str(e)}


def post_twitter(text: str) -> dict:
    """Post a tweet (requires guardrail pass)."""
    allowed, reason = check_social_guardrails("twitter", text)
    if not allowed:
        return draft_social_post("twitter", text, note=f"Auto-blocked: {reason}")

    if not TWITTER_API_KEY:
        return {"success": False, "error": "Twitter API keys not configured"}

    try:
        import tweepy
        client = tweepy.Client(
            consumer_key=TWITTER_API_KEY,
            consumer_secret=TWITTER_API_SECRET,
            access_token=TWITTER_ACCESS_TOKEN,
            access_token_secret=TWITTER_ACCESS_SECRET
        )
        response = client.create_tweet(text=text)
        tweet_id = response.data.get("id", "")
        log.info("Tweet posted: %s", tweet_id)
        return {"success": True, "tweet_id": str(tweet_id), "platform": "twitter", "text": text[:100]}
    except Exception as e:
        log.error("Twitter post failed: %s", e)
        return {"success": False, "error": str(e)}


def draft_social_post(platform: str, content: str, note: str = "") -> dict:
    """Save a social post draft to /Pending_Approval for human review."""
    try:
        settings = json.loads(Path(SETTINGS_PATH).read_text())
        pending_path = Path(settings["vault"]["pending_approval"])
        pending_path.mkdir(parents=True, exist_ok=True)
    except Exception:
        pending_path = Path("./vault/Pending_Approval")
        pending_path.mkdir(parents=True, exist_ok=True)

    created = datetime.now(timezone.utc).isoformat()
    safe_content = "".join(c if c.isalnum() or c in "-_" else "_" for c in content[:40])

    note_section = f"\n**Note:** {note}\n" if note else ""

    file_content = f"""---
action_type: social_post
platform: {platform}
created: {created}
approved: false
status: pending_approval
tags: [draft, social, {platform}]
---

## Social Post Draft — {platform.title()}

**Platform:** {platform.title()}
**Created:** {created}
{note_section}
---

{content}

---

## Approval Required

Review this draft. To approve:
1. Change `approved: false` to `approved: true` in the frontmatter.
2. Save the file.

To reject: keep `approved: false` and add a note below.
"""

    draft_file = pending_path / f"Draft_social_{platform}_{safe_content}_{created[:10]}.md"
    draft_file.write_text(file_content, encoding="utf-8")
    log.info("Social draft saved: %s", draft_file.name)
    return {"success": True, "draft_file": str(draft_file), "requires_approval": True, "platform": platform}


def get_engagement_summary() -> dict:
    """Get engagement summary across all platforms (from Graph API + Twitter)."""
    results = {"success": True, "platforms": {}}

    # Facebook page insights
    if PAGE_TOKEN and PAGE_ID:
        try:
            resp = requests.get(
                f"{GRAPH_BASE}/{PAGE_ID}/insights",
                params={
                    "metric": "page_impressions,page_engaged_users,page_post_engagements",
                    "period": "week",
                    "access_token": PAGE_TOKEN
                },
                timeout=30
            )
            if resp.ok:
                fb_data = resp.json().get("data", [])
                results["platforms"]["facebook"] = {
                    "metrics": {item["name"]: item.get("values", [{}])[-1].get("value", 0)
                                for item in fb_data}
                }
        except Exception as e:
            results["platforms"]["facebook"] = {"error": str(e)}

    # Instagram basic metrics
    if PAGE_TOKEN and IG_USER_ID:
        try:
            resp = requests.get(
                f"{GRAPH_BASE}/{IG_USER_ID}",
                params={
                    "fields": "followers_count,media_count",
                    "access_token": PAGE_TOKEN
                },
                timeout=30
            )
            if resp.ok:
                results["platforms"]["instagram"] = resp.json()
        except Exception as e:
            results["platforms"]["instagram"] = {"error": str(e)}

    results["generated_at"] = datetime.now(timezone.utc).isoformat()
    return results


def get_social_metrics(platform: str, days: int = 7) -> dict:
    """Get platform-specific metrics for the last N days."""
    if platform == "facebook":
        return _get_fb_metrics(days)
    elif platform == "instagram":
        return _get_ig_metrics(days)
    elif platform == "twitter":
        return _get_twitter_metrics(days)
    return {"success": False, "error": f"Unknown platform: {platform}"}


def _get_fb_metrics(days: int) -> dict:
    if not PAGE_TOKEN or not PAGE_ID:
        return {"success": False, "error": "Facebook not configured"}
    try:
        resp = requests.get(
            f"{GRAPH_BASE}/{PAGE_ID}/feed",
            params={
                "fields": "id,message,created_time,likes.summary(true),comments.summary(true),shares",
                "limit": 10,
                "access_token": PAGE_TOKEN
            },
            timeout=30
        )
        resp.raise_for_status()
        posts = resp.json().get("data", [])
        return {
            "success": True, "platform": "facebook", "days": days,
            "post_count": len(posts),
            "posts": [{
                "id": p["id"],
                "message": p.get("message", "")[:80],
                "created_time": p.get("created_time", ""),
                "likes": p.get("likes", {}).get("summary", {}).get("total_count", 0),
                "comments": p.get("comments", {}).get("summary", {}).get("total_count", 0),
                "shares": p.get("shares", {}).get("count", 0)
            } for p in posts]
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def _get_ig_metrics(days: int) -> dict:
    if not PAGE_TOKEN or not IG_USER_ID:
        return {"success": False, "error": "Instagram not configured"}
    try:
        resp = requests.get(
            f"{GRAPH_BASE}/{IG_USER_ID}/media",
            params={
                "fields": "id,caption,timestamp,like_count,comments_count,media_type",
                "limit": 10,
                "access_token": PAGE_TOKEN
            },
            timeout=30
        )
        resp.raise_for_status()
        media = resp.json().get("data", [])
        return {
            "success": True, "platform": "instagram", "days": days,
            "media_count": len(media),
            "media": [{
                "id": m["id"],
                "caption": m.get("caption", "")[:80],
                "timestamp": m.get("timestamp", ""),
                "likes": m.get("like_count", 0),
                "comments": m.get("comments_count", 0),
                "type": m.get("media_type", "")
            } for m in media]
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def _get_twitter_metrics(days: int) -> dict:
    if not TWITTER_API_KEY:
        return {"success": False, "error": "Twitter not configured"}
    try:
        import tweepy
        client = tweepy.Client(bearer_token=TWITTER_BEARER)
        me = client.get_me(user_fields=["public_metrics"])
        if me.data:
            metrics = me.data.public_metrics or {}
            return {
                "success": True, "platform": "twitter", "days": days,
                "followers": metrics.get("followers_count", 0),
                "following": metrics.get("following_count", 0),
                "tweet_count": metrics.get("tweet_count", 0)
            }
        return {"success": False, "error": "Could not fetch Twitter user data"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ── MCP server ────────────────────────────────────────────────────────────────

TOOLS = {
    "post_facebook": {
        "description": "Post a message to the Facebook page. Guardrails apply.",
        "parameters": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "Post text"},
                "page_id": {"type": "string", "description": "Facebook page ID (optional)"}
            },
            "required": ["message"]
        }
    },
    "post_instagram": {
        "description": "Post an image with caption to Instagram. Guardrails apply.",
        "parameters": {
            "type": "object",
            "properties": {
                "image_url": {"type": "string", "description": "Public image URL"},
                "caption": {"type": "string", "description": "Post caption"},
                "ig_id": {"type": "string", "description": "Instagram user ID (optional)"}
            },
            "required": ["image_url", "caption"]
        }
    },
    "post_twitter": {
        "description": "Post a tweet. Guardrails apply.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Tweet text (max 280 chars)"}
            },
            "required": ["text"]
        }
    },
    "draft_social_post": {
        "description": "Save a social post draft to /Pending_Approval for human review.",
        "parameters": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["facebook", "instagram", "twitter"]},
                "content": {"type": "string", "description": "Post content"},
                "note": {"type": "string", "description": "Internal note (optional)"}
            },
            "required": ["platform", "content"]
        }
    },
    "get_engagement_summary": {
        "description": "Get engagement summary across all social platforms.",
        "parameters": {"type": "object", "properties": {}}
    },
    "get_social_metrics": {
        "description": "Get metrics for a specific platform for the last N days.",
        "parameters": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "enum": ["facebook", "instagram", "twitter"]},
                "days": {"type": "integer", "description": "Number of days to look back (default 7)"}
            },
            "required": ["platform"]
        }
    }
}


def handle_mcp_request(request: dict) -> dict:
    method = request.get("method", "")
    params = request.get("params", {})
    req_id = request.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "digital-fte-social", "version": "1.0.0"}
            }
        }

    if method == "tools/list":
        tools_list = [
            {"name": name, "description": info["description"], "inputSchema": info["parameters"]}
            for name, info in TOOLS.items()
        ]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools_list}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        args = params.get("arguments", {})

        try:
            if tool_name == "post_facebook":
                result = post_facebook(args["message"], args.get("page_id"))
            elif tool_name == "post_instagram":
                result = post_instagram(args["image_url"], args["caption"], args.get("ig_id"))
            elif tool_name == "post_twitter":
                result = post_twitter(args["text"])
            elif tool_name == "draft_social_post":
                result = draft_social_post(args["platform"], args["content"], args.get("note", ""))
            elif tool_name == "get_engagement_summary":
                result = get_engagement_summary()
            elif tool_name == "get_social_metrics":
                result = get_social_metrics(args["platform"], args.get("days", 7))
            else:
                result = {"success": False, "error": f"Unknown tool: {tool_name}"}

            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, indent=2)}],
                    "isError": not result.get("success", True)
                }
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0", "id": req_id,
                "result": {"content": [{"type": "text", "text": str(e)}], "isError": True}
            }

    return {
        "jsonrpc": "2.0", "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"}
    }


def run_mcp_server():
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = handle_mcp_request(request)
            print(json.dumps(response), flush=True)
        except json.JSONDecodeError as e:
            print(json.dumps({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": f"Parse error: {e}"}
            }), flush=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Social MCP Server — Gold Tier")
    parser.add_argument("--mcp", action="store_true")
    parser.add_argument("--draft", metavar="JSON", help='{"platform":"facebook","content":"..."}')
    parser.add_argument("--engagement-summary", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.mcp:
        run_mcp_server()
    elif args.draft:
        data = json.loads(args.draft)
        print(json.dumps(draft_social_post(data["platform"], data["content"]), indent=2))
    elif args.engagement_summary:
        print(json.dumps(get_engagement_summary(), indent=2))
    else:
        run_mcp_server()
