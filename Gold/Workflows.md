# Workflows — Gold Tier Digital FTE

Definitions of the 10 core workflows supported by the Gold tier.

---

## Workflow 1: Inbound Email Triage → Autonomous Reply

**Trigger:** Gmail poll detects new unread email
**Actors:** `gmail_watcher.py`, `autonomous_responder.py`, `email_server.py`

```
1. gmail_watcher.py polls Gmail API (every 300s)
2. New email detected → score priority + confidence
3. Create .md task in /Inbox with YAML frontmatter
4. Append to audit_log.md
5. scheduler triggers plan_generator if complexity ≥ 3
6. autonomous_responder.py picks up item from /Needs_Action
7. Load guardrails.json → run 6 checks
8. IF all PASS:
   → call email_server.py --send with reply
   → log AUTONOMOUS_ACTION to audit_log.md
   → move to /Done
9. IF any FAIL:
   → draft reply in /Pending_Approval
   → log GUARDRAIL_ESCALATION
   → human approves → approval_workflow.py sends
```

---

## Workflow 2: Social Media Mention → Draft Reply

**Trigger:** Facebook/Instagram/Twitter watcher detects mention or comment
**Actors:** `facebook_watcher.py` / `instagram_watcher.py` / `twitter_watcher.py`, `orchestrator.py`

```
1. Social watcher polls API (every 300-600s)
2. Mention/comment detected → assess priority + confidence
3. Create .md task in /Inbox with platform tag
4. Ralph Wiggum loop picks it up in OBSERVE
5. PLAN: Claude identifies as social engagement task
6. ACT: orchestrator routes to social_server.py → draft_social_post
7. Draft saved to /Pending_Approval
8. Human reviews and approves
9. approval_workflow.py publishes via social_server.py
```

---

## Workflow 3: Invoice Overdue → Autonomous Reminder

**Trigger:** Odoo watcher detects overdue invoice
**Actors:** `odoo_watcher.py`, `autonomous_responder.py`, `email_server.py`, `crm_server.py`

```
1. odoo_watcher.py polls every 1800s
2. Invoice overdue AND amount < $500 detected
3. Create .md task in /Finance_Queue
4. autonomous_responder.py evaluates:
   - Confidence ≥ 90%? (invoice reminder template = 0.90) ✅
   - Known contact? (in CRM) ✅
   - No blocked keywords? ✅
   - Amount ≤ $500? ✅
5. IF all PASS:
   → generate reminder from template
   → email_server.py sends reminder
   → crm_server.py logs interaction
   → audit_log.md: AUTONOMOUS_ACTION
6. IF amount > $500 OR contact unknown:
   → escalate to /Pending_Approval
```

---

## Workflow 4: Monday CEO Briefing

**Trigger:** Scheduler detects Monday 7:00 AM
**Actors:** `ceo_briefing.py`, `odoo_server.py`, `social_server.py`, `anthropic` API

```
1. scheduler.py checks time every 3600s
2. Monday 7AM → triggers ceo_briefing.py
3. Gather data:
   - odoo_server.py: get_financial_summary(), get_outstanding_invoices()
   - Scan all vault queues for counts + urgent items
   - social_server.py: get_engagement_summary()
   - Parse audit_log.md for weekly action counts
   - Check Business_Audit/ for flags
4. Call Claude API (claude-sonnet-4-6) to synthesize
5. Generate structured CEO Briefing markdown
6. Save to vault/CEO_Briefings/CEO_Briefing_YYYY-MM-DD.md
7. Update Dashboard.md with briefing link
8. Log to audit_log.md
```

---

## Workflow 5: Friday Business Audit

**Trigger:** Scheduler detects Friday 5:00 PM
**Actors:** `business_audit.py`

```
1. scheduler.py checks time every 3600s
2. Friday 5PM → triggers business_audit.py
3. Audit all queues:
   - Count items per queue
   - Identify stalled (>3 days old) items
   - Identify overdue items
   - Find unanswered communications (>24h)
4. Analyze audit_log.md for past week:
   - Action counts and types
   - Autonomous vs escalated ratio
   - Error patterns
5. Scan Finance_Queue for financial anomalies
6. Generate flags (⚠️ / 🔴)
7. Save to vault/Business_Audit/Audit_YYYY-MM-DD.md
8. Flags included in next Monday's CEO Briefing
```

---

