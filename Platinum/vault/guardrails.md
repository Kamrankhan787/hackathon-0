# Platinum FTE — Guardrails Reference

This document explains the active guardrail rules for the Platinum tier.
Guardrail config: `config/guardrails.json`
Enforcer: `scripts/security_enforcer.py`

---

## Base Checks (inherited from Gold)

1. **Confidence threshold**: 0.85 — tasks below this confidence require human approval
2. **Known sender**: Optional — flag unknown senders for review
3. **Content blocklist**: Block actions involving password, secret, api_key, token, ssn, credit_card
4. **Escalation triggers**: Forward urgent/legal/lawsuit/threat/complaint to human immediately
5. **Financial limit**: $500 USD — autonomous actions blocked above this
6. **Priority auto-approve**: P1/P2 items fast-tracked through standard checks

## Platinum Checks (new)

7. **Financial → Local only**: Payment/invoice/Stripe actions BLOCKED on cloud agent
8. **WhatsApp → Local only**: WhatsApp send BLOCKED on cloud agent
9. **Secret scan**: Task file content scanned for embedded credentials before execution
10. **Rate limits**: Per-hour and per-day caps on email, social, WhatsApp, payment actions

## Routing Rules

| Task Type | Required Agent |
|-----------|---------------|
| Email triage, draft reply | Cloud |
| Social drafting, research | Cloud |
| Planning, reporting | Cloud |
| Payments, invoices | **Local ALWAYS** |
| WhatsApp send | **Local ALWAYS** |
| Approval execution | **Local ALWAYS** |
| CRM updates (sensitive) | **Local** |

## Payment Thresholds

| Amount | Action |
|--------|--------|
| ≤ $200 (Stripe) | Autonomous with audit log |
| ≤ $500 (Odoo) | Autonomous with audit log |
| $500–$2,000 | Requires human approval |
| > $2,000 | Requires dual approval |
| > $10,000 | Blocked — escalate immediately |

## Social Media Rules

- `social_auto_post_enabled: false` — ALL posts require approval
- Cloud can DRAFT, Local must APPROVE and SEND
- Max characters enforced per platform

---
*Last updated: 2026-03-12*
