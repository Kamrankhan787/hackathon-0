# PLATINUM TIER — Elite Dual-Agent Autonomous Operations

> **"Your AI Employee Never Sleeps — And Neither Does Your Business"**

---

## Overview

| Attribute        | Details                         |
|------------------|---------------------------------|
| Time Investment  | 60–100 hours                    |
| Skill Level      | Advanced / Expert               |
| Monthly Cost     | $3,000–8,000                    |
| Automation Level | 85–95%                          |

---

## Prerequisites

- Gold Tier stable for 30+ days
- Autonomous response accuracy consistently above 90%
- Comfort with cloud deployments, API management, and security hardening
- Understanding of dual-agent architecture and vault synchronisation
- Stripe and Odoo production credentials configured
- Cloud server or VPS available (AWS/GCP/Azure/Hetzner)

---

## What Makes Platinum Different

Platinum introduces a **dual-agent architecture** — a cloud agent and a local agent operating in parallel, coordinated through a shared git-synced vault:

| Agent | Where It Runs | Responsibilities |
|-------|---------------|-----------------|
| **Cloud Agent** | Remote VPS / server | Email triage, draft replies, social content, research, planning, reporting |
| **Local Agent** | Your workstation / home server | Payment processing, WhatsApp sending, executing approved actions, local CRM updates |

Both agents read and write to the same vault via git sync (`vault_sync.py`), coordinating through atomic file claims to prevent race conditions.

---

## Core Deliverables

- [ ] Dual-agent cloud/local coordination with atomic task claiming
- [ ] Stripe payment processing integration (autonomous below $200)
- [ ] Executive autonomy — AI initiates outreach, follow-ups, and escalations without prompting
- [ ] Security enforcer — 10-check guardrail system before every sensitive action
- [ ] System health monitor — detects dead watchers, alerts human, auto-restarts where safe
- [ ] Agent coordination — prevents double-processing via move-based atomic claims
- [ ] Vault sync — bi-directional git sync between cloud and local environments
- [ ] Demo scenario runner — for client demonstrations

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────┐
│                         GIT VAULT                           │
│  Inbox/  Needs_Action/  Pending_Approval/  In_Progress/    │
│  Done/   Archive/       Updates/           CRM/            │
└────────────────┬──────────────────┬────────────────────────┘
                 │  git push/pull   │
     ┌───────────▼──────┐   ┌───────▼───────────┐
     │   CLOUD AGENT    │   │   LOCAL AGENT     │
     │  cloud_agent.py  │   │  local_agent.py   │
     │  cloud_scheduler │   │  local_scheduler  │
     │  cloud_orch.py   │   │  approval_wf.py   │
     │                  │   │  payment_proc.py  │
     │  Tasks:          │   │  Tasks:           │
     │  - email triage  │   │  - send whatsapp  │
     │  - draft replies │   │  - process stripe │
     │  - social drafts │   │  - execute sends  │
     │  - research      │   │  - crm updates    │
     │  - planning      │   │  - dashboard      │
     └──────────────────┘   └───────────────────┘
```

---

## 24/7 Capabilities Enabled

| Capability                   | Description                                                              |
|------------------------------|--------------------------------------------------------------------------|
| Dual-Agent Coordination      | Cloud + local agents work in parallel without conflicts                  |
| Stripe Payments              | Autonomous payment links and charge processing below $200                |
| Executive Autonomy           | AI proactively initiates outreach, follow-ups, and escalations           |
| Security Enforcement         | 10-point guardrail check before every sensitive action                   |
| System Health Monitoring     | Detects and alerts on dead watchers; restarts safe processes             |
| Atomic Task Claiming         | Race-condition-free task assignment between agents                       |
| Vault Synchronisation        | Git-based bi-directional sync between all nodes                         |
| Full Audit Trail             | Every action logged with agent ID, reasoning, and approval status        |

---

## Success Criteria

> Platinum tier is successful when your AI Employee handles 85–95% of all incoming work autonomously — operating 24/7 across cloud and local environments, with human involvement required only for novel situations, amounts above financial limits, or items explicitly flagged for escalation.

---

## Files in This Tier

| File                      | Purpose                                         |
|---------------------------|-------------------------------------------------|
| `README.md`               | This overview document                          |
| `CLAUDE.md`               | Claude Code configuration for Platinum          |
| `Company_Handbook.md`     | Policies, standards, and operating rules        |
| `Dashboard.md`            | Live vault dashboard                            |
| `Instructions.md`         | Step-by-step setup guide                        |
| `Prompts.md`              | Core prompts for the Platinum AI agent          |
| `Workflows.md`            | Automation workflow definitions                 |
| `requirements.txt`        | Python dependencies                             |
| `config/settings.json`    | Main configuration file                         |
| `config/guardrails.json`  | Autonomous action guardrail rules               |
| `config/sync.json`        | Vault git sync configuration                    |
