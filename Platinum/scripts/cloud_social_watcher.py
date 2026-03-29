"""
cloud_social_watcher.py — Combined FB/IG/TW social watcher for cloud agent.
Writes to /Inbox/social/, calls vault_sync after each batch.
"""
import os
import json
import argparse
from pathlib import Path
from datetime import datetime

try:
    import tweepy
    TWEEPY_AVAILABLE = True
except ImportError:
    TWEEPY_AVAILABLE = False

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False


def load_settings(settings_path: str) -> dict:
    with open(settings_path) as f:
        return json.load(f)


def load_seen(vault_path: str, platform: str) -> set:
    seen_file = Path(vault_path) / f".seen_{platform}.json"
    if seen_file.exists():
        return set(json.loads(seen_file.read_text()))
    return set()


def save_seen(vault_path: str, platform: str, seen: set):
    seen_file = Path(vault_path) / f".seen_{platform}.json"
    seen_file.write_text(json.dumps(list(seen)))


def write_social_task(item: dict, inbox_social_path: str, platform: str) -> str:
    """Write social item to /Inbox/social/ as markdown task."""
    inbox = Path(inbox_social_path)
    inbox.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    item_id = str(item.get('id', 'unknown'))[:12]
    filename = f"{platform}_{ts}_{item_id}.md"
    filepath = inbox / filename

    content = f"""---
title: "{platform} {item.get('type', 'mention')}: {item.get('text', '')[:60]}"
platform: {platform}
item_id: "{item_id}"
item_type: "{item.get('type', 'mention')}"
author: "{item.get('author', 'unknown')}"
task_type: social_triage
domain: social
agent: cloud
target_agent: cloud
approved: false
confidence: 0.9
created: "{datetime.now().isoformat()}"
---

# {platform.upper()} {item.get('type', 'mention').title()}

**Platform:** {platform}
**Author:** {item.get('author', 'unknown')}
**Time:** {item.get('created_at', ts)}

## Content

{item.get('text', '')}

## Context

{item.get('context', '')}

## Required Action

Review and draft response if appropriate.
"""
    filepath.write_text(content, encoding='utf-8')
    return str(filepath)


def poll_twitter(settings: dict) -> list[str]:
    """Poll Twitter/X for mentions and DMs."""
    vault = settings.get('vault_path', 'vault')
    inbox = settings.get('vault_folders', {}).get('inbox', {}).get('social', 'vault/Inbox/social')
    seen = load_seen(vault, 'twitter')
    written = []

    if not TWEEPY_AVAILABLE:
        return []

    bearer_token = os.environ.get('TWITTER_BEARER_TOKEN', '')
    if not bearer_token:
        return []

    try:
        client = tweepy.Client(bearer_token=bearer_token)
        # Get authenticated user ID first
        user_id = os.environ.get('TWITTER_USER_ID', '')
        if not user_id:
            return []

        mentions = client.get_users_mentions(
            id=user_id, max_results=10,
            tweet_fields=['created_at', 'author_id', 'text']
        )

        if mentions and mentions.data:
            for tweet in mentions.data:
                if str(tweet.id) in seen:
                    continue
                item = {
                    'id': tweet.id,
                    'type': 'mention',
                    'text': tweet.text,
                    'author': str(tweet.author_id),
                    'created_at': str(tweet.created_at),
                }
                path = write_social_task(item, inbox, 'twitter')
                written.append(path)
                seen.add(str(tweet.id))
                print(f"[TWITTER] New mention -> {path}")

        save_seen(vault, 'twitter', seen)
    except Exception as e:
        print(f"[TWITTER] Poll error: {e}")

    return written


