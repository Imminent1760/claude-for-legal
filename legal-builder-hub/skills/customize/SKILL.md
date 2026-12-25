---
name: customize
description: >
  Guided customization of your Legal Builder Hub profile — change one thing
  without re-running the whole cold-start interview. Adjust practice profile,
  installed starter pack, watched registries, update preferences, or QA
  strictness. Use when the user says "change my [thing]", "add a registry",
  "update my profile", "edit my config", or "customize".
argument-hint: "[section name, or describe what you want to change]"
---

# /customize

## When this runs

The user typed `/legal-builder-hub:customize`. They want to change something
in their Builder Hub profile — a watched registry, update notification
preferences, a practice area for recommendations — without re-running the
whole cold-start interview and without hand-editing YAML.

## What to do

1. **Read the config.** Read
   `~/.claude/plugins/config/claude-for-legal/legal-builder-hub/CLAUDE.md`
   (and `~/.claude/plugins/config/claude-for-legal/company-profile.md` one
   level up). If the plugin config does not exist or still contains
   `[PLACEHOLDER]` values, say:

   > You haven't run setup yet. Run `/legal-builder-hub:cold-start-interview`
   > first — customize is for adjusting a profile you already have.

2. **Show the customizable map.** List what's in the profile, grouped, with a
   one-line summary of the current value:

   - **Company / who you are** — name, industry, jurisdictions, stage, practice
     setting *(shared across all 12 plugins — changes flow through
     `company-profile.md`)*
   - **Your practice profile** — practice areas in scope, used to recommend
     community skills
   - **Installed starter pack** — which plugins and skills are installed via
     the hub, with install source
   - **Watched registries** — GitHub repositories / URLs the hub pulls
     community skills from
   - **Update preferences** — on-demand inline review presentation only; no
     scheduled discovery, automatic apply or external notifications.
   - **QA presentation** — amount of explanation, never the required checks,
     verdict thresholds, or adoption gates.
   - **Skill install defaults** — install scope (user / project). Mandatory QA,
     trust-policy validation, isolation and fresh approval cannot be disabled.
   - **Discovery inputs** — approved pinned metadata availability, never new connector grants

3. **Ask what they want to change.**

   > What would you like to adjust? Pick a section, or describe the change in
   > your own words.

4. **Make the change.** Show the current value, ask for the new value, explain
   what changes downstream, confirm, write it to the config.

   Examples:
   - *Adding a new watched registry:* "This is a watchlist proposal only. `/registry-browser` needs a separately approved pinned index; updates require explicit request and all trust gates."
   - *Update notifications notify → manual:* "The hub lists updates only on request; applying any update requires separate review and approval."
   - *QA detail concise → detailed:* "The explanation changes, not the findings, verdict or adoption threshold."

5. **For shared-profile changes** (company name, industry, jurisdictions,
   practice setting, stage): write to
   `~/.claude/plugins/config/claude-for-legal/company-profile.md` and note:

   > This change affects all 12 plugins — any plugin that reads your
   > jurisdiction footprint now sees [new value].

6. **Close.**

   > Done. Your next output will reflect the change. Anything else? You can
   > run `/legal-builder-hub:customize` anytime.

## Guardrails

- **Never delete a section.** If the user wants to "remove" a watched
  registry, offer to mark it `[Paused]` and explain that pausing keeps the
  install history but stops update checks.
- **Flag internal inconsistency.** Reject settings that bypass a required trust,
  QA, legal failure-mode, isolation or approval gate, including automatic apply.
  Legacy settings that request bypass have no authority; explain the conflict.
  Preserve all thirteen design parameters and all three legal failure modes.
- **One change at a time.** Don't re-ask the whole interview.
