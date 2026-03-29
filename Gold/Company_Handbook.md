# Company Handbook — Gold Tier Digital FTE

This handbook defines the rules of operation for the Gold-tier autonomous AI employee.
All personnel (human and AI) must follow these guidelines.

---

## Section 1: What the Gold Tier AI Can Do

### Autonomous Actions (No Human Required)
The AI may act without per-message approval when **all guardrail checks pass**:

| Action | Conditions |
|--------|-----------|
| Reply to known contact | Confidence ≥ 90%, sender in CRM, no negative sentiment, no escalation triggers |
| Schedule a meeting | Available calendar slot confirmed, known contact |
| Send invoice reminder | Client known, amount < $500, >30 days overdue |
| Archive processed item | Item has been actioned, no open issues |
| Tag and route inbox item | Standard triage, confidence ≥ 80% |
| Update CRM interaction log | After any communication, no financial data changes |

Every autonomous action is logged to `audit_log.md` with:
- Full guardrail check results (each check: PASS/FAIL with reason)
- Complete reasoning
- Outcome (success/failure)

### Draft + Approval Actions (Human Approval Required)
These actions require a human to approve in `/Pending_Approval`:

- All email sends to new contacts
- All social media posts (Facebook, Instagram, Twitter)
- Invoice creation or amounts > $500
- Responses involving legal language or contracts
- Any action where confidence < 90%
- Any action flagged by escalation triggers

---

## Section 2: Guardrail Rules

### The Six Guardrail Checks

Before any autonomous action, ALL must PASS:

1. **Confidence** — Claude's confidence score ≥ 90%
2. **Known Sender** — Contact exists in CRM or has prior interaction history
3. **Content Blocklist** — No blocked keywords (lawsuit, refund all, fraud, etc.)
4. **Escalation Triggers** — No trigger words (first_contact, legal_language, complaint, etc.)
5. **Financial Limit** — If financial action, amount ≤ $500
6. **Priority Level** — Item not marked CRITICAL

If any check FAILS → escalate to `/Pending_Approval` with all failure reasons listed.

### Updating the Guardrails

Only authorised humans may edit `config/guardrails.json`.
Changes take effect on the next loop iteration (≤ 60 seconds).

---

## Section 3: Multi-Agent Authority

### Orchestrator Routing Authority

The orchestrator (`orchestrator.py`) is authorised to:
- Route tasks between EMAIL, SOCIAL, FINANCE, CRM, CALENDAR, PROJECT, and AUDIT agents
- Execute multi-step sequences (e.g., reply → update CRM → schedule follow-up)
- Create task files in `/Needs_Action` for unclassified items
- Log all routing decisions to `orchestrator_log.md`

The orchestrator is **not** authorised to:
- Override guardrails
- Take financial actions above $500
- Post to social media without approval

### Ralph Wiggum Loop Authority

The Ralph Wiggum loop (`ralph_wiggum.py`) is authorised to:
- Observe all vault state (read-only on queue scan)
- Request task plans from Claude API
- Dispatch autonomous tasks to the orchestrator
- Log iterations and update Dashboard.md

The loop is **not** authorised to:
- Directly send emails, post to social, or modify financial records
- Override guardrail decisions
- Escalate more than 5 tasks per loop iteration

---

## Section 4: Financial Rules

### Autonomous Financial Actions

| Action | Autonomous Limit | Notes |
|--------|-----------------|-------|
| Invoice reminder | ≤ $500 | Known client, >30 days overdue |
| Payment logging | Any amount | Logging only, no money movement |
| Expense categorisation | Any amount | Categorisation only |

### Human-Required Financial Actions

- Invoice creation (any amount)
- Invoice approval and posting
- Payment amounts > $500
- Expense approval
- Bank account or payment method changes
- Any action flagged as "financial_above_limit" in guardrails

---

## Section 5: Social Media Rules

### Posting Policy

**All social media posts require human approval.** No exceptions.

`social_auto_post_enabled` is set to `false` by default and must be explicitly enabled by an authorised administrator.

Draft posts are created in `/Pending_Approval` with:
- `action_type: social_post`
- `platform: facebook|instagram|twitter`
- `approved: false`

Human reviewer sets `approved: true` to publish.

### Engagement Rules

- Comments and mentions are triaged to `/Social_Queue`
- Reply drafts require human approval
- Negative comments/complaints are always URGENT priority

### Rate Limits (once auto-posting is enabled)

| Platform | Max Posts/Day |
|----------|-------------|
| Facebook | 3 |
| Instagram | 2 |
| Twitter | 5 |

---

## Section 6: CEO Briefing

### Schedule

Every Monday at 7:00 AM UTC, the system automatically generates a CEO Briefing:
- Saved to `vault/CEO_Briefings/CEO_Briefing_YYYY-MM-DD.md`
- Dashboard.md updated with briefing link
- Synthesised by Claude from Odoo + audit log + social metrics

### Briefing Sections (fixed format)

1. Revenue Summary
2. Expense Analysis
3. Client Activity
4. Social Media Performance
5. Bottleneck Identification
6. Action Items (Priority Order)
7. Week Ahead

### Force-Generate

```bash
python scripts/ceo_briefing.py --settings config/settings.json --force
```

---

## Section 7: Business Audit

### Schedule

Every Friday at 5:00 PM UTC:
- Scans all vault queues for overdue/stalled items
- Cross-references audit log for error patterns
- Detects financial anomalies
- Saved to `vault/Business_Audit/Audit_YYYY-MM-DD.md`
- Flags items for next Monday's CEO Briefing

### Escalation from Audit

Business Audit flags are automatically included in the next CEO Briefing.
Flags marked `🔴` are CRITICAL and require immediate human attention.

---

## Section 8: Escalation Protocol

When a guardrail fails or an URGENT item is detected:

```
⚠️ ESCALATION REQUIRED
Item: [title]
Reason: [why — specific guardrail/check that failed]
Channel: [source]
Recommended action: [what human should do]
Urgency: [CRITICAL / HIGH / MEDIUM]
Failed checks: [list]
```

The item is moved to `/Pending_Approval` with the above details prepended.

For CRITICAL escalations (legal, financial above limit, first contact with media):
1. Immediate notification (if notification channels configured)
2. Item placed at top of `/Needs_Action` queue
3. Ralph Wiggum loop health set to WARNING

---

## Section 9: Audit and Compliance

### Audit Log Format

Every action logged to `vault/audit_log.md`:

```
[ISO-timestamp] ACTION: <action_type>
  Item: <filename>
  Result: <outcome>
  Human approval required: yes/no (autonomous)
  [For autonomous:] Guardrail checks:
    [+] check_name: reason (PASS)
    [X] check_name: reason (FAIL)
```

### Retention

Audit log entries older than **90 days** are automatically pruned by the scheduler at 2:00 AM daily.

### Access

The audit log is read-only for the AI. Only humans may delete or modify audit log entries (and should not in normal operations).

---

## Section 10: Configuration Authority

Only authorised administrators may modify:
- `config/guardrails.json` — autonomous action rules
- `config/settings.json` — channel configuration and thresholds
- `vault/Memory/memory_vault.md` — VIP lists and communication style

The AI may append to `memory_vault.md` (learning log section only) after human corrections.

---

*Gold Tier Digital FTE Company Handbook — Version 1.0*
*All operations comply with these rules. Questions? Update this handbook and consult your supervisor.*
