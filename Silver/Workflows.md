# 🥈 Silver Tier — Automation Workflows

---

## Workflow 1: Multi-Channel Unified Intake

**Trigger:** New item on any monitored channel (Email / Slack / Teams / File)
**Frequency:** Continuous
**Approval Required:** No

```
[Email / Slack / Teams / File]
     ↓
[Respective Watcher detects new item]
     ↓
[Claude Code: Extract + normalize metadata]
     ↓
[Deduplication check (cross-channel)]
     ↓
[Create unified task item in /Inbox with source tag]
     ↓
[Update Dashboard]
     ↓
[Log to audit_log]
```

**Agent Skill Name:** `unified_intake`

---

## Workflow 2: Automated Triage Pipeline

**Trigger:** Item arrives in /Inbox
**Frequency:** Every 15 minutes (batch) or on arrival (real-time)
**Approval Required:** No (if confidence ≥ 80%) / Yes (if confidence < 80%)

```
[Item in /Inbox]
     ↓
[Claude Code: Apply triage rules from memory_vault.md]
     ↓
[Calculate confidence score]
     ↓
[IF confidence ≥ 80%]
     ├→ URGENT/HIGH → Move to /Needs_Action
     ├→ LOW → Move to /Archive
     └→ MEDIUM → Hold for weekly spot-check
[IF confidence < 80%]
     └→ Flag for human review ⚠️
     ↓
[Log triage decision + confidence to audit_log]
     ↓
[Update Dashboard]
```

**Agent Skill Name:** `auto_triage`

---

## Workflow 3: Response Draft Generation

**Trigger:** URGENT or HIGH item in /Needs_Action with "Reply needed" tag
**Frequency:** On detection
**Approval Required:** Yes — human must approve before any sending

```
[HIGH/URGENT item in /Needs_Action]
     ↓
[Claude Code: Analyze message + thread history]
     ↓
[Load style preferences from memory_vault.md]
     ↓
[Generate response draft]
     ↓
[Save to /Drafts/[item]_draft.md]
     ↓
[Tag source item: "Draft ready"]
     ↓
[Notify human for review ⚠️]
     ↓
[Human approves/edits/rejects]
     ↓
[IF approved → Human sends manually]
     ↓
[IF edits made → Log style learnings to memory_vault.md]
     ↓
[Log outcome to audit_log]
```

**Agent Skill Name:** `draft_response`

---

## Workflow 4: Context Memory Update

**Trigger:** End of each work session or after human override
**Frequency:** Session-end + on-demand
**Approval Required:** No

```
[Session ends / human override detected]
     ↓
[Claude Code: Review all triage overrides this session]
     ↓
[Review all draft edits this session]
     ↓
[Extract: new VIPs, style patterns, rule updates]
     ↓
[Append learnings to memory_vault.md]
     ↓
[Log update to audit_log]
```

**Agent Skill Name:** `memory_update`

---

## Workflow 5: Recurring Pattern Detection

**Trigger:** Scheduled (monthly) or manual trigger
**Frequency:** Monthly
**Approval Required:** Yes — human approves new auto-rules

```
[Scheduled trigger]
     ↓
[Claude Code: Analyze /Archive + /Done for past 30 days]
     ↓
[Identify recurring patterns (sender, subject, timing)]
     ↓
[Generate rule suggestions]
     ↓
[Present to human for approval ⚠️]
     ↓
[IF approved → Add rules to memory_vault.md]
     ↓
[Log to audit_log]
```

**Agent Skill Name:** `pattern_detection`

---

## Workflow 6: Weekly Performance Report

**Trigger:** Every Monday at 7:00 AM
**Frequency:** Weekly
**Approval Required:** No

```
[Monday 7:00 AM scheduler]
     ↓
[Claude Code: Aggregate metrics from past 7 days]
     ↓
[Calculate triage accuracy, draft quality, volume trends]
     ↓
[Generate Markdown report with recommendations]
     ↓
[Save to /Reports/Weekly_[DATE].md]
     ↓
[Update Dashboard "Recent Reports"]
     ↓
[Log to audit_log]
```

**Agent Skill Name:** `weekly_report`

---

## Agent Skills Summary

| Skill Name        | Trigger           | Auto or Manual | Approval Needed          |
|-------------------|-------------------|----------------|--------------------------|
| unified_intake    | Watcher event     | Automatic      | No                       |
| auto_triage       | Item in /Inbox    | Automatic      | Only if confidence < 80% |
| draft_response    | HIGH/URGENT item  | Automatic      | Yes (before sending)     |
| memory_update     | Session end       | Automatic      | No                       |
| pattern_detection | Monthly schedule  | Automatic      | Yes (new rules)          |
| weekly_report     | Monday 7AM        | Automatic      | No                       |

---

## Notes

- Silver workflows chain together: intake → auto_triage → draft_response is fully automatic up to human approval gate.
- Memory update runs passively and improves accuracy over time.
- Upgrade to Gold tier for fully autonomous response sending and CRM integration.
