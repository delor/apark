#!/usr/bin/env bash
# Smoke test for install.sh: per-harness detection, --harness override,
# never-clobber, and the ~/.bin/ccpark migration cleanup. Runs install.sh
# against fake HOME dirs in temp directories so it never touches the real
# dotfiles.
#
# PATH is pinned to a minimal coreutils-only set for the whole run: this
# dev machine has claude/codex/opencode/pi binaries on the real PATH, and
# install.sh's detection fallback (`command -v <bin>`) consults PATH, not
# HOME — a HOME override alone can't isolate that. Without pinning, every
# harness would look "detected" via PATH regardless of which fake HOME
# dirs this script creates, defeating the per-harness assertions below. A
# real end-user machine that happens to have one of these binaries on PATH
# would legitimately detect it that way too — that's correct production
# behavior, just not what this test is trying to isolate.
set -euo pipefail
export PATH=/usr/bin:/bin

repo="$(cd "$(dirname "$0")/.." && pwd)"

cleanup_dirs=()
cleanup() {
  local d
  for d in "${cleanup_dirs[@]}"; do rm -rf "$d"; done
}
trap cleanup EXIT

fail() { echo "FAIL: $1" >&2; exit 1; }

new_home() {
  local d
  d=$(mktemp -d)
  cleanup_dirs+=("$d")
  printf '%s' "$d"
}

# --- Scenario 1: default run detects claude + codex (dirs present), leaves
#     opencode/pi alone (neither dir nor PATH entry present). Covers both
#     command files (park.md, waiting.md) for each. ---
tmp=$(new_home)
export HOME="$tmp"
mkdir -p "$tmp/.claude" "$tmp/.codex"

"$repo/install.sh" >"$tmp/out" 2>&1 || true

[ -L "$tmp/.bin/apark" ] || fail "apark not linked"
[ -L "$tmp/.claude/commands/park.md" ] || fail "claude park.md not linked"
[ -L "$tmp/.claude/commands/waiting.md" ] || fail "claude waiting.md not linked"
[ -L "$tmp/.codex/prompts/park.md" ] || fail "codex park.md not linked"
[ -L "$tmp/.codex/prompts/waiting.md" ] || fail "codex waiting.md not linked"
[ ! -e "$tmp/.config/opencode/command/park.md" ] || fail "opencode installed though undetected"
[ ! -e "$tmp/.pi/agent/prompts/park.md" ] || fail "pi installed though undetected"

# --- Scenario 2: --harness opencode overrides detection; installs anyway,
#     with a NOTE that it wasn't detected. ---
"$repo/install.sh" --harness opencode >"$tmp/out2" 2>&1 || true
[ -L "$tmp/.config/opencode/command/park.md" ] || fail "opencode park.md not linked after --harness"
[ -L "$tmp/.config/opencode/command/waiting.md" ] || fail "opencode waiting.md not linked after --harness"
grep -q NOTE "$tmp/out2" || fail "no NOTE for undetected --harness opencode"

# --- Scenario 3: pi via directory-only detection (~/.pi present; no binary
#     involved since PATH is pinned above to exclude it). Also confirms the
#     other three stay uninstalled when only ~/.pi exists. ---
tmp2=$(new_home)
export HOME="$tmp2"
mkdir -p "$tmp2/.pi"
"$repo/install.sh" >"$tmp2/out3" 2>&1 || true
[ -L "$tmp2/.pi/agent/prompts/park.md" ] || fail "pi park.md not linked from dir detection"
[ -L "$tmp2/.pi/agent/prompts/waiting.md" ] || fail "pi waiting.md not linked from dir detection"
[ ! -e "$tmp2/.claude/commands/park.md" ] || fail "claude installed though undetected"
[ ! -e "$tmp2/.codex/prompts/park.md" ] || fail "codex installed though undetected"
[ ! -e "$tmp2/.config/opencode/command/park.md" ] || fail "opencode installed though undetected"

# --- Scenario 4: unknown --harness name errors, lists valid names, and
#     installs nothing (not even the always-on ~/.bin/apark link). ---
tmp3=$(new_home)
export HOME="$tmp3"
set +e
"$repo/install.sh" --harness bogus >"$tmp3/out4" 2>&1
rc=$?
set -e
[ "$rc" -ne 0 ] || fail "unknown --harness name did not fail"
grep -qi "claude" "$tmp3/out4" || fail "error did not list valid harness names"
[ ! -e "$tmp3/.bin/apark" ] || fail "install proceeded despite unknown --harness name"

# --- Scenario 5: never-clobber — a real file at the destination blocks
#     that one link and exits nonzero, but sibling files still get linked. ---
tmp4=$(new_home)
export HOME="$tmp4"
mkdir -p "$tmp4/.claude/commands"
echo "real file, not ours" > "$tmp4/.claude/commands/park.md"
set +e
"$repo/install.sh" --harness claude >"$tmp4/out5" 2>&1
rc=$?
set -e
[ "$rc" -ne 0 ] || fail "clobber of a real file did not fail"
grep -q SKIP "$tmp4/out5" || fail "no SKIP message for real-file clobber"
[ -f "$tmp4/.claude/commands/park.md" ] && [ ! -L "$tmp4/.claude/commands/park.md" ] \
  || fail "real file was clobbered"
[ -L "$tmp4/.claude/commands/waiting.md" ] \
  || fail "waiting.md should still be linked despite park.md SKIP"

# --- Scenario 6: stale ~/.bin/ccpark pointing into this repo is removed
#     with a NOTE. ---
tmp5=$(new_home)
export HOME="$tmp5"
mkdir -p "$tmp5/.bin"
ln -s "$repo/apark.py" "$tmp5/.bin/ccpark"   # stale, points into this repo
"$repo/install.sh" >"$tmp5/out6" 2>&1 || true
[ ! -e "$tmp5/.bin/ccpark" ] || fail "stale ccpark symlink into this repo was not removed"
grep -q NOTE "$tmp5/out6" || fail "no NOTE for removed stale ccpark symlink"

# --- Scenario 7: a ~/.bin/ccpark symlink pointing OUTSIDE this repo is left
#     alone (only the specific rename artifact is cleaned up). ---
tmp6=$(new_home)
export HOME="$tmp6"
mkdir -p "$tmp6/.bin"
outside=$(new_home)
touch "$outside/ccpark-elsewhere"
ln -s "$outside/ccpark-elsewhere" "$tmp6/.bin/ccpark"
"$repo/install.sh" >"$tmp6/out7" 2>&1 || true
[ -L "$tmp6/.bin/ccpark" ] || fail "ccpark symlink pointing outside this repo was removed"
[ "$(readlink "$tmp6/.bin/ccpark")" = "$outside/ccpark-elsewhere" ] \
  || fail "ccpark symlink target changed"

echo PASS
