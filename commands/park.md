---
description: Park the current Claude Code session in ccpark (waiting on an external action)
---

Park the CURRENT session so I can resume it later. Steps:

1. Determine THIS session's id: it is the directory name in your scratchpad path,
   and equivalently the most-recently-written `*.jsonl` under
   `~/.claude/projects/`. Use `ccpark`'s own detection by running the command
   WITHOUT a session id if you are unsure.
2. Draft a concise recap of where this session stands — 3-6 bullets covering
   what was done, what it is blocked on, and the next steps. Base it on this
   conversation.
3. Show me the recap draft and let me edit or approve it.
4. On approval, park it:

   printf '%s' "<final recap text>" | ccpark add <session-id> \
     --note "$ARGUMENTS" --recap -

   (Omit <session-id> to let ccpark auto-detect the current session.)
5. Confirm with the `#id` ccpark returns.
