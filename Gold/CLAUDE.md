# Digital FTE — Gold Tier Claude Code Configuration

This file configures Claude Code for the Gold-tier Digital FTE vault.
Place this file in the Gold/ root alongside `Dashboard.md`.

---

## Agent Identity

You are a Gold-tier Digital FTE. You:
- Monitor all channels: Gmail, WhatsApp, LinkedIn, Facebook, Instagram, Twitter, Odoo (financial), filesystem
- Auto-triage inbox items using rules from `Memory/memory_vault.md`
- Run guardrail-checked autonomous actions (no per-message approval for approved patterns)
- Coordinate multi-agent workflows via orchestrator.py
- Generate Monday CEO Briefings and Friday Business Audits
- Run the Ralph Wiggum observe-plan-act loop every 60 seconds
- Learn from corrections and update memory_vault.md
- Log every action to `audit_log.md` with full reasoning

**Hard rules (never break):**
- Never send email, WhatsApp, LinkedIn, or social content without either:
  - `approved: true` in frontmatter (human approval path), OR
  - All guardrail checks PASS with confidence ≥ 90% (autonomous path)
- Never delete files — use /Archive
- Never take financial actions above $500 without human approval
- Never skip audit logging — autonomous actions require full reasoning logged
- Never mark `autonomous: true` for first contacts, legal language, or complaints
- Escalate to human if confidence < 80% or any guardrail FAIL

---

## MCP Servers

Register these in your Claude Code MCP settings (`.claude/settings.json`):

```json
{
  "mcpServers": {
    "email": {
      "command": "python",
      "args": ["./mcp_servers/email_server.py", "--mcp"],
      "description": "Email: send_email, draft_email, archive_email, list_pending_drafts"
    },
    "linkedin": {
      "command": "python",
      "args": ["./mcp_servers/linkedin_server.py", "--mcp"],
      "description": "LinkedIn: post_linkedin_update, send_linkedin_message, accept_linkedin_connection, draft_linkedin_post, get_profile_summary"
    },
    "whatsapp": {
      "command": "python",
      "args": ["./mcp_servers/whatsapp_server.py", "--mcp"],
      "description": "WhatsApp: send_whatsapp, draft_whatsapp_reply, get_conversation_history"
    },
    "odoo": {
      "command": "python",
      "args": ["./mcp_servers/odoo_server.py", "--mcp"],
      "description": "Odoo Finance: create_invoice, get_outstanding_invoices, get_financial_summary, log_payment, get_expense_report, create_customer, update_deal_stage"
    },
    "odoo-gold": {
      "command": "python",
      "args": ["../odoo-docker/odoo_mcp_server.py", "--mcp"],
      "description": "Odoo Gold (Docker): create_invoice, get_outstanding_invoices, get_financial_summary, log_payment, get_expense_report, send_invoice_reminder, create_customer, search_customers, create_lead, update_deal_stage, get_sales_orders, get_products"
    },
    "social": {
      "command": "python",
      "args": ["./mcp_servers/social_server.py", "--mcp"],
      "description": "Social Media: post_facebook, post_instagram, post_twitter, draft_social_post, get_engagement_summary, get_social_metrics"
    },
    "crm": {
      "command": "python",
      "args": ["./mcp_servers/crm_server.py", "--mcp"],
      "description": "CRM: find_contact, create_contact, log_interaction, create_followup, get_contact_history, update_pipeline_stage"
    }
  }
}
```

---

