#!/usr/bin/env bash
# repo_sync.sh - snapshot the working tree to the current (non-main) branch and push it.
#
#   bash tools/repo_sync.sh "Short description of the change"
#
# Steps: refuse on main -> size check -> secret scan -> tests -> stage all -> commit -> push.
# Idempotent: with nothing to commit it says so and exits 0 (it still pushes any unpushed commits).
# Hard stops (exit 1, nothing committed): on main, file > 100 MB, a likely secret, or a repo email
# that isn't a noreply address. Test failures do NOT block; the message is prefixed "WIP:".
set -euo pipefail

TRAILER="Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
WARN_MB=50
MAX_MB=100

die() { echo "repo_sync: ERROR: $*" >&2; exit 1; }

MSG="${1:-}"
[ -n "$MSG" ] || die "usage: bash tools/repo_sync.sh \"<commit message>\""

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die "not inside a git repository"
cd "$ROOT"

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
case "$BRANCH" in
    main|master) die "refusing to run on '$BRANCH'. Switch to dev (git switch dev); merge dev -> main yourself." ;;
    HEAD) die "detached HEAD; check out a branch first" ;;
esac

# Commit identity must not leak a personal email.
EMAIL="$(git config user.email || true)"
case "$EMAIL" in
    *@users.noreply.github.com) ;;
    *) die "git user.email is '$EMAIL'; set a noreply address: git config --local user.email <id>+<login>@users.noreply.github.com" ;;
esac

# Files that would be committed: tracked-and-changed plus untracked-not-ignored.
mapfile -d '' FILES < <( { git diff -z --name-only --diff-filter=ACMR HEAD 2>/dev/null; git ls-files -z -o --exclude-standard; } | sort -zu )

if [ "${#FILES[@]}" -eq 0 ]; then
    echo "repo_sync: nothing to commit on '$BRANCH' (working tree clean)."
    if [ -n "$(git log --oneline "@{u}..HEAD" 2>/dev/null)" ]; then
        echo "repo_sync: pushing unpushed commits..."
        git push origin "$BRANCH"
    fi
    exit 0
fi

echo "repo_sync: ${#FILES[@]} changed/new file(s) on '$BRANCH':"
git status --short | sed 's/^/  /'

# ---- size check -------------------------------------------------------------------------------
# Only files that exist (deletions have nothing to scan). Batched through xargs: per-file
# process spawning is very slow on Windows/Git Bash.
EXIST=()
for f in "${FILES[@]}"; do [ -f "$f" ] && EXIST+=("$f"); done
run() { [ "${#EXIST[@]}" -gt 0 ] && printf '%s\0' "${EXIST[@]}" | xargs -0 "$@" 2>/dev/null || true; }

fail=0
while IFS=$'\t' read -r sz f; do
    [ -n "$f" ] || continue
    if [ "$sz" -gt $((MAX_MB * 1024 * 1024)) ]; then
        echo "  TOO LARGE (> ${MAX_MB} MB, GitHub limit): $f ($((sz / 1048576)) MB)"; fail=1
    elif [ "$sz" -gt $((WARN_MB * 1024 * 1024)) ]; then
        echo "  warning: large file (> ${WARN_MB} MB): $f ($((sz / 1048576)) MB)"
    fi
done < <(run stat -c $'%s\t%n')
[ "$fail" -eq 0 ] || die "file(s) over ${MAX_MB} MB; add them to .gitignore (or use a GitHub Release)"

