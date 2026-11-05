#!/usr/bin/env bash
# Tests for `sandbox check-config`, the merge checks that merge-draft,
# sandbox update and CI run on a template config. Runs anywhere: bash tests/check-config.sh
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
failures=0

# Run check-config on a fresh copy of the template config after <setup> changes it.
# A failure must name the reason, so an unrelated error doesn't count as a refusal.
# Usage: expect <pass|fail> <description> <setup command, run in the copy> [reason]
expect() {
    local want="$1" desc="$2" setup="$3" reason="${4:-}" dir got
    dir="$(mktemp -d "$tmp/case.XXXXXX")"
    cp -R "$root/.devcontainer/." "$dir/"
    (cd "$dir" && eval "$setup")
    if "$root/bin/sandbox" check-config "$dir" >"$tmp/out" 2>&1; then got=pass; else got=fail; fi
    if [ "$got" = fail ] && ! grep -qF -- "$reason" "$tmp/out"; then
        got="fail without '$reason'"
    fi
    if [ "$got" = "$want" ]; then
        echo "ok    $desc"
    else
        echo "FAIL  $desc (expected $want, got $got)"
        sed 's/^/      /' "$tmp/out"
        failures=$((failures + 1))
    fi
}

expect pass "the template config passes" ":"
special="only regular files and directories"
expect fail "a symlink is refused" "ln -s /etc/passwd evil" "$special"
expect fail "a symlink in a subdirectory is refused" "mkdir sub && ln -s ../devcontainer.json sub/link" "$special"
expect fail "a FIFO is refused" "mkfifo pipe" "$special"
expect fail "initializeCommand is refused" "echo '\"initializeCommand\": \"id\"' >> devcontainer.json" initializeCommand
expect fail "initializeCommand in any file is refused" "echo initializeCommand > notes.txt" "notes.txt"
expect fail "a \\u escape is refused" "echo '\"\\u0069nitializeCommand\": \"id\"' >> devcontainer.json" "\\u escapes"
expect fail "an unreadable file is refused" "echo x > secret && chmod 000 secret" "couldn't read"
expect fail "an unreadable directory is refused" "mkdir -p hidden/sub && chmod 000 hidden" "couldn't read"
chmod -R u+rwx "$tmp"   # let the trap clean up the unreadable cases

# Without a directory to check, check-config must fail, not pass vacuously.
expect_usage_error() {
    if "$root/bin/sandbox" check-config "$@" >/dev/null 2>&1; then
        echo "FAIL  check-config $* should fail"; failures=$((failures + 1))
    else
        echo "ok    check-config $* fails"
    fi
}
expect_usage_error
expect_usage_error "$tmp/does-not-exist"

[ "$failures" -eq 0 ] || { echo "$failures failed."; exit 1; }
echo "All passed."
