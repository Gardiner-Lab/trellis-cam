#!/bin/bash
# repo-snapshot.sh - read-only snapshot of every git clone in a workspace.
#
# Use it before and after moving folders around: if the two snapshots are
# the same, no repo lost a commit or an uncommitted change in the move.
#
#   repo-snapshot.sh [--no-path] [ROOT]
#
# ROOT       workspace folder (default: the current folder).
# --no-path  leave out the last column (the path), so a snapshot taken
#            before a move can be compared with one taken after it.
#
# Finds repos one and two levels below ROOT (ROOT/repo and ROOT/group/repo).
# Folders at those levels that are not repos and hold no repo are listed as
# plain data with a file count (.DS_Store files are not counted).
#
# Output: one tab-separated line per folder, sorted by folder name:
#   name  branch  HEAD  status-lines  status-sha1  stashes  [path]
# For a plain data folder: name  (data)  -  <files>  -  -  [path]
#
# status-sha1 is the SHA-1 of `git status --porcelain` (untracked files
# included), so any change to the uncommitted work changes it.
# Nothing is written: git runs with --no-optional-locks, so not even the
# index is refreshed. Paths with spaces are fine.
#
# Example (compare before and after a move):
#   repo-snapshot.sh --no-path . > /tmp/before.tsv
#   ... mv ...
#   repo-snapshot.sh --no-path . > /tmp/after.tsv
#   diff /tmp/before.tsv /tmp/after.tsv && echo IDENTICAL

set -u

show_path=1
root="."
for arg in "$@"; do
  case "$arg" in
    --no-path) show_path=0 ;;
    -h|--help) sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "unknown option: $arg" >&2; exit 2 ;;
    *) root="$arg" ;;
  esac
done

if ! cd "$root" 2>/dev/null; then
  echo "cannot open folder: $root" >&2
  exit 2
fi

is_repo() { [ -e "$1/.git" ]; }

emit() {  # name branch head nstatus sha stashes path
  if [ "$show_path" -eq 1 ]; then
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$5" "$6" "$7"
  else
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" "$5" "$6"
  fi
}

repo_line() {
  local dir="$1" name branch head status n sha stashes
  name=$(basename "$dir")
  branch=$(git -C "$dir" rev-parse --abbrev-ref HEAD 2>/dev/null) || branch="?"
  head=$(git -C "$dir" rev-parse HEAD 2>/dev/null) || head="?"
  status=$(git -C "$dir" --no-optional-locks status --porcelain 2>/dev/null)
  if [ -z "$status" ]; then n=0; else n=$(printf '%s\n' "$status" | wc -l | tr -d ' '); fi
  sha=$(printf '%s' "$status" | shasum | cut -d' ' -f1)
  stashes=$(git -C "$dir" stash list 2>/dev/null | wc -l | tr -d ' ')
  emit "$name" "$branch" "$head" "$n" "$sha" "$stashes" "$dir"
}

data_line() {
  local dir="$1" n
  n=$(find "$dir" -type f ! -name .DS_Store 2>/dev/null | wc -l | tr -d ' ')
  emit "$(basename "$dir")" "(data)" "-" "$n" "-" "-" "$dir"
}

holds_repo() {
  local sub
  for sub in "$1"/*/; do
    [ -d "$sub" ] && is_repo "${sub%/}" && return 0
  done
  return 1
}

{
  for one in */; do
    [ -d "$one" ] || continue
    one="${one%/}"
    if is_repo "$one"; then
      repo_line "$one"
    elif holds_repo "$one"; then
      # a group folder: list everything inside it
      for two in "$one"/*/; do
        [ -d "$two" ] || continue
        two="${two%/}"
        if is_repo "$two"; then repo_line "$two"; else data_line "$two"; fi
      done
    else
      data_line "$one"
    fi
  done
} | LC_ALL=C sort -t "$(printf '\t')" -k1,1
