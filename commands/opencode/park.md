---
description: Park the current opencode session in apark (waiting on an external action)
---

<!--
Install target: ~/.config/opencode/command/park.md. Becomes the `/park`
custom command inside the opencode TUI. opencode accepts EITHER `command/`
(singular) or `commands/` (plural) as the global directory name; this file
uses the singular form. Frontmatter must stay the literal first bytes of
the file, and its `description` field is what the TUI displays.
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

   If apark reports "cwd is required (no transcript found)" from either
   invocation above, re-run it with `--cwd <the session's working directory>`.
5. Confirm with the `#id` apark returns.
