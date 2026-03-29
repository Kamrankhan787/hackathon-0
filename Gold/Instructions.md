# Setup Instructions — Gold Tier Digital FTE

Step-by-step guide to configure all Gold tier integrations.

---

## Prerequisites

- Python 3.11+
- pip
- Obsidian (for vault navigation)
- Claude Code CLI (`npm install -g @anthropic/claude-code`)
- Git Bash or WSL (on Windows)

---

## Step 1: Install Dependencies

```bash
cd "D:/hackathon 0/Digital_FTE_Tiers/Gold"
pip install -r requirements.txt
playwright install chromium
```

---

## Step 2: Create .env File

Create `Gold/.env` with your API keys:

```env
# Anthropic (required for Ralph Wiggum loop + CEO Briefing)
ANTHROPIC_API_KEY=sk-ant-...

# Gmail (inherited from Silver)
GMAIL_CREDENTIALS_PATH=./config/gmail_credentials.json
GMAIL_TOKEN_PATH=./config/gmail_token.json

# SMTP (for sending emails)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your@gmail.com
SMTP_PASSWORD=your-app-password
FROM_NAME=Digital FTE

# WhatsApp / Twilio (inherited from Silver)
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_WHATSAPP_FROM=whatsapp:+14155238886

# LinkedIn (inherited from Silver)
LINKEDIN_EMAIL=your@email.com
LINKEDIN_PASSWORD=yourpassword

# ── Gold additions ──────────────────────────────────────────

# Odoo CE
ODOO_URL=http://localhost:8069
ODOO_DB=odoo
ODOO_USER=admin
ODOO_PASSWORD=admin

# Meta / Facebook + Instagram (shared token)
FACEBOOK_PAGE_ACCESS_TOKEN=EAA...
FACEBOOK_PAGE_ID=123456789
INSTAGRAM_USER_ID=987654321

# Twitter / X API v2
TWITTER_BEARER_TOKEN=AAAA...
TWITTER_API_KEY=...
TWITTER_API_SECRET=...
TWITTER_ACCESS_TOKEN=...
TWITTER_ACCESS_TOKEN_SECRET=...
TWITTER_USER_ID=123456789
```

---

## Step 3: Configure Odoo CE

### 3a. Install Odoo CE (if not already running)

```bash
# Docker quick start
docker run -d -p 8069:8069 --name odoo odoo:17
```

Or download from https://www.odoo.com/page/download

### 3b. Create API user in Odoo

1. Log in to Odoo as admin
2. Settings → Users → Create new user
3. Assign groups: Sales / Accounting / CRM
4. Set in `.env`: `ODOO_USER=api_user`, `ODOO_PASSWORD=secure_password`

### 3c. Test Odoo connection

```bash
python mcp_servers/odoo_server.py --financial-summary
```

Expected output: JSON with `total_revenue_mtd`, `total_expenses_mtd`, etc.

---

## Step 4: Configure Meta Graph API (Facebook + Instagram)

### 4a. Create Meta App

1. Go to https://developers.facebook.com
2. Create new App → Business type
3. Add products: Facebook Login, Instagram Graph API

### 4b. Get Page Access Token

1. Tools → Graph API Explorer
2. Select your app and Facebook Page
3. Generate token with permissions:
   - `pages_read_engagement`
   - `pages_manage_posts`
   - `pages_messaging`
   - `instagram_basic`
   - `instagram_content_publish`
4. Copy to `FACEBOOK_PAGE_ACCESS_TOKEN` in `.env`

### 4c. Get Instagram User ID

```bash
curl "https://graph.facebook.com/v19.0/me/accounts?access_token=YOUR_TOKEN"
# Find ig_id in the response for your page
```

Set `INSTAGRAM_USER_ID` in `.env`.

### 4d. Test Facebook connection

```bash
python scripts/facebook_watcher.py --once --settings config/settings.json
```

---

## Step 5: Configure Twitter / X API v2

### 5a. Apply for Twitter Developer Access

1. Go to https://developer.twitter.com
2. Apply for a developer account
3. Create a project and app
4. Enable OAuth 1.0a (for write access)

### 5b. Get API Keys

Under your app settings, generate:
- API Key and Secret
- Access Token and Secret (for your account)
- Bearer Token (for read access)

Set all in `.env`.

### 5c. Get your Twitter User ID

```bash
python -c "
import tweepy, os
from dotenv import load_dotenv
load_dotenv()
client = tweepy.Client(bearer_token=os.getenv('TWITTER_BEARER_TOKEN'))
me = client.get_me()
print(f'Your user ID: {me.data.id}')
"
```

Set `TWITTER_USER_ID` in `.env`.

### 5d. Test Twitter connection

```bash
python scripts/twitter_watcher.py --once --settings config/settings.json
```

---

## Step 6: Configure Ralph Wiggum Loop

The Ralph Wiggum loop requires `ANTHROPIC_API_KEY`. With that set, it runs automatically when the scheduler starts.

Test the observe cycle:

```bash
python scripts/ralph_wiggum.py --settings config/settings.json --observe-only
```

