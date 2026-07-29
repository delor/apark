#!/usr/bin/env bash
# Idempotent installer for apark: creates ~/.bin/apark and, for each
# detected (or --harness-selected) agent harness, symlinks its slash
# commands into that harness's native prompt directory. See
# docs/superpowers/specs/2026-07-29-multi-harness-apark-design.md §install.sh.
# Safe to re-run; refuses to clobber real files (only replaces symlinks).
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

all_harnesses="claude codex opencode pi"
command_files="park.md waiting.md"

link() {
  # link <target> <dest> — create/refresh symlink, never overwrite a real file
  local target="$1" dest="$2"
  if [ -e "$dest" ] && [ ! -L "$dest" ]; then
    echo "SKIP  $dest exists and is not a symlink — resolve manually" >&2
    return 1
  fi
  ln -sfn "$target" "$dest"
  echo "OK    $dest -> $target"
}

is_valid_harness() {
  local name="$1" h
  for h in $all_harnesses; do
    [ "$h" = "$name" ] && return 0
  done
  return 1
}

# harness_command_dir <name> — where that harness's *.md prompts live.
harness_command_dir() {
  case "$1" in
    claude)   echo "$HOME/.claude/commands" ;;
    codex)    echo "$HOME/.codex/prompts" ;;
    opencode) echo "$HOME/.config/opencode/command" ;;
    pi)       echo "$HOME/.pi/agent/prompts" ;;
  esac
}

# harness_detected <name> — config dir present, or its binary on PATH.
harness_detected() {
  case "$1" in
    claude)   [ -d "$HOME/.claude" ] || command -v claude >/dev/null 2>&1 ;;
    codex)    [ -d "$HOME/.codex" ] || command -v codex >/dev/null 2>&1 ;;
    opencode) [ -d "$HOME/.local/share/opencode" ] || command -v opencode >/dev/null 2>&1 ;;
    pi)       [ -d "$HOME/.pi" ] || command -v pi >/dev/null 2>&1 ;;
  esac
}

# --- Parse & validate --harness NAME (repeatable) before touching anything. ---
selected=()
while [ $# -gt 0 ]; do
  case "$1" in
    --harness)
      if [ $# -lt 2 ]; then
        echo "ERROR --harness requires an argument (one of: $all_harnesses)" >&2
        exit 1
      fi
      selected+=("$2")
      shift 2
      ;;
    --harness=*)
      selected+=("${1#--harness=}")
      shift
      ;;
    *)
      echo "ERROR unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

for name in "${selected[@]+"${selected[@]}"}"; do
  if ! is_valid_harness "$name"; then
    echo "ERROR unknown harness: $name (valid: $all_harnesses)" >&2
    exit 1
  fi
done

status=0

# --- Always: apark itself, and cleanup of the pre-rename ccpark symlink. ---
chmod +x "$repo_dir/apark.py"

mkdir -p "$HOME/.bin"
link "$repo_dir/apark.py" "$HOME/.bin/apark" || status=1

if [ -L "$HOME/.bin/ccpark" ]; then
  ccpark_target="$(readlink -f "$HOME/.bin/ccpark" 2>/dev/null || true)"
  case "$ccpark_target" in
    "$repo_dir"/*|"$repo_dir")
      rm "$HOME/.bin/ccpark"
      echo "NOTE  removed stale ~/.bin/ccpark symlink (was -> $ccpark_target); this repo is now installed as apark" >&2
      ;;
  esac
fi

# --- Determine which harnesses to install. ---
harnesses_to_install=()
if [ "${#selected[@]}" -eq 0 ]; then
  for h in $all_harnesses; do
    if harness_detected "$h"; then
      harnesses_to_install+=("$h")
    fi
  done
else
  harnesses_to_install=("${selected[@]}")
  for h in "${harnesses_to_install[@]}"; do
    if ! harness_detected "$h"; then
      echo "NOTE  $h not detected on this machine — installing anyway because --harness $h was given" >&2
    fi
  done
fi

for h in "${harnesses_to_install[@]+"${harnesses_to_install[@]}"}"; do
  cmd_dir="$(harness_command_dir "$h")"
  mkdir -p "$cmd_dir"
  for f in $command_files; do
    link "$repo_dir/commands/$h/$f" "$cmd_dir/$f" || status=1
  done
done

case ":$PATH:" in
  *":$HOME/.bin:"*) ;;
  *) echo "NOTE  ~/.bin is not on PATH — add it to your shell profile" >&2 ;;
esac

if ! grep -q apark "$HOME/.claude/CLAUDE.md" 2>/dev/null; then
  echo "NOTE  global CLAUDE.md has no apark section — it lives in the dotfiles repo (.claude/CLAUDE.md); restore dotfiles first" >&2
fi

exit "$status"