def poll_facebook(settings: dict) -> list[str]:
    """Poll Facebook for comments/DMs via Meta Graph API."""
    vault = settings.get('vault_path', 'vault')
    inbox = settings.get('vault_folders', {}).get('inbox', {}).get('social', 'vault/Inbox/social')
    seen = load_seen(vault, 'facebook')
    written = []

    if not REQUESTS_AVAILABLE:
        return []

    access_token = os.environ.get('FACEBOOK_ACCESS_TOKEN', '')
    page_id = os.environ.get('FACEBOOK_PAGE_ID', '')
    if not access_token or not page_id:
        return []

    try:
        # Get recent page posts
        resp = requests.get(
            f"https://graph.facebook.com/v18.0/{page_id}/feed",
            params={'access_token': access_token, 'limit': 10, 'fields': 'id,message,created_time,comments{message,from,created_time}'},
            timeout=10
        )
        data = resp.json()

        for post in data.get('data', []):
            for comment in post.get('comments', {}).get('data', []):
                cid = comment.get('id', '')
                if cid in seen:
                    continue
                item = {
                    'id': cid,
                    'type': 'comment',
                    'text': comment.get('message', ''),
                    'author': comment.get('from', {}).get('name', 'unknown'),
                    'created_at': comment.get('created_time', ''),
                    'context': f"On post: {post.get('message', '')[:100]}",
                }
                path = write_social_task(item, inbox, 'facebook')
                written.append(path)
                seen.add(cid)
                print(f"[FACEBOOK] New comment -> {path}")

        save_seen(vault, 'facebook', seen)
    except Exception as e:
        print(f"[FACEBOOK] Poll error: {e}")

    return written


def poll_instagram(settings: dict) -> list[str]:
    """Poll Instagram for mentions/comments via Meta Graph API."""
    vault = settings.get('vault_path', 'vault')
    inbox = settings.get('vault_folders', {}).get('inbox', {}).get('social', 'vault/Inbox/social')
    seen = load_seen(vault, 'instagram')
    written = []

    if not REQUESTS_AVAILABLE:
        return []

    access_token = os.environ.get('INSTAGRAM_ACCESS_TOKEN', '')
    ig_user_id = os.environ.get('INSTAGRAM_USER_ID', '')
    if not access_token or not ig_user_id:
        return []

    try:
        resp = requests.get(
            f"https://graph.facebook.com/v18.0/{ig_user_id}/media",
            params={'access_token': access_token, 'limit': 5,
                    'fields': 'id,caption,timestamp,comments{text,username,timestamp}'},
            timeout=10
        )
        data = resp.json()

        for media in data.get('data', []):
            for comment in media.get('comments', {}).get('data', []):
                cid = comment.get('id', '')
                if cid in seen:
                    continue
                item = {
                    'id': cid,
                    'type': 'comment',
                    'text': comment.get('text', ''),
                    'author': comment.get('username', 'unknown'),
                    'created_at': comment.get('timestamp', ''),
                    'context': f"On post: {media.get('caption', '')[:100]}",
                }
                path = write_social_task(item, inbox, 'instagram')
                written.append(path)
                seen.add(cid)
                print(f"[INSTAGRAM] New comment -> {path}")

        save_seen(vault, 'instagram', seen)
    except Exception as e:
        print(f"[INSTAGRAM] Poll error: {e}")

    return written


def poll_all_social(settings: dict) -> list[str]:
    """Poll all enabled social platforms."""
    written = []
    channels = settings.get('channels', {})

    if channels.get('twitter', {}).get('enabled', False):
        written.extend(poll_twitter(settings))
    if channels.get('facebook', {}).get('enabled', False):
        written.extend(poll_facebook(settings))
    if channels.get('instagram', {}).get('enabled', False):
        written.extend(poll_instagram(settings))

    return written


def run_watcher(settings_path: str):
    """Main watcher loop."""
    settings = load_settings(settings_path)
    interval = min(
        settings.get('channels', {}).get('twitter', {}).get('poll_interval', 120),
        settings.get('channels', {}).get('facebook', {}).get('poll_interval', 120),
        settings.get('channels', {}).get('instagram', {}).get('poll_interval', 120),
    )

    print(f"[SOCIAL] Cloud social watcher started (interval: {interval}s)")

    import time
    while True:
        try:
            written = poll_all_social(settings)
            if written:
                try:
                    from vault_sync import sync_push, load_sync_config
                    sync_config = load_sync_config(settings_path)
                    vault_path = settings.get('vault_path', 'vault')
                    ok, msg = sync_push(vault_path, f"cloud_social: {len(written)} new items", "cloud", sync_config)
                    print(f"[SOCIAL] Vault sync: {'OK' if ok else 'FAIL'} -- {msg}")
                except Exception as e:
                    print(f"[SOCIAL] Vault sync error: {e}")
        except Exception as e:
            print(f"[SOCIAL] Watcher error: {e}")
        time.sleep(interval)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cloud Social Watcher (FB+IG+TW)")
    parser.add_argument("--settings", default="config/settings.json")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    if args.once:
        settings = load_settings(args.settings)
        written = poll_all_social(settings)
        print(f"Wrote {len(written)} social tasks")
    else:
        run_watcher(args.settings)
