# Platinum Tier — Automation Workflows

All workflows are event-driven and run through the dual-agent architecture.

---

## Workflow 1: Inbound Email Processing

**Trigger:** Gmail watcher (`cloud_gmail_watcher.py`) detects new email

**Flow:**
```
Gmail Inbox
  → cloud_gmail_watcher.py polls every 60s
  → New email detected (not in .seen_gmail.json)
  → Cloud Agent: classify(priority, category, confidence)
  → If confidence ≥ 85%:
      → Auto-triage to correct queue folder
      → Generate draft reply if needed → vault/Pending_Approval/email/
  → If confidence < 85%:
      → Save to vault/Needs_Action/email/ with escalation note
  → Log to vault/audit_log.md
  → Sync vault via vault_sync.py
  ↓
  Local Agent (next loop):
  → Detects approved item in vault/Pending_Approval/email/
  → Runs 10 security guardrail checks
  → Executes send via email_server.py
  → Moves to vault/Done/
  → Logs result
```

---

## Workflow 2: WhatsApp Message Processing

**Trigger:** WhatsApp webhook (`scripts/whatsapp_handler.py`) receives message

**Flow:**
```
Twilio webhook → whatsapp_handler.py
  → Save to vault/Inbox/whatsapp/
  → Sync to cloud via vault_sync.py
  ↓
  Cloud Agent:
  → Draft reply → vault/Pending_Approval/whatsapp/
  → Tag: action_type: whatsapp_send, approved: false
  ↓
  Human reviews and sets approved: true
  ↓
  Local Agent:
  → Detects approval
  → Runs guardrail checks (whatsapp_requires_local: true)
  → Sends via whatsapp_server.py
  → Logs and archives
```

---

## Workflow 3: Stripe Payment Processing

**Trigger:** Stripe webhook or manual payment request task

**Flow:**
```
Payment request arrives in vault/Inbox/finance/
  ↓
  Cloud Agent:
  → Classify as FINANCE/payment
  → If amount ≤ $200: tag autonomous: true
  → If amount > $200: tag autonomous: false, escalate to Needs_Action
  ↓
  Local Agent (for autonomous ≤ $200):
  → Run security guardrail checks (10 checks)
  → Check: stripe_auto_approve_max not exceeded
  → Process via payment_processor.py → stripe_server.py
  → Log payment result to audit_log.md
  → Move to Done/
  ↓
  For amounts > $200:
  → Human reviews in Needs_Action/finance/
  → Sets approved: true
  → Local Agent executes and logs
```

---

## Workflow 4: Social Media Post Approval

**Trigger:** Cloud Agent drafts a social post

**Flow:**
```
Cloud Agent identifies social posting opportunity
  → draft_social_post via social_server.py
  → Saves to vault/Pending_Approval/social/
  → action_type: social_post, approved: false
  ↓
  Sync to local vault
  ↓
  Human reviews draft in vault/Pending_Approval/social/
  → Sets approved: true
  ↓
  Local Agent:
  → Detects approval
  → Checks social_auto_post_enabled (must be true for autonomous)
  → Posts via social_server.py (Facebook/Instagram/Twitter) or linkedin_server.py
  → Logs result
  → Archives to Done/
```

---

## Workflow 5: CEO Briefing Generation

**Trigger:** Monday 7:00 AM (cloud_scheduler.py)

**Flow:**
```
cloud_scheduler.py triggers ceo_briefing.py
  → Collects data:
      - Queue counts from all vault folders
      - Odoo financial summary (last 7 days)
      - Audit log summary (last 7 days)
      - Social metrics (last 7 days)
      - Open escalations from Needs_Action/
  → Calls Claude API with CEO Briefing Prompt
  → Saves to vault/CEO_Briefings/CEO_Briefing_YYYY-MM-DD.md
  → Syncs to local vault
  → Optional: emails briefing to CEO address
```

---

## Workflow 6: Business Audit

**Trigger:** Friday 5:00 PM (cloud_scheduler.py)

**Flow:**
```
cloud_scheduler.py triggers business_audit.py
  → Scans all vault queues for:
      - Stale items (>48h in Needs_Action)
      - Unanswered messages (>24h)
      - Overdue invoices from Odoo
      - Stalled projects
      - Guardrail failures (from audit_log.md)
  → Generates structured audit report with ⚠️ / 🔴 flags
  → Saves to vault/Business_Audit/Audit_YYYY-MM-DD.md
  → Syncs to local vault
```

---

## Workflow 7: System Health Monitoring

**Trigger:** Every 5 minutes (system_health_monitor.py)

**Flow:**
```
system_health_monitor.py checks:
  → Last heartbeat of each watcher (gmail, social, whatsapp, filesystem)
  → Agent loop health (cloud_status.md, Dashboard.md last update)
  → Vault sync status (last successful sync)
  → Disk space and log file sizes
  ↓
  If any watcher exceeds warning_threshold (10 min):
  → Write ⚠️ to vault/Updates/health_status.md
  → Attempt safe restart if restart_on_failure: true
  ↓
  If exceeds critical_threshold (30 min):
  → Write 🔴 to health_status.md
  → Create URGENT task in vault/Needs_Action/
  → Alert human via WhatsApp (if configured)
```

---

## Workflow 8: Vault Synchronisation

**Trigger:** Every 60 seconds (vault_sync.py daemon)

**Flow:**
```
vault_sync.py:
  → git pull --rebase origin main (get remote changes)
  → If conflict: apply recovery strategy (keep local for In_Progress, remote for Inbox)
  → git add . (staged changes only, excluding: .env, tokens, logs, creds)
  → git commit -m "vault sync: <timestamp> [cloud|local]"
  → git push origin main
  → Log result to vault/Updates/sync_log.md
  ↓
  On sync failure (after max_retries):
  → Write error to sync_log.md
  → Create task in vault/Needs_Action/ for human to investigate
```

---

## Workflow 9: Task Claiming (Race Condition Prevention)

**Trigger:** Both agents start processing simultaneously

**Flow:**
```
Agent reads file from Inbox or Pending_Approval
  ↓
  agent_coordination.py:
  → Attempt atomic move: rename(task.md → In_Progress/[agent_id]/task.md)
  → If rename succeeds: agent owns the task
  → If rename fails (file already moved): another agent claimed it — skip
  ↓
  Agent processes the claimed task
  → On completion: move to Done/ or back to Needs_Action on failure
  → Remove from In_Progress/[agent_id]/
```

---

## Workflow 10: Executive Autonomy (Proactive Outreach)

**Trigger:** Cloud Agent detects missed milestone or overdue follow-up

**Flow:**
```
Cloud Agent scans CRM and Active_Projects folders
  → Identifies: contact not heard from in >7 days, project update overdue, invoice unpaid >30 days
  ↓
  Generates proactive outreach draft:
  → Draft email/WhatsApp/LinkedIn message
  → Tags: autonomous: false (always requires approval for first contact)
  → Saves to vault/Pending_Approval/
  ↓
  Human reviews and approves
  ↓
  Local Agent sends and logs
```
