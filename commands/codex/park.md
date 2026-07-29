---
description: Park the current codex session in apark (waiting on an external action)
---

<!--
Install target: ~/.codex/prompts/park.md (i.e. $CODEX_HOME/prompts/park.md).
Becomes the `/park` slash command inside the Codex TUI. Wiring the actual
install (symlink/copy into that directory) is Task 10's job — this file is
just the source. NOTE: frontmatter must stay the literal first bytes of this
file (codex's loader, like pi's, only parses frontmatter when the file starts
with `---`), so this note lives here, after it, instead of at the very top.

Verified 2026-07-29, WITHOUT launching the interactive TUI:
- `codex --help` / `codex mcp-server --help` do not document custom prompts
  directly, so the mechanism was confirmed via OpenAI's own docs instead
  (developers.openai.com/codex/custom-prompts and
  developers.openai.com/codex/cli/slash-commands, both fetched this session):
  Codex auto-loads every `*.md` file under `$CODEX_HOME/prompts/` (defaults
  to `~/.codex/prompts/`) as a slash command named after the filename minus
  `.md`; YAML frontmatter supports `description` and `argument-hint`, and the
  body supports `$1`, `$ARGUMENTS`, `$FILE`, `$TICKET_ID` placeholders. Note:
  upstream now calls custom prompts deprecated in favor of "skills", but the
  feature is still present and functional in the installed codex-cli 0.146.0.
- `codex features list` (a non-interactive, non-TUI subcommand) was run and
  shows no feature flag that gates this mechanism off.
- `mkdir -p ~/.codex/prompts` was run to confirm the directory can be created
  and is a plain filesystem dir (no special provisioning needed); removed
  again afterward since Task 9 doesn't own the install step.
- Attempted a non-interactive cross-check via `codex mcp-server` (stdio
  JSON-RPC, not the TUI): its `initialize` response advertises only a
  `tools` capability, not `prompts` — confirming the MCP protocol's
  `prompts/list` method is a different, unrelated mechanism from this
  file-based custom-prompt loader. There is no non-interactive way to
  enumerate loaded slash commands, so `/park` actually appearing in the menu
  was not directly observed — verification here rests on the mechanism
  (official docs), per the instruction not to launch the TUI to check.
-->

Park the CURRENT session so I can resume it later. Steps:

1. Determine THIS session's id: you cannot reliably determine your own codex
   session id from inside a running session — do not guess it.
2. Draft a concise recap of where this session stands — 3-6 bullets covering
   what was done, what it is blocked on, and the next steps. Base it on this
   conversation.
3. Show the user the recap draft and let them edit or approve it.
4. On approval, park it:

   - Ask the user to confirm this is the ONLY active codex session right now.
     If they confirm, run:

       printf '%s' "<final recap text>" | apark add --harness codex \
         --note "$ARGUMENTS" --recap -

     (omitting the session id lets `apark` auto-detect the newest codex
     session.)
   - If more than one codex session may be running, or the user is unsure,
     do NOT auto-detect. Ask them to open the `codex resume` picker to read
     off the correct session id, then pass it explicitly:

       printf '%s' "<final recap text>" | apark add <session-id> \
         --harness codex --note "$ARGUMENTS" --recap -
5. Confirm with the `#id` apark returns.
