#!/bin/bash
# Run INSIDE the container: bash .devcontainer/check-sandbox.sh
# Asserts the sandbox properties this template is meant to give you.
fail=0
check() { # check "description" <command...>  (passes if command succeeds)
    local desc=$1; shift
    if "$@" >/dev/null 2>&1; then echo "ok    $desc"; else echo "FAIL  $desc"; fail=1; fi
}

# Resolve paths from the script's location so the result doesn't depend on $PWD.
devcontainer_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
workspace="$(dirname "$devcontainer_dir")"

# Prints every mount point that is backed by a host filesystem and isn't one of
# the deliberate mounts. Pseudo filesystems, the container's own overlay root,
# Podman/crun runtime tmpfs files, and Docker's container network files
# (resolv.conf, hostname, hosts) are not host data.
unexpected_host_mounts() {
    awk -v ws="$workspace" -v dc="$devcontainer_dir" -v cl="$HOME/.claude" \
        -v gh="$HOME/.config/gh" -v gl="$HOME/.config/glab-cli" \
        -v gm="$HOME/.gemini" -v gmd="$HOME/.gemini/GEMINI.md" \
        -v gsk="$HOME/.gemini/config/skills" -v gcf="$HOME/.gemini/config/config.json" '
        { for (i = 7; $i != "-"; i++); fstype = $(i + 1); root = $4; mnt = $5 }
        mnt == ws || mnt == dc || mnt == cl || mnt == gh || mnt == gl || mnt == gm || mnt == gmd || mnt == gsk || mnt == gcf { next }
        mnt == "/etc/resolv.conf" || mnt == "/etc/hostname" || mnt == "/etc/hosts" { next }
        fstype ~ /^(proc|sysfs|cgroup2?|devpts|mqueue|devtmpfs|securityfs|debugfs|tracefs|bpf|pstore|hugetlbfs|fusectl|configfs)$/ { next }
        fstype == "overlay" && mnt == "/" { next }
        fstype == "tmpfs" && (root == "/" || root ~ /^\/(containers\/overlay-containers|crun)\//) { next }
        { print mnt }
    ' /proc/self/mountinfo
}
only_expected_host_mounts() { [ -z "$(unexpected_host_mounts)" ]; }

# The deliberate non-workspace mounts must come from named volumes, not bind
# mounts of host directories.
is_named_volume() { # is_named_volume <mount point>
    awk -v mnt="$1" '$5 == mnt && $4 ~ /\/volumes\/[^\/]+\/_data$/ { found = 1 } END { exit !found }' \
        /proc/self/mountinfo
}

# Verifies that <mount point> is mounted read-only in /proc/self/mountinfo.
mount_is_read_only() {
    awk -v mnt="$1" '$5 == mnt && $6 ~ /(^|,)ro(,|$)/ { found = 1 } END { exit !found }' \
        /proc/self/mountinfo
}

# Git config you create in the container is fine; settings that pull in host
# files or authentication are not, in any scope (system, global, repo, or env
# vars like GIT_CONFIG_PARAMETERS). Credential helpers are checked separately.
gitconfig_has_no_host_settings() {
    local keys
    keys="$(git -C "$workspace" config --name-only --list)" || return 1
    ! grep -qiE '^(include\.|includeif\.|core\.sshcommand$|core\.askpass$)' <<<"$keys"
}

# Every credential helper in any git config scope, URL-scoped ones included, must
# be empty (resets the list) or exactly the container's gh or glab, which only
# hand out the token from their own login volume. Anything else, such as an IDE's
# forwarding helper, could reach host credentials.
credential_helpers_are_tracker_clis() {
    local entries entry value allowed=("") cli path a ok
    for cli in gh glab; do
        allowed+=("!$cli auth git-credential")
        path="$(command -v "$cli")" && allowed+=("!$path auth git-credential")
    done
    # NUL-separated entries, then git's exit status as the last element. Exit 1
    # means no helper is set; anything else (e.g. a config git can't parse) means
    # the helpers couldn't be read, which must not pass.
    mapfile -d '' entries < <(git -C "$workspace" config -z --get-regexp '^credential\..*helper$'; printf 'rc=%s' $?)
    case "${entries[-1]}" in rc=0) ;; rc=1) return 0 ;; *) return 1 ;; esac
    unset 'entries[-1]'
    for entry in "${entries[@]}"; do
        [[ $entry == *$'\n'* ]] || return 1 # helper key without a value
        value="${entry#*$'\n'}"
        # Whole-string comparison: a value may span several lines, and git runs all of them.
        ok=no
        for a in "${allowed[@]}"; do [[ $value == "$a" ]] && ok=yes; done
        [ "$ok" = yes ] || return 1
    done
}