## Workflow 6: Ralph Wiggum Observe-Plan-Act Loop

**Trigger:** Continuous (every 60 seconds)
**Actors:** `ralph_wiggum.py`, `orchestrator.py`, Claude API

```
Every 60 seconds:

OBSERVE:
  - Count items in all queues
  - Identify URGENT items
  - Read orchestrator_log.md tail (last 10 lines)
  - Check Business_Audit flags
  - List pending approvals

PLAN:
  - Build state_snapshot JSON
  - POST to Claude API (claude-sonnet-4-6)
  - Claude returns: {priority_tasks, autonomous_actions, escalations, state_summary, loop_health}

ACT (for autonomous tasks only):
  - dispatch_task() → subprocess call to orchestrator.py
  - orchestrator classifies → routes to MCP server
  - Result returned to loop

EVALUATE:
  - Check success/failure for each dispatched task
  - On failure: log ERROR_ESCALATED to audit_log.md
  - Update loop health

LOG:
  - Append iteration to orchestrator_log.md
  - Update Dashboard.md Ralph Wiggum section

SLEEP until next interval
```

---

## Workflow 7: New Lead / Contact → CRM Entry

**Trigger:** Email or social mention from unknown sender
**Actors:** `gmail_watcher.py`/`facebook_watcher.py`, `orchestrator.py`, `crm_server.py`

```
1. New message from unknown sender detected
2. "unknown_sender" trigger → escalation required
3. Task created in /Needs_Action: "New contact detected"
4. Human reviews and decides to create contact
5. Human approves → orchestrator routes to CRM:
   crm_server.py: create_contact(name, email, phone)
   crm_server.py: log_interaction(contact_id, "First contact via [channel]")
   crm_server.py: create_followup(contact_id, date+7, "Follow up on initial contact")
6. CRM entry created with full contact history
7. Future interactions from same contact bypass "unknown_sender" trigger
```

---

## Workflow 8: Social Post Creation

**Trigger:** Human or Ralph Wiggum requests a social post
**Actors:** `orchestrator.py`, `social_server.py`, `approval_workflow.py`

```
1. Request for social post arrives (via orchestrator task or direct command)
2. orchestrator.py routes to social_server.py: draft_social_post(platform, content)
3. Draft saved to /Pending_Approval with:
   - action_type: social_post
   - platform: facebook/instagram/twitter
   - approved: false
4. Human reviews draft in Obsidian/text editor
5. Human sets approved: true
6. approval_workflow.py detects change
7. Routes to social_server.py: post_facebook/post_instagram/post_twitter
8. Published to platform
9. Moved to /Done with publication confirmation
10. Logged to audit_log.md
```

---

## Workflow 9: Financial Anomaly → Escalation

**Trigger:** Odoo watcher or Business Audit detects anomaly
**Actors:** `odoo_watcher.py`, `business_audit.py`, `autonomous_responder.py`

```
1. Anomaly detected:
   - Invoice > 90 days overdue, OR
   - Unusual expense amount, OR
   - Payment discrepancy
2. Task created in /Finance_Queue with priority: HIGH or URGENT
3. autonomous_responder.py evaluates:
   - "financial_above_limit" trigger → FAIL guardrail
4. Escalated to /Pending_Approval with details:
   - Amount, partner, days overdue
   - Recommended action
5. Human reviews and decides:
   - Send reminder (amount < $500) → approve
   - Contact accountant → add note, move to Needs_Action
   - Write off → approve with note
6. Action executed and logged
```

---

## Workflow 10: Error Recovery

**Trigger:** Ralph Wiggum loop detects task failure
**Actors:** `ralph_wiggum.py`, `orchestrator.py`

```
1. orchestrator.py returns {success: false, error: "..."}
2. ralph_wiggum.py evaluate() logs ERROR_ESCALATED to audit_log.md
3. On retry (second attempt):
   - Exponential backoff applied
   - Same task dispatched again
4. On 2nd failure:
   - Mark task as ERROR_ESCALATED
   - Create task in /Needs_Action: "Investigate system error: [task_id]"
   - Set loop_health to WARNING
   - Update Dashboard.md with warning
5. Human investigates orchestrator_log.md
6. Root cause fixed → remove error item from Needs_Action
7. loop_health resets to NORMAL on next successful iteration
```

---

*Gold Tier Digital FTE — 10 Core Workflows*
*All workflows respect guardrails.json limits and log to audit_log.md*
