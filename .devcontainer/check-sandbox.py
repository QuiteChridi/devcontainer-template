#!/usr/bin/env python3
# Run INSIDE the container: python3 .devcontainer/check-sandbox.py
# Asserts the sandbox properties this template is meant to give you.

import sys
import fnmatch
import os
import pwd
import re
import shutil
import stat
import subprocess
import tempfile

# Pseudo filesystems hold no host data.
PSEUDO_FS = {"proc", "sysfs", "cgroup", "cgroup2", "devpts", "mqueue", "devtmpfs", "securityfs", "debugfs",
             "tracefs", "bpf", "pstore", "hugetlbfs", "fusectl", "configfs"}
             
# Podman/crun runtime tmpfs files (resolv.conf, hosts, ...).
RUNTIME_TMPFS_ROOT = re.compile(r"/(containers/overlay-containers|crun)/")
NAMED_VOLUME_ROOT = re.compile(r"/volumes/[^/]+/_data$")
# Docker's container network files, bind-mounted from its own storage.
DOCKER_NETWORK_FILES = {"/etc/resolv.conf", "/etc/hostname", "/etc/hosts"}

# Env vars that forward git or SSH authentication from the host: the SSH agent,
# askpass helpers, the IDE's IPC channels and tracker tokens. Tracker logins live
# in their volumes, so a token in the environment came from the launcher.
FORWARDED_AUTH_ENV = [
    "SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS", "VSCODE_GIT_IPC_HANDLE",
    "VSCODE_GIT_ASKPASS_NODE", "VSCODE_GIT_ASKPASS_MAIN",
    "REMOTE_CONTAINERS_IPC", "REMOTE_CONTAINERS_SOCKETS",
    "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
    "GITLAB_TOKEN", "GL_TOKEN", "GITLAB_ACCESS_TOKEN", "OAUTH_TOKEN",
]

# Git config keys that pull in host files or authentication.
HOST_GIT_SETTING = re.compile(r"^(include\.|includeif\.|core\.sshcommand$|core\.askpass$)", re.IGNORECASE)

# Sockets that forward SSH agents (auth-agent*) and the IDE's SSH, git and
# container connection.
FORWARDING_SOCKET_PATHS = ["/tmp/auth-agent*"]
FORWARDING_SOCKET_NAMES = ["vscode-ssh-auth-*", "vscode-git-*", "vscode-remote-containers-ipc-*"]


def mounts(mountinfo):
    """(root, mount point, filesystem type, mount options) of each mountinfo
    line. The optional fields run from the 7th field up to the "-" separator."""
    for text in mountinfo.splitlines():
        fields = text.split()
        if "-" in fields[6:]:
            yield fields[3], fields[4], fields[fields.index("-", 6) + 1], fields[5].split(",")


def unexpected_host_mounts(mountinfo, workspace, devcontainer_dir, home):
    """Every mount point that is backed by a host filesystem and isn't one of the
    deliberate mounts. Pseudo filesystems, the container's own overlay root,
    Podman/crun runtime tmpfs files and Docker's network files are not host data."""
    deliberate = {workspace, devcontainer_dir, home + "/.claude", home + "/.config/gh", home + "/.config/glab-cli",
                  home + "/.gemini", home + "/.gemini/GEMINI.md", home + "/.gemini/config/skills"}
    found = []
    for root, mount_point, fstype, _ in mounts(mountinfo):
        if mount_point in deliberate or mount_point in DOCKER_NETWORK_FILES or fstype in PSEUDO_FS:
            continue
        if fstype == "overlay" and mount_point == "/":
            continue
        if fstype == "tmpfs" and (root == "/" or RUNTIME_TMPFS_ROOT.match(root)):
            continue
        found.append(mount_point)
    return found


def is_named_volume(mountinfo, mount_point):
    """The deliberate non-workspace mounts must come from named volumes, not bind
    mounts of host directories."""
    return any(m == mount_point and NAMED_VOLUME_ROOT.search(root) is not None
               for root, m, _, _ in mounts(mountinfo))


