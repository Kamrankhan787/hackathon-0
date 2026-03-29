# 🥈 Silver Tier — Setup Instructions

---

## Prerequisites Checklist

- [ ] Bronze Tier fully operational for 7+ days
- [ ] Bronze audit_log.md reviewed — no recurring errors
- [ ] API keys available for additional channels (Slack, Teams, etc.)
- [ ] Claude Code updated to latest version

---

## Step 1 — Extend the Vault Structure

Add the following new folders to your existing Obsidian vault:

```
/Active_Projects    — Projects currently in flight
/Drafts             — AI-generated response drafts awaiting approval
/Calendar_Queue     — Meeting requests and scheduling items
/Finance_Queue      — Invoices, expenses, financial documents
/Templates          — Reusable templates and recurring pattern definitions
/Memory             — Context memory and learned preferences
```

Create `memory_vault.md` inside `/Memory` with initial sections:
- VIP Senders
- Triage Rules
- Communication Style Preferences
- Recurring Patterns
- Project Keywords

---

## Step 2 — Update settings.json

```json
{
  "vault_path": "./",
  "tier": "silver",
  "human_approval_required": {
    "triage": false,
    "response_sending": true,
    "file_deletion": true,
    "external_api_calls": true
  },
  "channels": {
    "email": true,
    "slack": true,
    "teams": false,
    "filesystem": true
  },
  "memory_vault": "./Memory/memory_vault.md",
  "triage_confidence_threshold": 0.80,
  "notification_enabled": true,
  "auto_triage_enabled": true
}
```

---

## Step 3 — Connect Slack Integration

1. Go to api.slack.com → Create a new App.
2. Enable permissions: `channels:history`, `channels:read`, `users:read`.
3. Install app to workspace and copy the Bot Token.
4. Add to your project `.env` file:
   ```
   SLACK_BOT_TOKEN=xoxb-your-token-here
   SLACK_CHANNEL_IDS=C0123456789,C0987654321
   ```
5. Install dependency: `pip install slack-sdk`
6. Configure `slack_watcher.py` with your channel IDs.

---

## Step 4 — Populate memory_vault.md

Seed initial preferences manually:

```markdown
## VIP Senders
- boss@company.com → Always HIGH priority
- client-name@domain.com → Always HIGH priority

## Communication Style
- Tone: Professional but friendly
- Length: Concise (under 150 words preferred)
- Sign-off: "Best regards, [Name]"
- Avoid: Passive voice, filler phrases like "I hope this email finds you well"

## Initial Triage Rules
- Subject contains "invoice" → Finance_Queue, HIGH
- Subject contains "FYI" and no deadline → LOW
- From @newsletter domains → AUTO-ARCHIVE
```

---

## Step 5 — Enable Auto-Triage

1. Open Claude Code and run the initialization prompt from `Prompts.md` (Section 1).
2. Test auto-triage with 5 sample items from `/Inbox`.
3. Review triage results and note any overrides.
4. Update `memory_vault.md` with corrections.
5. Run triage again — verify accuracy improves.

---

## Step 6 — Set Up Response Drafting

1. Identify 3 past emails you'd like the AI to learn from.
2. Add them to `/Memory/Style_Examples/` as `.md` files.
3. Run the Context Memory Update prompt (Section 5 of Prompts.md).
4. Test: pick one `/Needs_Action` item and run the Response Drafting prompt.
5. Review the draft — edit and note what changed.
6. Feed corrections back via the Memory Update prompt.

---

## Step 7 — Schedule Weekly Reports

Add to your scheduler:
```bash
# Every Monday at 7:00 AM
0 7 * * 1 python3 /path/to/weekly_report.py >> /path/to/reports.log 2>&1
```

---

## Validation Checklist

- [ ] Multi-channel monitoring detects items from at least 2 channels
- [ ] Auto-triage correctly categorizes 8/10 test items
- [ ] Response draft generated and saved to /Drafts
- [ ] memory_vault.md updated after session
- [ ] Weekly report generated and saved to /Reports
- [ ] Dashboard reflects all new queues (Calendar, Finance, Drafts)

---

## Troubleshooting

| Issue                          | Solution                                                          |
|--------------------------------|-------------------------------------------------------------------|
| Slack not detecting messages   | Check Bot Token permissions; verify channel IDs in settings      |
| Auto-triage too aggressive     | Lower confidence threshold or add exclusion rules to memory vault |
| Draft quality poor             | Add more style examples to /Memory/Style_Examples                 |
| memory_vault.md not updating   | Check that session-end memory update prompt is running            |
| Duplicate items across channels| Ensure deduplication logic uses Message-ID + content hash        |

---

## Next Steps

Once Silver runs reliably for 2 weeks with >80% triage accuracy, review the Gold Tier for autonomous sending and CRM/calendar integrations.
