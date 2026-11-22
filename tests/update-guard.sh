#!/usr/bin/env bash
# Tests that `sandbox update` refuses to run in the template repo itself, which
# is developed on GitLab and released on GitHub, and only there.
# Needs no network or container. Runs anywhere: bash tests/update-guard.sh
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
failures=0

# SANDBOX_TEST skips the sandbox command's "not inside a container" guard.
export SANDBOX_TEST=1
# update checks for the devcontainers CLI first; it never calls it.
mkdir "$tmp/bin"
printf '#!/bin/sh\nexit 1\n' > "$tmp/bin/devcontainer"
chmod +x "$tmp/bin/devcontainer"
export PATH="$tmp/bin:$PATH"
# Past the guard, update clones the template repo; make that fail at once
# instead of reaching the network.
export GIT_ALLOW_PROTOCOL=file

refusal="this is the template repo"

# Usage: expect <refused|allowed> <remote url>
expect() {
    local want="$1" url="$2" repo got
    repo="$(mktemp -d "$tmp/repo.XXXXXX")"
    git -C "$repo" init -q
    git -C "$repo" remote add origin "$url"
    (cd "$repo" && "$root/bin/sandbox" update) >"$tmp/out" 2>&1
    if grep -qF "$refusal" "$tmp/out"; then got=refused; else got=allowed; fi
    if [ "$got" = "$want" ]; then
        echo "ok    $want: $url"
    else
        echo "FAIL  $url (expected $want, got $got)"
        sed 's/^/      /' "$tmp/out"
        failures=$((failures + 1))
    fi
}

expect refused git@github.com:QuiteChridi/devcontainer-template.git
expect refused https://github.com/QuiteChridi/devcontainer-template
expect refused git@gitlab.com:schmidiandchridi-group/devcontainer-template.git
expect refused https://gitlab.com/schmidiandchridi-group/devcontainer-template.git
expect refused https://gitlab.com/schmidiandchridi-group/devcontainer-template
expect allowed git@gitlab.com:someone-else/my-app.git
expect allowed git@github.com:someone-else/devcontainer-template.git

[ "$failures" -eq 0 ] || { echo "$failures failed."; exit 1; }
echo "All passed."
