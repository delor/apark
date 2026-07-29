---
description: Park the current pi session in apark (waiting on an external action)
---

<!--
Install target: ~/.pi/agent/prompts/park.md. Becomes the `/park` prompt
template inside pi. Wiring the actual install is Task 10's job — this file
is just the source. Frontmatter must stay the literal first bytes of the
file (pi's `parseFrontmatter` only recognizes it when content.startsWith
("---")), so this note lives here instead of above it.

Verified 2026-07-29, WITHOUT launching the interactive TUI — by reading the
installed pi source directly (no execution needed beyond `pi --help`):
- `pi --help` documents `--prompt-template <path>` (load one file/dir) and
  `--no-prompt-templates, -np` (disable discovery), but not the default
  discovery directory, so that was traced in
  ~/.local/share/pi-node/node-v22.23.2-linux-x64/lib/node_modules/
  @earendil-works/pi-coding-agent/dist/:
  - config.js `getAgentDir()`: default agent dir is
    `join(homedir(), CONFIG_DIR_NAME, "agent")` where `CONFIG_DIR_NAME`
    defaults to `.pi` — i.e. `~/.pi/agent` (overridable via the
    `PI_CODING_AGENT_DIR` env var).
  - core/prompt-templates.js `loadPromptTemplates()`: the global prompts
    dir is `join(agentDir, "prompts")` — i.e. `~/.pi/agent/prompts`, NOT
    `~/.pi/agent/prompt-templates` as originally guessed. It's a
    non-recursive scan for `*.md` files; `loadTemplateFromFile()` reads
    frontmatter `description` (falls back to the first body line) and
    `argument-hint`, and the body supports `$1`, `$ARGUMENTS`, `$@`,
    `${N:-default}` placeholders (see `substituteArgs`).
- Grepped the same dist tree for any env var exposing a running session's
  own id/path to prompt templates or tool calls (e.g. `PI_SESSION_ID`) —
  none found, confirming the agent cannot read its own session id from
  inside a session, same as codex/opencode.
-->

Park the CURRENT session so I can resume it later. Steps:

1. Determine THIS session's id: you cannot reliably determine your own pi
   session id from inside a running session — do not guess it.
2. Draft a concise recap of where this session stands — 3-6 bullets covering
   what was done, what it is blocked on, and the next steps. Base it on this
   conversation.
3. Show the user the recap draft and let them edit or approve it.
4. On approval, park it:

   - Ask the user to confirm this is the ONLY active pi session right now.
     If they confirm, run:

       printf '%s' "<final recap text>" | apark add --harness pi \
         --note "$ARGUMENTS" --recap -

     (omitting the session id lets `apark` auto-detect the newest pi
     session under `~/.pi/agent/sessions`.)
   - If more than one pi session may be running, or the user is unsure, do
     NOT auto-detect. Ask them to run `pi --resume` (or `-r`) to read off the
     correct session id from the picker, then pass it explicitly:

       printf '%s' "<final recap text>" | apark add <session-id> \
         --harness pi --note "$ARGUMENTS" --recap -
5. Confirm with the `#id` apark returns.
