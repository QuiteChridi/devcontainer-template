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
# the deliberate mounts. Pseudo filesystems, the container's own overlay root and
# Podman/crun runtime tmpfs files (resolv.conf, hosts, ...) are not host data.
unexpected_host_mounts() {
    awk -v ws="$workspace" -v dc="$devcontainer_dir" -v cl="$HOME/.claude" '
        { for (i = 7; $i != "-"; i++); fstype = $(i + 1); root = $4; mnt = $5 }
        mnt == ws || mnt == dc || mnt == cl { next }
        fstype ~ /^(proc|sysfs|cgroup2?|devpts|mqueue|devtmpfs|securityfs|debugfs|tracefs|bpf|pstore|hugetlbfs|fusectl|configfs)$/ { next }
        fstype == "overlay" && mnt == "/" { next }
        fstype == "tmpfs" && (root == "/" || root ~ /^\/(containers\/overlay-containers|crun)\//) { next }
        { print mnt }
    ' /proc/self/mountinfo
}
only_expected_host_mounts() { [ -z "$(unexpected_host_mounts)" ]; }

# ~/.claude must come from a named volume, not a bind mount of a host directory.
claude_dir_is_volume() {
    awk -v cl="$HOME/.claude" '$5 == cl && $4 ~ /\/volumes\/[^\/]+\/_data$/ { found = 1 } END { exit !found }' \
        /proc/self/mountinfo
}

# A ~/.gitconfig you create in the container is fine; settings that hand out
# host credentials or pull in host files are not.
gitconfig_has_no_host_settings() {
    [ ! -e "$HOME/.gitconfig" ] && return 0
    ! git config --global --name-only --list |
        grep -qiE '^(credential\.|include\.|includeif\.|core\.sshcommand$|core\.askpass$)'
}

# Env vars that forward git or SSH authentication from the host: the SSH agent,
# askpass helpers and the IDE's IPC channels.
no_forwarded_auth_env() {
    local v
    for v in SSH_AUTH_SOCK GIT_ASKPASS SSH_ASKPASS VSCODE_GIT_IPC_HANDLE \
             VSCODE_GIT_ASKPASS_NODE VSCODE_GIT_ASKPASS_MAIN \
             REMOTE_CONTAINERS_IPC REMOTE_CONTAINERS_SOCKETS; do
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

# Tries to create a file and removes it again if that worked.
devcontainer_is_read_only() {
    local probe
    [ -d "$devcontainer_dir" ] || return 1
    probe="$(mktemp -p "$devcontainer_dir" .rwtest.XXXXXX 2>/dev/null)" || return 0
    rm -f "$probe"
    return 1
}

# Sandbox runs in a user namespace, mapped to the host user
check "in a user namespace (container root is not host root)" in_user_namespace
check "workspace is owned by and writable for vscode" workspace_owned_and_writable

# Host files are not visible
check "no host ~/.ssh"                 test ! -e "$HOME/.ssh"
check "~/.gitconfig has no credential/include settings" gitconfig_has_no_host_settings
check "only workspace, .devcontainer and ~/.claude are mounted from host" only_expected_host_mounts

# Credentials are not forwarded
check "no forwarded auth env vars (SSH agent, askpass, IDE IPC)" no_forwarded_auth_env
check "no forwarded auth sockets in /tmp" no_forwarded_auth_sockets
check "no git credential helper"       bash -c '[ -z "$(git config --get-all credential.helper)" ]'

# Container config is protected
check ".devcontainer is read-only"     devcontainer_is_read_only

# Claude state is in the volume
check "~/.claude is a named volume"    claude_dir_is_volume
check "CLAUDE_CONFIG_DIR is set"       test "${CLAUDE_CONFIG_DIR:-}" = "$HOME/.claude"
check "~/.claude is writable"          test -w "$HOME/.claude"

# Name what tripped the mount check, so a FAIL is actionable.
unexpected="$(unexpected_host_mounts)"
[ -n "$unexpected" ] && printf '      unexpected mount: %s\n' $unexpected

exit $fail
