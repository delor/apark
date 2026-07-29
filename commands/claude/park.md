---
description: Park the current Claude Code session in apark (waiting on an external action)
---

Park the CURRENT session so I can resume it later. Steps:

1. Determine THIS session's id: it is the directory name in your scratchpad path
   — that directory name IS this session's id, so always take it from there.
   ALWAYS pass this id explicitly to `apark add`. Omitting the session id and
   letting `apark` auto-detect it (it picks the most-recently-written `*.jsonl`
   across ALL projects) is a last resort only, and only if you truly cannot
   determine the id another way — with several sessions running at once, the
   newest transcript on disk may belong to a different session than this one,
   so auto-detect can silently park the wrong session.
2. Draft a concise recap of where this session stands — 3-6 bullets covering
   what was done, what it is blocked on, and the next steps. Base it on this
   conversation.
3. Show me the recap draft and let me edit or approve it.
4. On approval, park it:

   printf '%s' "<final recap text>" | apark add <session-id> \
     --harness claude --note "$ARGUMENTS" --recap -

   (Omit <session-id> to let apark auto-detect the current session. If apark
   reports "cwd is required (no transcript found)", re-run with
   `--cwd <the session's working directory>`.)
5. Confirm with the `#id` apark returns.