def is_read_only_mount(mountinfo, mount_point):
    """The host files mounted into the sandbox must be mounted read-only."""
    return any(m == mount_point and "ro" in options for _, m, _, options in mounts(mountinfo))


def git_config(workspace, *args):
    return subprocess.run(["git", "-C", workspace, "config"] + list(args), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def gitconfig_has_no_host_settings(workspace):
    """Git config you create in the container is fine; settings that pull in host
    files or authentication are not, in any scope (system, global, repo, or env
    vars like GIT_CONFIG_PARAMETERS). Credential helpers are checked separately."""
    r = git_config(workspace, "--name-only", "--list")
    if r.returncode != 0:
        return False
    keys = r.stdout.decode("utf-8", "surrogateescape").splitlines()
    return not any(HOST_GIT_SETTING.match(key) for key in keys)


def credential_helpers_are_tracker_clis(workspace):
    """Every credential helper in any git config scope, URL-scoped ones included,
    must be empty (resets the list) or exactly the container's gh or glab, which
    only hand out the token from their own login volume. Anything else, such as
    an IDE's forwarding helper, could reach host credentials."""
    allowed = {""}
    for cli in ["gh", "glab"]:
        allowed.add("!{} auth git-credential".format(cli))
        path = shutil.which(cli)
        if path:
            allowed.add("!{} auth git-credential".format(path))
    r = git_config(workspace, "-z", "--get-regexp", r"^credential\..*helper$")
    # Exit 1 means no helper is set; anything else (e.g. a config git can't
    # parse) means the helpers couldn't be read, which must not pass.
    if r.returncode == 1:
        return True
    if r.returncode != 0:
        return False
    # NUL-terminated entries of "key\nvalue".
    for entry in r.stdout.decode("utf-8", "surrogateescape").split("\0")[:-1]:
        if "\n" not in entry:
            return False  # helper key without a value
        # Whole-string comparison: a value may span several lines, and git runs all of them.
        if entry.split("\n", 1)[1] not in allowed:
            return False
    return True


def no_forwarded_auth_env():
    return not any(os.environ.get(v) for v in FORWARDED_AUTH_ENV)


def listdir(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def is_forwarding_socket(path):
    try:
        if not stat.S_ISSOCK(os.lstat(path).st_mode):
            return False
    except OSError:
        return False
    name = os.path.basename(path)
    return (any(fnmatch.fnmatchcase(path, p) for p in FORWARDING_SOCKET_PATHS)
            or any(fnmatch.fnmatchcase(name, p) for p in FORWARDING_SOCKET_NAMES))


def no_forwarded_auth_sockets():
    """Forwarding sockets stay usable even with the env vars unset. Looks two
    levels deep in /tmp; only checks they exist by name, never connects to them."""
    for name in listdir("/tmp"):
        path = os.path.join("/tmp", name)
        if is_forwarding_socket(path):
            return False
        if os.path.isdir(path) and not os.path.islink(path):
            if any(is_forwarding_socket(os.path.join(path, n)) for n in listdir(path)):
                return False
    return True


def in_user_namespace():
    """Container root must not be host root. A rootful engine gives the identity
    map "0 0 4294967295"; a user namespace maps uid 0 to some other host uid or range."""
    with open("/proc/self/uid_map") as f:
        return not any(line.split() == ["0", "0", "4294967295"] for line in f)


def user_name(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return None


def workspace_owned_and_writable(workspace):
    """A broken uid mapping shows up as a workspace that vscode doesn't own."""
    return (user_name(os.stat(workspace).st_uid) == "vscode" and user_name(os.geteuid()) == "vscode"
            and os.access(workspace, os.W_OK))


def workspace_usable_without_user_namespace(workspace):
    """Under Docker without a user namespace the workspace owner says nothing
    about the uid mapping (and is root on Windows/WSL2 mounts), so only the
    user is checked: a non-root vscode that can write the workspace."""
    return user_name(os.geteuid()) == "vscode" and os.geteuid() != 0 and os.access(workspace, os.W_OK)


def devcontainer_is_read_only(devcontainer_dir):
    """Tries to create a file and removes it again if that worked."""
    if not os.path.isdir(devcontainer_dir):
        return False
    try:
        fd, probe = tempfile.mkstemp(prefix=".rwtest.", dir=devcontainer_dir)
    except OSError:
        return True
    os.close(fd)
    os.remove(probe)
    return False


def read_mountinfo():
    with open("/proc/self/mountinfo") as f:
        return f.read()


def main():
    devcontainer_dir = os.path.dirname(os.path.abspath(__file__))
    workspace = os.path.dirname(devcontainer_dir)
    home = os.environ.get("HOME", "")
    failed = []

    def check(description, test):
        # A check that can't run (e.g. an unreadable file) fails.
        try:
            ok = bool(test())
        except Exception:
            ok = False
        print(("ok    " if ok else "FAIL  ") + description, flush=True)
        if not ok:
            failed.append(description)

    def host_mounts():
        return unexpected_host_mounts(read_mountinfo(), workspace, devcontainer_dir, home)

    def named_volume(mount_point):
        return lambda: is_named_volume(read_mountinfo(), mount_point)

    # Sandbox runs in a user namespace, mapped to the host user. Docker usually
    # runs rootful without one; there only the user is checked.
    if os.path.exists("/.dockerenv") and not in_user_namespace():
        print("info  Using docker does not enforce namespace check", flush=True)
        check("running as non-root vscode and workspace is writable",
              lambda: workspace_usable_without_user_namespace(workspace))
    else:
        check("in a user namespace (container root is not host root)", in_user_namespace)
        check("workspace is owned by and writable for vscode user", lambda: workspace_owned_and_writable(workspace))

    # Host files are not visible
    check("no host ~/.ssh", lambda: not os.path.exists(home + "/.ssh"))
    check("git config has no include/ssh/askpass settings", lambda: gitconfig_has_no_host_settings(workspace))
    check("only workspace, .devcontainer, ~/.claude, ~/.gemini and tracker logins are mounted",
          lambda: not host_mounts())

    # Credentials are not forwarded
    check("no forwarded auth env vars (SSH agent, askpass, IDE IPC, tokens)", no_forwarded_auth_env)
    check("no forwarded auth sockets in /tmp", no_forwarded_auth_sockets)
    check("git credential helpers are only gh/glab", lambda: credential_helpers_are_tracker_clis(workspace))

    # Container config is protected
    check(".devcontainer is read-only", lambda: devcontainer_is_read_only(devcontainer_dir))

    # Claude state is in the volume
    check("~/.claude is a named volume", named_volume(home + "/.claude"))
    check("CLAUDE_CONFIG_DIR is set", lambda: os.environ.get("CLAUDE_CONFIG_DIR", "") == home + "/.claude")
    check("~/.claude is writable", lambda: os.access(home + "/.claude", os.W_OK))

    # Antigravity state is in its volume; the host rules and skills are read-only
    check("~/.gemini is a named volume", named_volume(home + "/.gemini"))
    check("~/.gemini is writable", lambda: os.access(home + "/.gemini", os.W_OK))
    for path in ("/.gemini/GEMINI.md", "/.gemini/config/skills"):
        check("~" + path + " is read-only", lambda path=path: is_read_only_mount(read_mountinfo(), home + path))

    # Tracker logins are in their volumes
    check("~/.config/gh is a named volume", named_volume(home + "/.config/gh"))
    check("~/.config/glab-cli is a named volume", named_volume(home + "/.config/glab-cli"))

    # Name what tripped the mount check, so a FAIL is actionable.
    try:
        for mount_point in host_mounts():
            print("      unexpected mount: " + mount_point)
    except OSError:
        pass

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