# ---- secret scan ------------------------------------------------------------------------------
# High-confidence patterns only (real token formats, key blocks, personal emails/paths).
# Explanatory words like "password" are everywhere in the docs and are not flagged here.
SECRET_RE='(hf_[A-Za-z0-9]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|(^|[^A-Za-z0-9])sk-(ant-)?[A-Za-z0-9_-]{32,}|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY|xox[abp]-[A-Za-z0-9-]{10,}|@uu\.nl)'
# Real-looking assignments: psk=/password=/pin= followed by a value that isn't a placeholder/variable.
ASSIGN_RE='^[[:space:]]*(psk|wpa-psk|wifi_password|password|passwd|ble_pin|pin|api_key|token)[[:space:]]*[=:][[:space:]]*"?[A-Za-z0-9!#%&*+,.?@^_~-]{6,}'
PATH_RE='([Cc]:[\\/]+Users[\\/]+[A-Za-z]|/home/[a-z]+/|/Users/[a-z]+/)'
SCAN_SKIP='^(tests/|tools/repo_sync\.sh$)'   # tests use obvious fake secrets on purpose

hits=0
for f in "${EXIST[@]}"; do
    case "$(basename "$f")" in
        .env|.env.*|ble.conf|*.pem|*.key|id_rsa*|id_ed25519*) echo "  SECRET FILE: $f"; hits=1 ;;
    esac
done
SCAN=()
for f in "${EXIST[@]}"; do [[ "$f" =~ $SCAN_SKIP ]] || SCAN+=("$f"); done
scan() { [ "${#SCAN[@]}" -gt 0 ] && printf '%s\0' "${SCAN[@]}" | xargs -0 grep -I -H -n "$@" -- 2>/dev/null || true; }

out="$(scan -E "$SECRET_RE")"
[ -z "$out" ] || { echo "  possible secrets:"; echo "$out" | cut -c1-180 | sed 's/^/      /'; hits=1; }
out="$(scan -i -E "$ASSIGN_RE" | grep -v -i -E '<[^>]*>|\$\{?[A-Za-z_]|example|placeholder|changeme|xxxx|1234|REDACTED' || true)"
[ -z "$out" ] || { echo "  possible credential assignments:"; echo "$out" | cut -c1-180 | sed 's/^/      /'; hits=1; }
[ "$hits" -eq 0 ] || die "secret scan found likely secrets (above). Remove them or add the file to .gitignore. Nothing committed."

out="$(scan -E "$PATH_RE" | grep -v -E '/home/pi/|Users[\\/]+<you>|Users[\\/]+\.\.\.' || true)"
[ -z "$out" ] || { echo "  note: absolute personal paths (not blocking; please clean up):"; echo "$out" | cut -c1-160 | sed 's/^/      /'; }
echo "repo_sync: size + secret checks passed."

# ---- tests ------------------------------------------------------------------------------------
PY=""
for p in .venv/Scripts/python .venv/Scripts/python.exe .venv/bin/python; do [ -x "$p" ] && { PY="$p"; break; }; done
TEST_LINE="tests: not run (no .venv)"
PREFIX=""
if [ -n "$PY" ]; then
    echo "repo_sync: running tests..."
    LOG="$(mktemp)"
    if "$PY" -m unittest discover -s tests -p "test_*.py" >"$LOG" 2>&1; then
        TEST_LINE="tests: $(grep -E '^Ran [0-9]+ tests' "$LOG" | head -n1 | sed 's/ in .*//'), OK"
    else
        summary="$(grep -E '^FAILED' "$LOG" | tail -n1)"
        TEST_LINE="tests: $(grep -E '^Ran [0-9]+ tests' "$LOG" | head -n1 | sed 's/ in .*//'), ${summary:-FAILED (see log)}"
        PREFIX="WIP: "
        tail -n 5 "$LOG" | sed 's/^/  /'
    fi
    rm -f "$LOG"
fi
echo "repo_sync: $TEST_LINE"

# ---- commit + push ----------------------------------------------------------------------------
git add -A
if git diff --cached --quiet; then
    echo "repo_sync: nothing to commit after staging."; exit 0
fi
echo "repo_sync: committing:"
git diff --cached --stat | tail -n 15 | sed 's/^/  /'
git commit -q -F - <<EOF
${PREFIX}${MSG}

${TEST_LINE}

${TRAILER}
EOF
echo "repo_sync: committed $(git rev-parse --short HEAD) on '$BRANCH'."
git push -u origin "$BRANCH"
echo "repo_sync: pushed '$BRANCH'."
