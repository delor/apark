---
description: List sessions parked in apark
---

<!-- Install target: ~/.config/opencode/command/waiting.md — becomes
     /waiting in the opencode TUI. Harness-agnostic: `apark list` already
     surfaces every registered harness (claude/codex/pi/opencode), so this
     file is identical in spirit across all four command sets, adapted
     from the original Claude Code version. -->

Run `apark list` and show me the parked sessions I am waiting on. If I passed
arguments in `$ARGUMENTS`, treat them as a search and run `apark find $ARGUMENTS`
instead. Point out anything flagged OVERDUE or DUE, and remind me I can resume
one with `apark resume <id>`.
