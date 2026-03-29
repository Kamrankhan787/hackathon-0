# 🥉 Bronze Tier — Setup Instructions

Step-by-step guide to deploying your Bronze-tier Digital FTE.

---

## Prerequisites

- [ ] Claude Code installed and authenticated
- [ ] Obsidian installed (free at obsidian.md)
- [ ] Python 3.10+ installed
- [ ] Access to the email account you want to monitor (Gmail recommended)
- [ ] Basic familiarity with terminal/command line

---

## Step 1 — Create the Obsidian Vault

1. Open Obsidian → "Create new vault"
2. Name it: `Digital_FTE_Vault`
3. Choose a location on your local drive (e.g., `C:/Vaults/Digital_FTE_Vault`)
4. Inside the vault, create the following folders manually:
   - `/Inbox`
   - `/Needs_Action`
   - `/Done`
   - `/Archive`
   - `/Reports`
   - `/Templates`
5. Create `Dashboard.md` in the vault root (use the template in `Dashboard.md`).
6. Create `audit_log.md` in the vault root (start with a header line only).

---

## Step 2 — Configure Claude Code

1. Open your terminal and navigate to the vault directory.
2. Run: `claude --init` to initialize Claude Code in the vault.
3. Create a `.claude/settings.json` with the following:

```json
{
  "vault_path": "./",
  "inbox_path": "./Inbox",
  "needs_action_path": "./Needs_Action",
  "done_path": "./Done",
  "archive_path": "./Archive",
  "reports_path": "./Reports",
  "audit_log": "./audit_log.md",
  "human_approval_required": true,
  "notification_enabled": true,
  "tier": "bronze"
}
```

4. Test that Claude Code can read and write: open a terminal and run:
   ```bash
   claude "Create a test task in /Inbox called Test_Item.md with content 'This is a test.'"
   ```
5. Verify the file appears in your `/Inbox` folder.

---

## Step 3 — Set Up the Watcher Script

Choose ONE option: Gmail Monitor OR Filesystem Monitor.

### Option A: Gmail Monitor

1. Go to Google Cloud Console → enable Gmail API.
2. Download `credentials.json` and place it in your project folder.
3. Install dependencies:
   ```bash
   pip install google-auth google-auth-oauthlib google-auth-httplib2 google-api-python-client
   ```
4. Copy the `gmail_watcher.py` template from `/Templates` into your project.
5. Run once to authorize: `python gmail_watcher.py --auth`
6. Schedule it to run every 5 minutes (see Step 4).

### Option B: Filesystem Monitor

1. Install dependencies:
   ```bash
   pip install watchdog
   ```
2. Copy `filesystem_watcher.py` from `/Templates` into your project.
3. Edit the `WATCH_PATH` variable to point to your target folder.
4. Test: `python filesystem_watcher.py`
5. Schedule it (see Step 4).

---

## Step 4 — Schedule the Watcher

### Windows (Task Scheduler)

1. Open Task Scheduler → Create Basic Task.
2. Name: `Digital_FTE_Watcher`
3. Trigger: Daily → Repeat every 5 minutes.
4. Action: Start a program → `python` → Arguments: full path to watcher script.
5. Enable: "Run whether user is logged on or not."

### macOS/Linux (cron)

```bash
# Run every 5 minutes
*/5 * * * * /usr/bin/python3 /path/to/watcher.py >> /path/to/watcher.log 2>&1
```

---

## Step 5 — Configure the Dashboard

1. Open `Dashboard.md` in Obsidian.
2. Install the Obsidian plugin: **Dataview** (enables live counts).
3. Use the template provided in `Dashboard.md` to display live inbox counts.
4. Pin the Dashboard tab so it's always visible.

---

## Step 6 — Run Your First Daily Summary

1. Open Claude Code in your terminal.
2. Run the Daily Summary prompt from `Prompts.md` (Section 4).
3. Verify the output appears in `/Reports/`.
4. Check that `Dashboard.md` was updated.

---

## Step 7 — Validation Checklist

- [ ] Watcher script detects a new email or file within 5 minutes
- [ ] Task item is automatically created in `/Inbox`
- [ ] Dashboard shows updated count
- [ ] Daily summary generates without error
- [ ] Audit log captures all actions
- [ ] Human approval prompt appears before any file moves

---

## Troubleshooting

| Issue                          | Solution                                                          |
|--------------------------------|-------------------------------------------------------------------|
| Claude can't find vault        | Check `vault_path` in `settings.json`                            |
| Watcher not triggering         | Verify scheduler is running; check watcher.log for errors        |
| Gmail auth failing             | Re-run `--auth` flag; check credentials.json is present          |
| Dashboard not updating         | Ensure Dataview plugin is installed and enabled in Obsidian       |
| Duplicate inbox items          | Add deduplication logic using email Message-ID or file hash       |

---

## Next Steps

Once Bronze is stable for 1 week, proceed to Silver Tier for automated triage and response drafting.