Expected output: JSON state snapshot with queue counts and recent audit entries.

---

## Step 7: Review Guardrails

Open `config/guardrails.json` and review:

1. `financial_limit` — default $500. Increase if needed.
2. `autonomous_actions` — list of permitted autonomous actions
3. `escalation_required` — triggers that always require human review
4. `social_auto_post_enabled` — **default false** — set to true only when confident

Test guardrail check on a file:

```bash
python scripts/autonomous_responder.py --check-item vault/Needs_Action/your_item.md --settings config/settings.json
```

---

## Step 8: Register MCP Servers in Claude Code

Add to your Claude Code settings (`~/.claude/settings.json` or `.claude/settings.json` in the Gold/ folder):

```json
{
  "mcpServers": {
    "email": {
      "command": "python",
      "args": ["D:/hackathon 0/Digital_FTE_Tiers/Gold/mcp_servers/email_server.py", "--mcp"]
    },
    "linkedin": {
      "command": "python",
      "args": ["D:/hackathon 0/Digital_FTE_Tiers/Gold/mcp_servers/linkedin_server.py", "--mcp"]
    },
    "odoo": {
      "command": "python",
      "args": ["D:/hackathon 0/Digital_FTE_Tiers/Gold/mcp_servers/odoo_server.py", "--mcp"]
    },
    "social": {
      "command": "python",
      "args": ["D:/hackathon 0/Digital_FTE_Tiers/Gold/mcp_servers/social_server.py", "--mcp"]
    },
    "crm": {
      "command": "python",
      "args": ["D:/hackathon 0/Digital_FTE_Tiers/Gold/mcp_servers/crm_server.py", "--mcp"]
    }
  }
}
```

Test MCP server:

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/odoo_server.py --mcp
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/social_server.py --mcp
echo '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | python mcp_servers/crm_server.py --mcp
```

---

## Step 9: Start All Services

```bash
cd "D:/hackathon 0/Digital_FTE_Tiers/Gold"
python scripts/scheduler.py --settings config/settings.json
```

This starts:
- All poll-based watchers (Gmail, LinkedIn, Facebook, Instagram, Twitter, Odoo)
- approval_workflow.py subprocess
- autonomous_responder.py subprocess
- ralph_wiggum.py subprocess (observe-plan-act loop)
- Scheduled jobs: CEO Briefing, Business Audit, daily summary, weekly report

To verify jobs registered:

```bash
python scripts/scheduler.py --settings config/settings.json --list-jobs
```

---

## Step 10: First Run Verification

1. **Drop a test file in vault/Inbox/**
   ```bash
   # Create a test item
   cat > "vault/Inbox/[HIGH]_test_email_hello.md" << 'EOF'
   ---
   id: test_001
   source: gmail
   priority: HIGH
   confidence: 0.85
   status: inbox
   created: 2026-02-24T07:00:00+00:00
   tags: [email, high]
   ---
   Test email item for verification.
   EOF
   ```
   Within 60 seconds, Ralph Wiggum should pick it up.

2. **Force-generate CEO Briefing**
   ```bash
   python scripts/ceo_briefing.py --settings config/settings.json --force
   # Check vault/CEO_Briefings/CEO_Briefing_YYYY-MM-DD.md
   ```

3. **Force-generate Business Audit**
   ```bash
   python scripts/business_audit.py --settings config/settings.json --force
   # Check vault/Business_Audit/Audit_YYYY-MM-DD.md
   ```

4. **Verify audit_log.md captures actions**
   ```bash
   tail -30 vault/audit_log.md
   ```

5. **Check guardrails block financial actions > $500**
   - Create a test item in `/Needs_Action` with `amount: 600` and `action_type: send_invoice_reminder`
   - autonomous_responder.py should escalate it to `/Pending_Approval`
   - Check audit_log.md for `GUARDRAIL_ESCALATION` entry

---

## Troubleshooting

| Problem | Likely Cause | Fix |
|---------|-------------|-----|
| Ralph Wiggum not running | ANTHROPIC_API_KEY not set | Set in .env |
| Odoo connection failed | Odoo not running or wrong credentials | Start Odoo, check .env |
| Facebook 401 error | Token expired | Refresh in Graph API Explorer |
| Twitter 403 | Insufficient API access level | Upgrade to Elevated access |
| Guardrail always failing | Confidence score too low | Check source confidence calibration |
| CEO Briefing empty sections | Odoo not connected | Run with stub data until Odoo configured |

---

## Daily Operations

Once running, the system is largely autonomous. Daily human tasks:

1. **Morning:** Review `/Pending_Approval` queue — approve or reject drafts
2. **During day:** Monitor Dashboard.md for Ralph Wiggum alerts
3. **Monday 7AM:** Read CEO Briefing in `vault/CEO_Briefings/`
4. **Friday 5PM:** Review Business Audit in `vault/Business_Audit/`
5. **As needed:** Update `vault/Memory/memory_vault.md` with corrections

---

*Gold Tier Digital FTE Setup Guide — Version 1.0*
