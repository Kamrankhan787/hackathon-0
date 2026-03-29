# Platinum Digital FTE — Live Dashboard

*Last updated: initialised*

---

## System Status

| Component | Status | Last Seen |
|-----------|--------|-----------|
| Cloud Agent | ⬜ Unknown | — |
| Local Agent | ⬜ Unknown | — |
| Vault Sync | ⬜ Unknown | — |
| Gmail Watcher | ⬜ Unknown | — |
| Social Watcher | ⬜ Unknown | — |
| WhatsApp Handler | ⬜ Unknown | — |

---

## Queue Summary

| Queue | Count | Urgent |
|-------|-------|--------|
| Inbox / Email | 0 | 0 |
| Inbox / Social | 0 | 0 |
| Inbox / Finance | 0 | 0 |
| Inbox / WhatsApp | 0 | 0 |
| Needs Action | 0 | 0 |
| Pending Approval | 0 | 0 |
| In Progress (Cloud) | 0 | — |
| In Progress (Local) | 0 | — |
| Done (today) | 0 | — |

---

## Agent Loop Health

### Cloud Agent
- **Last run:** —
- **Loop health:** Unknown
- **Tasks planned this cycle:** 0
- **Tasks dispatched:** 0
- **Escalations:** 0

### Local Agent
- **Last run:** —
- **Loop health:** Unknown
- **Approvals processed:** 0
- **Payments processed:** 0

---

## Financial Summary (Odoo)

- **Outstanding invoices:** —
- **Payments this week:** —
- **Overdue (>30 days):** —

---

## Vault Sync

- **Last successful sync:** —
- **Branch:** main
- **Uncommitted changes:** 0

---

## Recent Audit Log (last 5 actions)

*No actions logged yet.*

---

## Open Escalations

*No escalations.*

---

## Notes

This dashboard is automatically updated by:
- `scripts/local_agent.py` (loop status, queue counts)
- `scripts/cloud_agent.py` (writes to cloud_status.md, not here)
- `scripts/system_health_monitor.py` (watcher health)

To force a dashboard refresh:
```bash
python scripts/local_agent.py --dashboard-only --settings config/settings.json
```
