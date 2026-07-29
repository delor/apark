---
description: Park the current opencode session in apark (waiting on an external action)
---

<!--
Install target: ~/.config/opencode/command/park.md. Becomes the `/park`
custom command inside the opencode TUI. Wiring the actual install is Task
10's job — this file is just the source. Frontmatter must stay the literal
first bytes of the file, so this note lives here instead of above it.

Verified 2026-07-29, WITHOUT launching the interactive TUI:
- `opencode --help` doesn't document the custom-command directory, so it was
  confirmed by grepping strings out of the installed
  ~/.opencode/bin/opencode binary directly (no execution, just `strings`):
  it embeds its own `opencode help commands` reference table verbatim,
  including the literal line
  "| Global commands | \`~/.config/opencode/command(s)/<name>.md\` |" —
  i.e. opencode accepts EITHER `command/` (singular) or `commands/`
  (plural) as the global directory name. This file uses the singular form.
- The same binary strings dump contains the `Command` schema opencode
  builds from each loaded file: `{ name, description, agent, model, source,
  template, subtask, hints }` — confirming `description` in YAML frontmatter
  is the field the TUI displays, matching the Claude/codex convention.
- Cross-checked against the current public docs at opencode.ai/docs/commands
  (fetched this session), which state the global directory as
  `~/.config/opencode/commands/` (plural) — the binary's own dual-form
  string above resolves the discrepancy: both spellings are honored.
-->

Park the CURRENT session so I can resume it later. Steps:

1. Determine THIS session's id: you cannot reliably determine your own
   opencode session id from inside a running session — do not guess it.
2. Draft a concise recap of where this session stands — 3-6 bullets covering
   what was done, what it is blocked on, and the next steps. Base it on this
   conversation.
3. Show the user the recap draft and let them edit or approve it.
4. On approval, park it:

   - Ask the user to confirm this is the ONLY active opencode session right
     now. If they confirm, run:

       printf '%s' "<final recap text>" | apark add --harness opencode \
         --note "$ARGUMENTS" --recap -

     (omitting the session id lets `apark` auto-detect the newest opencode
     session.)
   - If more than one opencode session may be running, or the user is
     unsure, do NOT auto-detect. Ask them to run `opencode session list`
     (or check their other terminals) to find the correct session id, then
     pass it explicitly:

       printf '%s' "<final recap text>" | apark add <session-id> \
         --harness opencode --note "$ARGUMENTS" --recap -
5. Confirm with the `#id` apark returns.
