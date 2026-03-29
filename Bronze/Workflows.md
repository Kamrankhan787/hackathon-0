# 🥉 Bronze Tier — Automation Workflows

Documented Agent Skills and workflow definitions for the Bronze-tier Digital FTE.

---

## Workflow 1: Email Intake Pipeline

**Trigger:** New email detected by Gmail Watcher
**Frequency:** Every 5 minutes
**Approval Required:** No (intake only) / Yes (before moving files)

```
[Gmail Inbox]
     ↓
[Watcher Script detects new email]
     ↓
[Claude Code: Extract metadata & summarize]
     ↓
[Create task item in /Inbox]
     ↓
[Update Dashboard.md count]
     ↓
[Append to audit_log.md]
     ↓
[IF URGENT → Send system notification]
```

**Agent Skill Name:** `email_intake`
**Output:** New `.md` file in `/Inbox`

---

## Workflow 2: File Detection Pipeline

**Trigger:** New file detected in watch folder
**Frequency:** Continuous (watchdog event-driven)
**Approval Required:** No (detection only) / Yes (before processing)

```
[Watch Folder]
     ↓
[Filesystem Watcher detects new file]
     ↓
[Claude Code: Classify file type & purpose]
     ↓
[Create task item in /Inbox]
     ↓
[Update Dashboard.md count]
     ↓
[Append to audit_log.md]
```

**Agent Skill Name:** `file_intake`
**Output:** New `.md` file in `/Inbox`

---

## Workflow 3: Manual Task Triage

**Trigger:** Human initiates triage session
**Frequency:** On-demand (recommend: once daily)
**Approval Required:** Yes — human reviews suggestions before files move

```
[Human runs: triage command]
     ↓
[Claude Code: Read all items in /Inbox]
     ↓
[Assess priority + effort for each item]
     ↓
[Generate triage suggestions list]
     ↓
[Present to human for approval ⚠️]
     ↓
[IF approved → Move items to /Needs_Action or /Archive]
     ↓
[Update Dashboard.md]
     ↓
[Log moves to audit_log.md]
```

**Agent Skill Name:** `manual_triage`
**Output:** Items moved to `/Needs_Action` or `/Archive`

---

## Workflow 4: Daily Summary Generation

**Trigger:** Scheduled (recommend: 8:00 AM daily)
**Frequency:** Daily
**Approval Required:** No

```
[Scheduler triggers at 8:00 AM]
     ↓
[Claude Code: Count items in each folder]
     ↓
[List URGENT/HIGH items still pending]
     ↓
[Check watcher script health status]
     ↓
[Generate Markdown summary report]
     ↓
[Save to /Reports/Daily_Summary_[DATE].md]
     ↓
[Update Dashboard.md "Recent Reports" section]
     ↓
[Log to audit_log.md]
```

**Agent Skill Name:** `daily_summary`
**Output:** New file in `/Reports/`

---

## Workflow 5: Item Completion

**Trigger:** Human marks item as done
**Frequency:** On-demand
**Approval Required:** No (human-initiated)

```
[Human confirms item complete]
     ↓
[Claude Code: Move item from /Needs_Action to /Done]
     ↓
[Add completion timestamp to item]
     ↓
[Update Dashboard.md counts]
     ↓
[Log to audit_log.md]
```

**Agent Skill Name:** `mark_complete`
**Output:** Item moved to `/Done`

---

## Workflow 6: Archive Cleanup

**Trigger:** Scheduled (recommend: Sunday midnight)
**Frequency:** Weekly
**Approval Required:** Yes — human approves before archive purge

```
[Scheduler triggers weekly]
     ↓
[Claude Code: List items in /Done older than 30 days]
     ↓
[List items in /Archive older than 90 days]
     ↓
[Present purge candidates to human ⚠️]
     ↓
[IF approved → Move /Done items to /Archive]
     ↓
[IF approved → Delete /Archive items older than 90 days]
     ↓
[Log all actions to audit_log.md]
```

**Agent Skill Name:** `archive_cleanup`
**Output:** Cleaned `/Done` and `/Archive` folders

---

## Agent Skills Summary

| Skill Name       | Trigger        | Auto or Manual | Approval Needed |
|------------------|----------------|----------------|-----------------|
| email_intake     | Watcher event  | Automatic      | No              |
| file_intake      | Watcher event  | Automatic      | No              |
| manual_triage    | Human command  | Manual         | Yes             |
| daily_summary    | Scheduled      | Automatic      | No              |
| mark_complete    | Human command  | Manual         | No              |
| archive_cleanup  | Scheduled      | Automatic      | Yes             |

---

## Notes

- All workflows write to `audit_log.md` — never skip this step.
- Bronze tier does not support chaining multiple workflows automatically.
- Upgrade to Silver for workflow chaining and auto-triage.
