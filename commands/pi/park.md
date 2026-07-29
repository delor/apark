---
description: Park the current pi session in apark (waiting on an external action)
---

<!--
Install target: ~/.pi/agent/prompts/park.md — default agent dir ~/.pi/agent
(overridable via PI_CODING_AGENT_DIR), prompts loaded via a non-recursive
scan for `*.md` files there. Frontmatter must stay the literal first bytes
of the file (pi's `parseFrontmatter` only recognizes it when
content.startsWith("---")); the body supports `$1`, `$ARGUMENTS`, `$@`,
`${N:-default}` placeholders.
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

   If apark reports "cwd is required (no transcript found)" from either
   invocation above, re-run it with `--cwd <the session's working directory>`.
5. Confirm with the `#id` apark returns.
