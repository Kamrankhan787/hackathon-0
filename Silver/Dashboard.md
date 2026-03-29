# 📊 Digital FTE Dashboard — Silver Tier

> Last Updated: {{TIMESTAMP}}

---

## 📥 Inbox Status

| Folder              | Total | URGENT | HIGH | MEDIUM | LOW |
|---------------------|-------|--------|------|--------|-----|
| /Inbox              | 0     | 0      | 0    | 0      | 0   |
| /Needs_Action       | 0     | 0      | 0    | 0      | 0   |
| /Drafts             | 0     | —      | —    | —      | —   |
| /Pending_Approval   | 0     | —      | —    | —      | —   |
| /Active_Projects    | 0     | —      | —    | —      | —   |
| /Calendar_Queue     | 0     | —      | —    | —      | —   |
| /Finance_Queue      | 0     | —      | —    | —      | —   |
| /Done               | 0     | —      | —    | —      | —   |
| /Archive            | 0     | —      | —    | —      | —   |

---

## 🚨 Urgent Items

> No urgent items at this time.

<!-- Auto-populated by auto_triage and daily_summary skills -->

---

## ✍️ Pending Approval

> No items awaiting your decision.

<!-- Items in /Pending_Approval with approved: false -->

| Item                  | Type            | Created    |
|-----------------------|-----------------|------------|
| —                     | —               | —          |

---

## 🎯 Triage Performance (This Week)

| Metric                          | Value  | Target |
|---------------------------------|--------|--------|
| Total items auto-triaged        | 0      | —      |
| Human overrides                 | 0      | —      |
| **Triage accuracy rate**        | —      | ≥ 80%  |
| Items flagged (confidence < 80%)| 0      | —      |
| Avg. Inbox → Needs_Action time  | —      | < 4 hr |

---

## 📋 Recent Reports

| Date       | Report                          | Type    |
|------------|---------------------------------|---------|
| —          | No reports generated yet        | —       |

---

## ⚙️ System Status

| Component              | Status     | Last Check | Channel         |
|------------------------|------------|------------|-----------------|
| Gmail Watcher          | ⬜ Unknown  | —          | Email           |
| WhatsApp Watcher       | ⬜ Unknown  | —          | WhatsApp        |
| LinkedIn Watcher       | ⬜ Unknown  | —          | LinkedIn        |
| Filesystem Watcher     | ⬜ Unknown  | —          | Local FS        |
| Approval Workflow      | ⬜ Unknown  | —          | /Pending_Approval |
| Plan Generator         | ⬜ Unknown  | —          | /Needs_Action   |
| Email MCP Server       | ⬜ Unknown  | —          | MCP             |
| LinkedIn MCP Server    | ⬜ Unknown  | —          | MCP             |
| Scheduler              | ⬜ Unknown  | —          | Main process    |
| Audit Log              | ⬜ Unknown  | —          | audit_log.md    |

---

## 🧠 Memory Vault Summary

| Category                  | Entries |
|---------------------------|---------|
| VIP Senders               | 0       |
| Triage Rules              | 0       |
| Communication Style Prefs | 0       |
| Recurring Patterns        | 0       |
| Project Keywords          | 0       |

> Last memory update: —
> Memory file: [memory_vault.md](Memory/memory_vault.md)

---

## 📅 Calendar Queue

> No pending meeting requests.

---

## 💰 Finance Queue

> No pending financial items.

---

## 📝 Notes

- Dashboard is updated by `daily_summary` (8:00 AM) and after every approval decision.
- Triage accuracy = `(auto-triaged − overrides) / auto-triaged × 100`.
- **Nothing in /Pending_Approval is sent without your explicit `approved: true`.**
- To trigger a report manually: run `python scripts/weekly_report.py`

---

## 🔗 Quick Links

[Inbox](Inbox) | [Needs Action](Needs_Action) | [Drafts](Drafts) | [Pending Approval](Pending_Approval)
[Active Projects](Active_Projects) | [Calendar Queue](Calendar_Queue) | [Finance Queue](Finance_Queue)
[Reports](Reports) | [Memory Vault](Memory/memory_vault.md) | [Audit Log](audit_log.md) | [Handbook](Company_Handbook.md)
