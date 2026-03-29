# Guardrails Reference — Gold Tier Digital FTE

Human-readable summary of `config/guardrails.json`.

---

## Autonomous Actions Permitted

The AI may take the following actions **without per-message human approval**:

| Action | Condition |
|--------|-----------|
| Reply to known contact | Confidence ≥ 90%, contact in CRM, no negative sentiment |
| Schedule meeting | Slot available in calendar, known contact |
| Post approved social content | Pre-approved template, social_auto_post_enabled = true |
| Send invoice reminder | Invoice overdue, amount < $500, known client |
| Archive processed item | Item marked done, no escalation flags |
| Tag and route inbox item | Standard triage, confidence ≥ 80% |
| Update CRM interaction log | After any contact, no financial data |

---

## Always Escalate to Human

The following **always require human approval** regardless of confidence:

- First contact with unknown sender
- Legal language detected (contract, NDA, lawsuit, court)
- Negative/complaint tone detected
- Financial action above **$500**
- Media or press inquiry
- Sensitive topics (personal data, refunds, complaints)
- Unknown action type

---

## Financial Limits

| Limit | Value |
|-------|-------|
| Autonomous invoice reminder max | $500 |
| Autonomous payment logging | Any amount (logging only) |
| Invoice creation | Requires human approval |
| Expense approval | Requires human approval above $500 |

---

## Social Media Rules

- `social_auto_post_enabled: false` — all posts require approval
- Posts drafted to `/Pending_Approval` with `action_type: social_post`
- Engagement replies (comments, mentions) drafted, not sent autonomously
- Twitter: max 5 tweets/day even when approved

---

## Rate Limits

| Action Type | Limit |
|-------------|-------|
| Autonomous actions total | 20/hour |
| Emails | 10/hour |
| Social posts | 0/day (all require approval) |
| Financial operations | 5/day |

---

## Audit Requirements

Every autonomous action logs:
1. Timestamp
2. Action type
3. Guardrail check results (PASS/FAIL for each rule)
4. Full reasoning
5. Outcome (success/failure/escalated)

---

*Last updated: auto-generated from guardrails.json*
