# Development tasks for this template repo. Run on the HOST.
# This file is writable from the sandbox; read changes to it before running it.
# It is not part of the template config, so repos that copy .devcontainer/ don't get it.

workspace := justfile_directory()
config := workspace / ".devcontainer"
draft := workspace / ".devcontainer-draft"
launcher := workspace / "bin" / "sandbox"
installed := env("HOME") / ".local" / "bin" / "sandbox"

# Copy the sandbox command to ~/.local/bin after showing what changes
install: _host
    #!/usr/bin/env bash
    set -euo pipefail
    # Snapshot first, so the sandbox can't change the script between review and install.
    staged="$(mktemp)"
    trap 'rm -f "$staged"' EXIT
    cp '{{launcher}}' "$staged"
    if [ -e '{{installed}}' ] && diff -q '{{installed}}' "$staged" >/dev/null; then
        echo "{{installed}} is up to date."
        exit 0
    fi
    diff -uN '{{installed}}' "$staged" || true
    echo
    echo "This script runs on this host, in every repo you start a sandbox for."
    read -r -p "Install it to {{installed}}? [y/N] " answer
    if [ "$answer" != y ]; then
        echo "Not installed; nothing changed."
        exit 0
    fi
    # A copy, never a symlink: the source is writable from the sandbox.
    install -D -m 0755 "$staged" '{{installed}}'
    echo "Installed {{installed}}."
    case ":$PATH:" in
        *":$(dirname '{{installed}}'):"*) ;;
        *) echo "Note: $(dirname '{{installed}}') isn't on your PATH." ;;
    esac

# Copy the template config into the config draft, where the sandbox may edit it
draft: _host
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -e '{{draft}}' ]; then
        echo "A config draft already exists at {{draft}}; merge or delete it first." >&2
        exit 1
    fi
    cp -R --preserve=mode,timestamps '{{config}}' '{{draft}}'
    echo "Config draft created at {{draft}}"

# Review the config draft and, on confirmation, make it the template config
merge-draft: _host
    #!/usr/bin/env bash
    set -euo pipefail
    if [ ! -d '{{draft}}' ]; then
        echo "No config draft at {{draft}}; create one with 'just draft'." >&2
        exit 1
    fi
    # Only a fixed list of tools, never the variable itself, so it can't run arbitrary commands.
    difftool="${MERGE_DRAFT_DIFFTOOL:-}"
    case "$difftool" in
        "")
            # Meld when it can open a window, e.g. not over plain SSH; git diff otherwise.
            if command -v meld >/dev/null && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
                difftool=meld
            else
                difftool=git
            fi
            ;;
        git) ;;
        meld)
            if ! command -v meld >/dev/null; then
                echo "MERGE_DRAFT_DIFFTOOL=meld, but meld isn't on your PATH." >&2
                exit 1
            fi
            ;;
        *)
            echo "Unsupported MERGE_DRAFT_DIFFTOOL '$difftool'; leave it unset or use 'meld' or 'git'." >&2
            exit 1
            ;;
    esac
    # Snapshot the draft outside the workspace and check, show and merge only the
    # snapshot, so the sandbox can't change it between review and merge.
    review="$(mktemp -d)"
    trap 'rm -rf "$review"' EXIT
    staged="$review/draft"
    mkdir "$staged"
    cp -R --preserve=mode,timestamps '{{draft}}/.' "$staged/"
    check_staged() {
        # A symlink would let the sandbox change the merged file's content after review.
        if [ -n "$(find "$staged" ! -type f ! -type d -print -quit)" ]; then
            (cd "$staged" && find . ! -type f ! -type d) >&2
            echo "Refusing to merge: the config draft may only contain regular files and directories." >&2
            exit 1
        fi
        # The one devcontainer.json hook the launcher runs on the host.
        if grep -rlF initializeCommand "$staged" >&2; then
            echo "Refusing to merge: the files above contain initializeCommand, which runs on the host." >&2
            exit 1
        fi
        # JSON can spell a key with \u escapes, which the check above wouldn't see.
        if grep -rlE '\\u[0-9a-fA-F]{4}' "$staged" >&2; then
            echo "Refusing to merge: the files above contain \\u escapes, which could hide initializeCommand." >&2
            exit 1
        fi
    }
    check_staged
    if diff -r '{{config}}' "$staged" >/dev/null; then
        echo "The config draft matches the template config; nothing to merge."
        exit 0
    fi
    # Show a copy of the template config next to the snapshot, so both sides get short paths.
    cp -R --preserve=mode,timestamps '{{config}}' "$review/config"
    if [ "$difftool" = meld ]; then
        meld "$review/config" "$staged"
        # Edits made in Meld land in the snapshot, so check it again.
        check_staged
        if diff -r '{{config}}' "$staged" >/dev/null; then
            echo "After your edits, the config draft matches the template config; nothing to merge."
            exit 0
        fi
    else
        # GIT_DIR keeps git from finding a repo, so it reads only system and global
        # config: the workspace's .git/config and a .git in the snapshot are writable
        # from the sandbox and could set a pager or diff command that runs on the host.
        (cd "$review" && GIT_DIR=/nonexistent git diff --no-index --color config draft) || [ $? -eq 1 ]
    fi
    echo
    read -r -p "Replace the template config with the config draft? [y/N] " answer
    if [ "$answer" != y ]; then
        echo "Not merged; nothing changed."
        exit 0
    fi
    # Mirror the snapshot exactly, deletions included. Replace the contents, not
    # the directory: the running sandbox's read-only mount is bound to this one.
    find '{{config}}' -mindepth 1 -delete
    cp -R --preserve=mode,timestamps "$staged/." '{{config}}/'
    rm -rf '{{draft}}'
    echo "Merged. Run 'sandbox rebuild' for the sandbox to pick up the change."

[private]
_host:
    @if [ -f /run/.containerenv ] || [ -f /.dockerenv ]; then echo "Run this on the host, not inside the container." >&2; exit 1; fi