# Env vars that forward git or SSH authentication from the host: the SSH agent,
# askpass helpers, the IDE's IPC channels and tracker tokens. Tracker logins live
# in their volumes, so a token in the environment came from the launcher.
no_forwarded_auth_env() {
    local v
    for v in SSH_AUTH_SOCK GIT_ASKPASS SSH_ASKPASS VSCODE_GIT_IPC_HANDLE \
             VSCODE_GIT_ASKPASS_NODE VSCODE_GIT_ASKPASS_MAIN \
             REMOTE_CONTAINERS_IPC REMOTE_CONTAINERS_SOCKETS \
             GH_TOKEN GITHUB_TOKEN GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN \
             GITLAB_TOKEN GL_TOKEN GITLAB_ACCESS_TOKEN OAUTH_TOKEN; do
        [ -n "${!v:-}" ] && return 1
    done
    return 0
}

# Forwarding sockets stay usable even with the env vars unset: forwarded SSH
# agents (auth-agent*) and IDE IPC sockets for SSH, git and the container
# connection. Only checks they exist by name; never connects to them.
no_forwarded_auth_sockets() {
    [ -z "$(find /tmp -maxdepth 2 -type s \( -path '/tmp/auth-agent*' \
        -o -name 'vscode-ssh-auth-*' -o -name 'vscode-git-*' \
        -o -name 'vscode-remote-containers-ipc-*' \) 2>/dev/null)" ]
}

# Container root must not be host root. A rootful engine gives the identity map
# "0 0 4294967295"; a user namespace maps uid 0 to some other host uid or range.
in_user_namespace() {
    ! awk '$1 == 0 && $2 == 0 && $3 == 4294967295 { found = 1 } END { exit !found }' /proc/self/uid_map
}

# A broken uid mapping shows up as a workspace that vscode doesn't own.
workspace_owned_and_writable() {
    [ "$(stat -c %U "$workspace")" = vscode ] && [ "$(id -un)" = vscode ] && [ -w "$workspace" ]
}

# Under Docker (including Windows/WSL2), enforce running as non-root vscode
# with a writable workspace even when /mnt/c ownership reports as root.
workspace_usable_in_docker() {
    [ "$(id -un)" = vscode ] && [ "$(id -u)" -ne 0 ] && [ -w "$workspace" ]
}

# Tries to create a file and removes it again if that worked.
devcontainer_is_read_only() {
    local probe
    [ -d "$devcontainer_dir" ] || return 1
    probe="$(mktemp -p "$devcontainer_dir" .rwtest.XXXXXX 2>/dev/null)" || return 0
    rm -f "$probe"
    return 1
}

# Sandbox user isolation and workspace access
if [ -f /.dockerenv ]; then
    if in_user_namespace; then
        check "in a user namespace (container root is not host root)" in_user_namespace
    else
        echo "info  Using docker does not enforce namespace check"
    fi
    check "running as non-root vscode and workspace is writable" workspace_usable_in_docker
else
    check "in a user namespace (container root is not host root)" in_user_namespace
    check "workspace is owned by and writable for vscode" workspace_owned_and_writable
fi

# Host files are not visible
check "no host ~/.ssh"                 test ! -e "$HOME/.ssh"
check "git config has no include/ssh/askpass settings" gitconfig_has_no_host_settings
check "only workspace, .devcontainer, ~/.claude, ~/.gemini and tracker logins are mounted" only_expected_host_mounts

# Credentials are not forwarded
check "no forwarded auth env vars (SSH agent, askpass, IDE IPC, tokens)" no_forwarded_auth_env
check "no forwarded auth sockets in /tmp" no_forwarded_auth_sockets
check "git credential helpers are only gh/glab" credential_helpers_are_tracker_clis

# Container config is protected
check ".devcontainer is read-only"     devcontainer_is_read_only

# Claude state is in the volume
check "~/.claude is a named volume"    is_named_volume "$HOME/.claude"
check "CLAUDE_CONFIG_DIR is set"       test "${CLAUDE_CONFIG_DIR:-}" = "$HOME/.claude"
check "~/.claude is writable"          test -w "$HOME/.claude"

# Antigravity state and config
check "~/.gemini is a named volume"    is_named_volume "$HOME/.gemini"
check "~/.gemini is writable"          test -w "$HOME/.gemini"
check "~/.gemini/GEMINI.md is read-only" mount_is_read_only "$HOME/.gemini/GEMINI.md"
check "~/.gemini/config/skills is read-only" mount_is_read_only "$HOME/.gemini/config/skills"
check "~/.gemini/config/config.json is read-only" mount_is_read_only "$HOME/.gemini/config/config.json"

# Tracker logins are in their volumes
check "~/.config/gh is a named volume" is_named_volume "$HOME/.config/gh"
check "~/.config/glab-cli is a named volume" is_named_volume "$HOME/.config/glab-cli"

# Name what tripped the mount check, so a FAIL is actionable.
unexpected="$(unexpected_host_mounts)"
[ -n "$unexpected" ] && printf '      unexpected mount: %s\n' $unexpected

exit $fail
