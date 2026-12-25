# Legal Builder Hub Plugin

Community legal skills discovery and installation. Browses watched registries, reviews community skills before installation or update, and surfaces related skills inside your other legal plugins. The cold-start interview asks your practice type and recommends what to evaluate.

**Every community skill is surfaced raw before install, scanned for prompt-injection patterns, and evaluated against the Legal Skill Design Framework. The plugin helps you find and evaluate; you decide what to trust.**

## Who this is for

Everyone using the other legal plugins. This is the app store.

## First run: cold-start

Asks your practice type, industry, team size, tooling comfort. Recommends candidates for separate review. Setup never authorizes acquisition or installation.

```
/legal-builder-hub:cold-start-interview
```

Your configuration is stored at `~/.claude/plugins/config/claude-for-legal/legal-builder-hub/CLAUDE.md` and survives plugin updates.

## Security posture

Installed community skills run with your access to client data, matter files, and your team's playbook. The hub treats every install and every update as a trust decision. Four layers of defense, none of which is sufficient on its own:

- **Allowlist (admin-controlled):** `~/.claude/plugins/config/claude-for-legal/legal-builder-hub/allowlist.yaml` declares allowed registries, publishers, licenses and MCP connectors. Restrictive is the default for new policies; permissive requires explicit opt-in. A missing or invalid configured policy blocks installs and updates before candidate fetch. See `skills/skill-installer/references/allowlist.md`.
- **Raw source, not summary:** the installer shows you the full raw `SKILL.md` — not an AI summary — before anything is written. A summary is a convenience; a skill that does something dodgy has to do it in text the raw display will show.
- **Heuristic scans:** both the installer and `skills-qa` scan the skill for prompt-injection patterns (override/authority claims, out-of-scope reads and writes, external URLs, hidden unicode, shell execution, credential asks). These are AI-heuristic scans, explicitly labeled as such — a clean scan is not a security audit, it is a prompt to read the text yourself.
- **Human approval, every time:** no install or update without fresh approval of the exact reviewed candidate. Missing isolation, unresolved trust or a QA verdict other than READY blocks adoption, not just approval. The host must enforce the required read-only review boundary.

Updates repeat the current allowlist and full trust checks, use pinned commit SHAs, show the diff and require explicit per-update approval. There is no auto-apply mode.

If a skill goes wrong after install: `/legal-builder-hub:disable [skill]` quiets it without removing files; `/legal-builder-hub:uninstall [skill]` removes it entirely. Both are restricted to community skills installed through this hub — they refuse to touch first-party plugin skills.

## Prerequisites

- Discovery requires an explicitly supplied, approved, pinned metadata index and trusted policy preflight. No direct MCP connectors are declared by this hub. Registry sync is on-demand and inline only; no Slack posting, cache writes or automatic updates.
- A watchlist entry is only a proposal. Configure and confirm the separate trust policy through administrator setup; supply a verified metadata index before discovery.

## Commands

| Command | Does |
|---|---|
| `/legal-builder-hub:cold-start-interview` | Practice profile + starter pack recommendation |
| `/legal-builder-hub:registry-browser [query]` | Search watched registries for skills |
| `/legal-builder-hub:skill-installer [skill]` | Install a community skill |
| `/legal-builder-hub:auto-updater` | Check for updates to installed skills |
| `/legal-builder-hub:related-skills-surfacer` | Suggest skills based on what you've been doing |
| `/legal-builder-hub:skills-qa [skill]` | Evaluate a skill against the Legal Skill Design Framework before installing |
| `/legal-builder-hub:disable [skill]` | Disable an installed community skill without removing files |
| `/legal-builder-hub:uninstall [skill]` | Uninstall a community skill installed through the hub |

## Skills

| Skill | Purpose |
|---|---|
| **cold-start-interview** | Practice profile → starter pack |
| **registry-browser** | Search across watched registries |
| **skill-installer** | Allowlist-gate, fetch, show raw SKILL.md, trust-check, QA, install community skills |
| **uninstall** | Uninstall a community skill installed through the hub (first-party plugin skills are off-limits) |
| **disable** | Disable a community skill without removing its files; re-enable later |
| **skill-manager** | Reference: detailed uninstall/disable/re-enable workflows used by the `uninstall` and `disable` skills |
| **skills-qa** | Evaluate a skill against the Legal Skill Design Framework — design, failure modes, trust surface, and a prompt-injection heuristic scan |
| **auto-updater** | Check for updates; show diff and trust review; apply only on explicit approval |
| **related-skills-surfacer** | Surface related community skills after a task (direct or via hook) |

## Interactive commands vs. scheduled agents

The commands and discovery agent run only on explicit request. No scheduled or passive discovery is authorized:

| Agent | What it watches | Default cadence |
|---|---|---|
| **registry-sync** | Compare approved metadata index and installed inventory; inline report | Explicit request only |

## Watched registries (default)

The shipped `references/allowlist-default.yaml` is a restrictive setup template, not an active policy. Configure and confirm your per-install allowlist at `~/.claude/plugins/config/claude-for-legal/legal-builder-hub/allowlist.yaml` before installing or updating any community skill.

- **lpm-skills** — Legal project management (Scott Margetts / LegalOps Consulting) — `github.com/legalopsconsulting/lpm-skills`
- **Lawvable / awesome-legal-skills** — Curated list of AI agent skills for legal work — `github.com/lawvable/awesome-legal-skills`
- **Lawvable / agent-skills** — Curated collection of agent skills for legal work — `github.com/lawvable/agent-skills`
- Propose additional registries through separate administrator setup and confirm a valid policy before acquisition

## How it learns

Your practice profile at `~/.claude/plugins/config/claude-for-legal/legal-builder-hub/CLAUDE.md` isn't static — it improves as you use the plugin. The hub re-reads it on every `/legal-builder-hub:registry-browser` and `/legal-builder-hub:related-skills-surfacer`, so adjusting your practice type, industry, or watched registries sharpens future recommendations. Edit the file directly or re-run `/legal-builder-hub:cold-start-interview --redo` when your work shifts.

## Notes

- Community skills are read before install. You see the **raw** SKILL.md — not a summary — before you accept.
- Update notifications are off by default. Turn them on per skill; applying an update always requires separate approval.
- Related-skills-surfacer uses an approved index only when explicitly requested; it does not inspect matter activity or acquire candidate instructions.
- Enterprise / firm deployments: set `mode: restrictive` in `allowlist.yaml` and populate the `registries`, `publishers`, and `connectors` lists. In restrictive mode the installer refuses to fetch, analyze, or install anything from an unlisted source.
