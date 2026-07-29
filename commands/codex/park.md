---
description: Park the current codex session in apark (waiting on an external action)
---

<!--
Install target: ~/.codex/prompts/park.md (i.e. $CODEX_HOME/prompts/park.md,
default ~/.codex/prompts). Frontmatter must stay the literal first bytes of
this file — codex's loader, like pi's, only parses frontmatter when the file
starts with `---`. Codex auto-loads every `*.md` file there as a slash
command named after the filename minus `.md`; the body supports `$1`,
`$ARGUMENTS`, `$FILE`, `$TICKET_ID` placeholders.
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

   If apark reports "cwd is required (no transcript found)" from either
   invocation above, re-run it with `--cwd <the session's working directory>`.
5. Confirm with the `#id` apark returns.
