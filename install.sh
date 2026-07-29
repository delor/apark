#!/usr/bin/env bash
# Idempotent installer for ccpark: creates the symlinks described in
# docs/superpowers/specs/2026-07-16-ccpark-session-tracker-design.md §Installation.
# Safe to re-run; refuses to clobber real files (only replaces symlinks).
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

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

status=0

chmod +x "$repo_dir/ccpark.py"

mkdir -p "$HOME/.bin"
link "$repo_dir/ccpark.py" "$HOME/.bin/ccpark" || status=1

mkdir -p "$HOME/.claude/commands"
for cmd in park waiting; do
  link "$repo_dir/commands/$cmd.md" "$HOME/.claude/commands/$cmd.md" || status=1
done

case ":$PATH:" in
  *":$HOME/.bin:"*) ;;
  *) echo "NOTE  ~/.bin is not on PATH — add it to your shell profile" >&2 ;;
esac

if ! grep -q ccpark "$HOME/.claude/CLAUDE.md" 2>/dev/null; then
  echo "NOTE  global CLAUDE.md has no ccpark section — it lives in the dotfiles repo (.claude/CLAUDE.md); restore dotfiles first" >&2
fi

exit "$status"
