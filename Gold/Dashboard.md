# Dashboard — Gold Tier Digital FTE

*Last updated: auto-updated by Ralph Wiggum loop*

---

## System Status

| Component | Status |
|-----------|--------|
| Ralph Wiggum Loop | ⏳ Starting |
| Autonomous Responder | ⏳ Starting |
| Approval Workflow | ⏳ Starting |
| Scheduler | ⏳ Starting |
| Odoo Connection | 🔴 Not configured |
| Facebook | 🔴 Not configured |
| Instagram | 🔴 Not configured |
| Twitter | 🔴 Not configured |

---

## Inbox Overview

| Queue | Items | Urgent |
|-------|-------|--------|
| /Inbox | 0 | 0 |
| /Needs_Action | 0 | 0 |
| /Pending_Approval | 0 | 0 |
| /Finance_Queue | 0 | 0 |
| /Social_Queue | 0 | 0 |
| /Calendar_Queue | 0 | 0 |
| /Active_Projects | 0 | 0 |

---

## Financial KPIs

| Metric | Value |
|--------|-------|
| Revenue MTD | — |
| Expenses MTD | — |
| Net Profit MTD | — |
| Outstanding Invoices | — |
| Overdue Invoices | — |

*Updated by CEO Briefing every Monday 7AM*
*Run `python mcp_servers/odoo_server.py --financial-summary` for live data*

---

## Social Media Metrics

| Platform | Metric | Value |
|----------|--------|-------|
| Facebook | Reach (7d) | — |
| Facebook | Engagement | — |
| Instagram | Followers | — |
| Instagram | Posts | — |
| Twitter | Followers | — |
| Twitter | Mentions (7d) | — |

*Run `python mcp_servers/social_server.py --engagement-summary` for live data*

---

## Ralph Wiggum Loop Status

⏳ **Loop Health:** NOT STARTED
**Last Run:** Never
**Iteration:** #0
**Summary:** Loop not yet running — start with `python scripts/scheduler.py`

---

## Latest CEO Briefing

*No briefing generated yet. Next: Monday 7:00 AM*
*Force generate: `python scripts/ceo_briefing.py --force`*

---

## Latest Business Audit

*No audit generated yet. Next: Friday 5:00 PM*
*Force generate: `python scripts/business_audit.py --force`*

---

## Automation Metrics

| Metric | Value |
|--------|-------|
| Total autonomous actions | 0 |
| Total escalations | 0 |
| Autonomous ratio | — |
| Errors escalated | 0 |

*See `vault/.autonomous_metrics.json` for live metrics*

---

## Quick Actions

```bash
# Generate CEO Briefing now
python scripts/ceo_briefing.py --settings config/settings.json --force

# Run Business Audit now
python scripts/business_audit.py --settings config/settings.json --force

# Observe current state (Ralph Wiggum)
python scripts/ralph_wiggum.py --settings config/settings.json --observe-only

# Check orchestrator status
python scripts/orchestrator.py --settings config/settings.json --status

# Test autonomous responder guardrails
python scripts/autonomous_responder.py --check-item vault/Needs_Action/your_item.md

# Poll all channels once
python scripts/facebook_watcher.py --once --settings config/settings.json
python scripts/instagram_watcher.py --once --settings config/settings.json
python scripts/twitter_watcher.py --once --settings config/settings.json
python scripts/odoo_watcher.py --once --settings config/settings.json
```

---

*Gold Tier Digital FTE — Full autonomous operation with guardrails*
*Powered by Claude Sonnet 4.6 + Odoo + Meta Graph API + Twitter API v2*
