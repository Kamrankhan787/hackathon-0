"""
Filesystem Watcher — Silver Tier Digital FTE
Monitors a folder for new files. Creates task items in /Inbox.
Uses watchdog for real-time event-driven detection.

Setup:
  pip install watchdog python-dotenv
"""

import os
import json
import hashlib
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler, FileCreatedEvent

load_dotenv()

log = logging.getLogger(__name__)


# ── File classification ────────────────────────────────────────────────────────

FILE_CATEGORIES = {
    "invoice": [".pdf", ".docx"],
    "image": [".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"],
    "spreadsheet": [".xlsx", ".csv", ".xls"],
    "document": [".pdf", ".docx", ".doc", ".txt", ".md"],
    "archive": [".zip", ".tar", ".gz", ".rar"],
    "code": [".py", ".js", ".ts", ".json", ".yaml", ".yml"],
    "video": [".mp4", ".mov", ".avi", ".mkv"],
}

INVOICE_KEYWORDS = ["invoice", "receipt", "bill", "payment", "expense"]


def classify_file(filepath: Path) -> tuple[str, str, str]:
    """Returns (category, priority, suggested_action)."""
    name_lower = filepath.name.lower()
    ext = filepath.suffix.lower()

    # Invoice detection
    if any(k in name_lower for k in INVOICE_KEYWORDS):
        return "Invoice", "HIGH", "Route to Finance Queue — review and approve payment."

    # By extension
    for cat, exts in FILE_CATEGORIES.items():
        if ext in exts:
            if cat == "document":
                return "Document", "MEDIUM", "Review document and determine action required."
            if cat == "spreadsheet":
                return "Spreadsheet", "MEDIUM", "Review data file."
            if cat == "image":
                return "Media", "LOW", "Review media asset."
            if cat == "archive":
                return "Archive", "LOW", "Extract and review contents."
            if cat == "code":
                return "Code", "MEDIUM", "Review code or config file."
            if cat == "video":
                return "Media", "LOW", "Review video asset."

    return "Other", "LOW", "Review and categorize manually."


def get_file_size_str(path: Path) -> str:
    try:
        size = path.stat().st_size
        for unit in ["B", "KB", "MB", "GB"]:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"
    except OSError:
        return "unknown"


def build_task_file(filepath: Path, category: str, priority: str, suggested_action: str) -> str:
    created = datetime.now(timezone.utc).isoformat()
    size_str = get_file_size_str(filepath)
    return f"""---
id: fs_{hashlib.md5(str(filepath).encode()).hexdigest()[:16]}
source: filesystem
channel: filesystem
filename: {filepath.name}
filepath: {filepath}
category: {category}
priority: {priority}
confidence: 0.88
status: inbox
size: {size_str}
created: {created}
tags: [filesystem, {category.lower()}, {priority.lower()}]
---

## New File Detected

**Filename:** `{filepath.name}`
**Path:** `{filepath}`
**Type:** {category}
**Size:** {size_str}
**Detected:** {created}

## Suggested Action

{suggested_action}
"""


def sanitize_filename(text: str) -> str:
    keep = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
    return "".join(c if c in keep else "_" for c in text)[:60]


def append_audit(audit_log: Path, filepath: Path, category: str, priority: str):
    entry = (
        f"\n[{datetime.now(timezone.utc).isoformat()}] ACTION: filesystem_intake\n"
        f"  File: {filepath.name}\n"
        f"  Category: {category} | Priority: {priority}\n"
        f"  Result: task created in Inbox\n"
        f"  Human approval required: no\n"
    )
    with open(audit_log, "a", encoding="utf-8") as f:
        f.write(entry)


# ── Watchdog event handler ────────────────────────────────────────────────────

class InboxHandler(FileSystemEventHandler):
    def __init__(self, settings: dict):
        self.settings = settings
        self.inbox_path = Path(settings["vault"]["inbox"])
        self.audit_log = Path(settings["vault"]["audit_log"])
        self.seen_file = Path(settings["vault"]["path"]) / ".seen_filesystem.json"
        self._seen: set = self._load_seen()

    def _load_seen(self) -> set:
        return set(json.loads(self.seen_file.read_text())) if self.seen_file.exists() else set()

    def _save_seen(self):
        self.seen_file.write_text(json.dumps(list(self._seen), indent=2))

    def on_created(self, event: FileCreatedEvent):
        if event.is_directory:
            return
        filepath = Path(event.src_path)
        # Skip hidden files and vault internals
        if filepath.name.startswith(".") or ".seen_" in filepath.name:
            return

        file_hash = hashlib.md5(str(filepath).encode()).hexdigest()
        if file_hash in self._seen:
            return

        # Give file time to finish writing
        time.sleep(1)

        category, priority, suggested_action = classify_file(filepath)
        task_content = build_task_file(filepath, category, priority, suggested_action)

        self.inbox_path.mkdir(parents=True, exist_ok=True)
        safe_name = sanitize_filename(f"[{priority}]_file_{filepath.stem}")
        task_file = self.inbox_path / f"{safe_name}.md"
        if task_file.exists():
            h = hashlib.md5(str(filepath).encode()).hexdigest()[:6]
            task_file = self.inbox_path / f"{safe_name}_{h}.md"

        task_file.write_text(task_content, encoding="utf-8")
        self._seen.add(file_hash)
        self._save_seen()
        append_audit(self.audit_log, filepath, category, priority)
        log.info("Filesystem Inbox ← [%s] %s (%s)", priority, filepath.name, category)


# ── Main ──────────────────────────────────────────────────────────────────────

def run_watcher(settings: dict):
    watch_path = os.getenv("FILESYSTEM_WATCH_PATH",
                           settings["channels"]["filesystem"].get("watch_path", "./watch_folder"))
    watch_dir = Path(watch_path)
    watch_dir.mkdir(parents=True, exist_ok=True)

    handler = InboxHandler(settings)
    observer = Observer()
    observer.schedule(handler, str(watch_dir), recursive=False)
    observer.start()
    log.info("Filesystem watcher running on: %s", watch_dir.resolve())

    try:
        while True:
            time.sleep(5)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()


if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="Filesystem Watcher — Silver Tier")
    parser.add_argument("--settings", default="./config/settings.json")
    args = parser.parse_args()

    settings = json.loads(Path(args.settings).read_text())
    run_watcher(settings)
