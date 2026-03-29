# Memory Vault — Gold Tier Digital FTE

This file is loaded at startup and consulted for every triage, drafting, and autonomous decision.

---

## Communication Style

- Tone: Professional, concise, warm
- Sign-off: "Best regards, [Your Name]"
- Response target length: ≤ 150 words for standard replies
- Preferred format: Plain text email, markdown for internal docs
- Avoid: Jargon, overly formal language, promises outside scope of authority

---

## VIP Senders

| Email / Handle | Name | Priority Override | Notes |
|----------------|------|-------------------|-------|
| *(add VIP contacts here)* | | URGENT | Always reply within 1 hour |

---

## Triage Rule Overrides

| Pattern | Action | Source |
|---------|--------|--------|
| Subject contains "URGENT" | Force URGENT | Default |
| Sender in VIP list | Force HIGH | Default |
| Subject contains "invoice" | Route to Finance_Queue | Default |
| Social mention sentiment < 0 | Route to Needs_Action | Default |

---

## Autonomous Action Patterns

Patterns the AI has learned are safe to handle autonomously:

| Pattern | Template Used | Confidence Required |
|---------|--------------|-------------------|
| Meeting confirmation request | meeting_confirmation | 0.92 |
| Invoice reminder (known client, <$500) | invoice_reminder | 0.90 |
| Project status update | project_update_standard | 0.90 |
| Receipt acknowledgement | acknowledgement_receipt | 0.95 |

---

## Financial Context

- Default currency: USD
- Invoice payment terms: Net 30
- Overdue threshold: 30 days
- Alert above: $1,000 outstanding

---

## Social Media Voice

- Facebook: Professional, community-focused
- Instagram: Visual-first, behind-the-scenes friendly
- Twitter/X: Concise, industry-relevant, engage with trends

---

## Learning Log

*(Entries appended by system as patterns are confirmed)*

Format:
```
[YYYY-MM-DD] LEARNED: [description]
Source: [human correction / pattern / explicit instruction]
Applied to: [triage rules / drafting / escalation / autonomous]
```

---