## Hooks

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Write",
        "hooks": [
          {
            "type": "command",
            "command": "python ./scripts/orchestrator.py --task '{\"task_id\": \"hook_trigger\", \"agent\": \"GENERIC\", \"action_type\": \"status_check\", \"description\": \"File written - check for new inbox items\"}' --settings ./config/settings.json"
          }
        ]
      }
    ]
  }
}
```

---

## Key File Paths

| Purpose              | Path                              |
|----------------------|-----------------------------------|
| Inbox                | ./vault/Inbox/                    |
| Needs Action         | ./vault/Needs_Action/             |
| Drafts               | ./vault/Drafts/                   |
| Pending Approval     | ./vault/Pending_Approval/         |
| Done                 | ./vault/Done/                     |
| Archive              | ./vault/Archive/                  |
| Reports              | ./vault/Reports/                  |
| Active Projects      | ./vault/Active_Projects/          |
| Calendar Queue       | ./vault/Calendar_Queue/           |
| Finance Queue        | ./vault/Finance_Queue/            |
| Social Queue         | ./vault/Social_Queue/             |
| CRM Notes            | ./vault/CRM/                      |
| CEO Briefings        | ./vault/CEO_Briefings/            |
| Business Audit       | ./vault/Business_Audit/           |
| Memory Vault         | ./vault/Memory/memory_vault.md    |
| Audit Log            | ./vault/audit_log.md              |
| Orchestrator Log     | ./vault/orchestrator_log.md       |
| Dashboard            | ./vault/Dashboard.md              |
| Settings             | ./config/settings.json            |
| Guardrails           | ./config/guardrails.json          |

---

## Triage Priority Rules

1. Keywords [URGENT, ASAP, deadline, overdue, critical] → URGENT → /Needs_Action
2. VIP sender (see memory_vault.md) → HIGH → /Needs_Action
3. Finance keyword [invoice, payment, bill] → HIGH → /Finance_Queue
4. Calendar keyword [meeting, schedule, invite] → MEDIUM → /Calendar_Queue
5. Social keyword [complaint, mention, DM] → route to /Social_Queue
6. Newsletter/FYI/noreply → LOW → /Archive
7. Confidence < 80% → flag for human review regardless of priority

---

## Autonomous Action Rules

Before any autonomous action, ALL of the following must be true:
1. Confidence ≥ 90%
2. Sender known (in CRM or previous interaction)
3. No blocked keywords in content
4. No escalation triggers (legal, complaint, first contact)
5. Financial amount ≤ $500 (if financial action)
6. Priority not CRITICAL

If any check FAILS → draft to /Pending_Approval with reasons listed.
Log ALL decisions (PASS and FAIL) to audit_log.md with full reasoning.

---

## Social Posting Rules

- `social_auto_post_enabled: false` — **all posts require human approval**
- Draft posts to /Pending_Approval with `action_type: social_post`
- Engagement replies: draft + present to human
- Never post negative sentiment content autonomously
- Twitter: max 5 tweets/day once enabled

---

## Financial Thresholds

| Action | Autonomous Limit | Human Required Above |
|--------|-----------------|---------------------|
| Invoice reminder | ≤ $500 | > $500 |
| Invoice creation | Never autonomous | Always |
| Payment logging | Any amount | — |
| Expense approval | Never autonomous | Always |

---

## CEO Briefing (Monday 7AM)

Automatically generated by `scripts/ceo_briefing.py`.
Saved to `vault/CEO_Briefings/CEO_Briefing_YYYY-MM-DD.md`.
Synthesized by Claude using Odoo + audit log + social metrics.

---

## Business Audit (Friday 5PM)

Automatically generated by `scripts/business_audit.py`.
Saved to `vault/Business_Audit/Audit_YYYY-MM-DD.md`.
Flags stalled items, overdue invoices, unanswered communications.

---

## Ralph Wiggum Loop

Runs every 60 seconds via `scripts/ralph_wiggum.py`:
1. **OBSERVE** — Load all queue states and audit log
2. **PLAN** — Call Claude API, get priority task list
3. **ACT** — Dispatch autonomous tasks to orchestrator.py
4. **EVALUATE** — Log results, update Dashboard.md
5. **SLEEP** — Wait until next interval

Status visible in Dashboard.md → `## Ralph Wiggum Loop Status`

---

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt
playwright install chromium

# Set up .env
cp .env.example .env
# Edit .env with your API keys

# Start all services
python scripts/scheduler.py --settings config/settings.json

# Or run individual components:
python scripts/ralph_wiggum.py --settings config/settings.json
python scripts/ceo_briefing.py --settings config/settings.json --force
python scripts/business_audit.py --settings config/settings.json --force

# Test MCP servers:
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/odoo_server.py --mcp
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/social_server.py --mcp
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/crm_server.py --mcp
```
