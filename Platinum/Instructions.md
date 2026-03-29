# Platinum Tier — Setup Instructions

Follow these steps in order. Complete each phase before moving to the next.

---

## Phase 0: Prerequisites

Before starting Platinum setup, confirm:
- [ ] Gold tier has been running stably for 30+ days
- [ ] Autonomous response accuracy is consistently above 90%
- [ ] You have a cloud VPS (Ubuntu 22.04+ recommended, 2 CPU / 4GB RAM minimum)
- [ ] Git repository set up for vault sync (private repo recommended)
- [ ] Stripe account with API keys available
- [ ] All Gold tier API credentials still working

---

## Phase 1: Environment Setup

### 1.1 Install Dependencies

```bash
# On both cloud VPS and local workstation:
cd Platinum/
pip install -r requirements.txt
playwright install chromium
```

### 1.2 Configure Environment Variables

Create `.env` in the Platinum/ directory:

```bash
# Core AI
ANTHROPIC_API_KEY=sk-ant-...

# Gmail SMTP
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your@gmail.com
SMTP_PASSWORD=your_app_password
FROM_NAME=Your Name

# Gmail API (for reading)
GMAIL_TOKEN_PATH=./config/gmail_token.json

# WhatsApp / Twilio
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_WHATSAPP_NUMBER=whatsapp:+14155238886

# LinkedIn
LINKEDIN_EMAIL=your@email.com
LINKEDIN_PASSWORD=your_password
LINKEDIN_SESSION_PATH=./config/linkedin_session.json

# Twitter / X
TWITTER_BEARER_TOKEN=...
TWITTER_API_KEY=...
TWITTER_API_SECRET=...
TWITTER_ACCESS_TOKEN=...
TWITTER_ACCESS_SECRET=...

# Facebook / Instagram
FACEBOOK_PAGE_ACCESS_TOKEN=...
FACEBOOK_PAGE_ID=...
INSTAGRAM_BUSINESS_ID=...

# Odoo
ODOO_URL=http://localhost:8069
ODOO_DB=your_database
ODOO_USER=admin
ODOO_PASSWORD=admin

# Stripe
STRIPE_SECRET_KEY=sk_live_...
STRIPE_WEBHOOK_SECRET=whsec_...

# Vault Sync (set in config/sync.json)
# GIT_REMOTE_URL, GIT_BRANCH configured there
```

### 1.3 Configure Vault Sync

Edit `config/sync.json`:
```json
{
  "remote_url": "git@github.com:yourorg/fte-vault.git",
  "branch": "main",
  "sync_interval_seconds": 60
}
```

### 1.4 Initialise Git Vault

```bash
cd vault/
git init
git remote add origin git@github.com:yourorg/fte-vault.git
git add .
git commit -m "Initial Platinum vault setup"
git push -u origin main
```

---

## Phase 2: MCP Server Testing

Test each MCP server before starting the agents:

```bash
# Email
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/email_server.py --mcp

# LinkedIn
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/linkedin_server.py --mcp

# Odoo
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/odoo_server.py --mcp

# Stripe
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/stripe_server.py --mcp

# CRM
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/crm_server.py --mcp
```

Each should return a JSON list of tools. If any server fails, check the `.env` configuration for that service.

---

## Phase 3: Security Configuration

### 3.1 Review Guardrails

Open `config/guardrails.json` and verify:
- `financial_limit_usd: 500` — maximum autonomous Odoo action
- `stripe_auto_approve_max: 200` — maximum autonomous Stripe charge
- `auto_post_enabled: false` — all social posts require human approval
- Rate limits are appropriate for your business volume

### 3.2 Test Security Enforcer

```bash
python scripts/security_enforcer.py --test --settings config/settings.json
```

This runs all 10 checks against a safe test payload. All checks should PASS.

---

## Phase 4: Agent Coordination Setup

### 4.1 Test Agent Coordination

```bash
# Create a test task in Inbox
python scripts/agent_coordination.py --test --settings config/settings.json
```

### 4.2 Verify Vault Sync

```bash
python scripts/vault_sync.py --status --settings config/settings.json
```

Should show: `Vault sync: OK | Branch: main | Last sync: <timestamp>`

---

## Phase 5: Starting the Agents

### 5.1 Start Cloud Agent (on VPS)

```bash
# As a background service (systemd recommended):
python scripts/cloud_scheduler.py --settings config/settings.json

# Or with nohup for quick testing:
nohup python scripts/cloud_scheduler.py --settings config/settings.json > logs/cloud.log 2>&1 &
```

### 5.2 Start Local Agent (on workstation)

```bash
python scripts/local_scheduler.py --settings config/settings.json
```

### 5.3 Verify Both Agents Are Running

Check `vault/Updates/cloud_status.md` — cloud agent updates this every loop.
Check `vault/Dashboard.md` — local agent updates this every loop.

---

## Phase 6: System Health Monitoring

```bash
# Run one-time health check
python scripts/system_health_monitor.py --once --settings config/settings.json

# Start continuous health monitoring
python scripts/system_health_monitor.py --settings config/settings.json
```

---

## Phase 7: Run Demo Scenario

Verify the full system works end-to-end:

```bash
python scripts/demo_scenario.py --settings config/settings.json
```

This creates test tasks across all queues and verifies that both agents pick them up correctly.

---

## Ongoing Maintenance

| Task | Frequency | Command |
|------|-----------|---------|
| Check health | Daily | `python scripts/system_health_monitor.py --once` |
| Review audit log | Weekly | `cat vault/audit_log.md \| tail -100` |
| Check CEO briefing | Monday | `cat vault/CEO_Briefings/CEO_Briefing_$(date +%Y-%m-%d).md` |
| Review business audit | Friday | `cat vault/Business_Audit/Audit_$(date +%Y-%m-%d).md` |
| Sync vault manually | As needed | `python scripts/vault_sync.py --push` |
| Update guardrails | As needed | Edit `config/guardrails.json` |
