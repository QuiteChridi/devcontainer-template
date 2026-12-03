#!/usr/bin/env python3
# Run INSIDE the container: python3 .devcontainer/check-sandbox.py
# Asserts the sandbox properties this template is meant to give you.

import sys
import collections
import fnmatch
import json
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

# The per-repo overrides in .devcontainer/, a local Feature that enables the
# optional features through its "dependsOn".
LOCAL = "local"

# A mount that a sandbox-check.json declares: its target, its type ("volume"
# or "bind"), whether it's read-only, and the folder that declares it
# (relative to .devcontainer/).
Mount = collections.namedtuple("Mount", ["target", "type", "readonly", "declared_by"])

# One sandbox-check.json: its mounts (Mount), the CLIs allowed as git
# credential helpers, and the mount targets it overrides. Its "warning" is
# for the sandbox command; the check only validates it.
Declaration = collections.namedtuple("Declaration", ["mounts", "credential_helpers", "overrides"])
SANDBOX_CHECK_KEYS = ("mounts", "credential_helpers", "warning")
COMMAND_NAME = re.compile(r"^[A-Za-z0-9._-]+$")

# What local/ and a feature may declare, and their own check, run as a
# separate process.
SANDBOX_CHECK = "sandbox-check.json"
FEATURE_CHECK = "check.py"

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


def unexpected_host_mounts(mountinfo, workspace, devcontainer_dir, home, declared=()):
    """Every mount point that is backed by a host filesystem and isn't one of the
    deliberate mounts: the core ones (the workspace and .devcontainer/) and
    the <declared> ones (see declared_mounts). Pseudo filesystems, the
    container's own overlay root, Podman/crun runtime tmpfs files and Docker's
    network files are not host data."""
    deliberate = {workspace, devcontainer_dir}
    deliberate.update(mount.target for mount in declared)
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


def matches_declaration(mountinfo, mount):
    """The mount at a declared target has the declared properties: a named
    volume or a bind, read-only or writable. Of several mounts at the target,
    the last one is the one that is visible."""
    found = [(root, options) for root, m, _, options in mounts(mountinfo) if m == mount.target]
    if not found:
        return False
    root, options = found[-1]
    is_volume = NAMED_VOLUME_ROOT.search(root) is not None
    return is_volume == (mount.type == "volume") and ("ro" in options) == mount.readonly


def read_json(path):
    """Strict JSON: the devcontainers CLI may not take comments in Feature
    metadata, and the sandbox command reads it with json."""
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        raise ValueError("{}: no such file".format(path))
    try:
        return json.loads(text)
    except ValueError:
        raise ValueError("{}: not valid JSON".format(path))


def enabled_features(devcontainer_dir):
    """The folders of local/ and of every local Feature reachable from it
    through dependsOn, in that order. Like
    the devcontainers CLI, a local dependsOn path is relative to the folder of
    devcontainer.json; registry Features are skipped (they declare no mounts).
    Raises ValueError, naming the file, on missing or malformed metadata, a
    "dependsOn" that isn't an object or a local Feature outside
    .devcontainer/. enabled_local_features in bin/sandbox has the same rules:
    keep the two in step (ADR 0002 rules out a shared module)."""
    root = os.path.abspath(devcontainer_dir)
    found, todo = [], [os.path.join(root, LOCAL)]
    while todo:
        folder = todo.pop(0)
        if folder in found:
            continue
        found.append(folder)
        metadata_path = os.path.join(folder, "devcontainer-feature.json")
        metadata = read_json(metadata_path)
        if not isinstance(metadata, dict):
            raise ValueError("{}: must be an object".format(metadata_path))
        depends_on = metadata.get("dependsOn", {})
        if not isinstance(depends_on, dict):
            raise ValueError('{}: "dependsOn" must be an object'.format(metadata_path))
        for ref in depends_on:
            if not ref.startswith(("./", "../")):
                continue
            dep = os.path.normpath(os.path.join(root, ref))
            if not dep.startswith(root + os.sep):
                raise ValueError('{}: dependsOn "{}" is outside {}'.format(metadata_path, ref, root))
            todo.append(dep)
    return found


def read_sandbox_check(path, declared_by):
    """The Declaration of the sandbox-check.json at <path>, of the folder
    <declared_by>. Raises ValueError with every problem of the file, one per
    line."""
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("{}: must be an object".format(path))
    problems = ['unknown key "{}"'.format(key) for key in data if key not in SANDBOX_CHECK_KEYS]
    helpers = data.get("credential_helpers", [])
    if not isinstance(helpers, list) or not all(
            isinstance(name, str) and COMMAND_NAME.match(name) for name in helpers):
        problems.append('"credential_helpers" must be a list of command names')
    warning = data.get("warning", "x")
    if not isinstance(warning, str) or not warning.strip() or "\n" in warning:
        problems.append('"warning" must be one line of text')
    mounts = data.get("mounts", [])
    if not isinstance(mounts, list):
        problems.append('"mounts" must be a list')
        mounts = []
    declared, overrides = [], []
    for number, mount in enumerate(mounts, 1):
        if not isinstance(mount, dict):
            problems.append("mount {} must be an object".format(number))
            continue
        found = ['unknown key "{}"'.format(key) for key in mount
                 if key not in ("target", "type", "readonly", "overrides")]
        target, kind, readonly = mount.get("target"), mount.get("type"), mount.get("readonly", False)
        overrides_other = mount.get("overrides", False)
        if not isinstance(target, str) or not target.startswith("/"):
            found.append('"target" must be an absolute path')
        if kind not in ("volume", "bind"):
            found.append('"type" must be "volume" or "bind"')
        if not isinstance(readonly, bool):
            found.append('"readonly" must be true or false')
        if not isinstance(overrides_other, bool):
            found.append('"overrides" must be true or false')
        problems += ["mount {}: {}".format(number, problem) for problem in found]
        declared.append(Mount(target, kind, readonly, declared_by))
        if overrides_other is True:
            overrides.append(target)
    if problems:
        raise ValueError("\n".join("{}: {}".format(path, problem) for problem in problems))
    return Declaration(declared, helpers, overrides)


def declarations(devcontainer_dir):
    """The Declaration of each sandbox-check.json that local/ and the optional
    features it enables have. Raises ValueError, naming the file, if one of
    the files can't be read."""
    root = os.path.abspath(devcontainer_dir)
    found = []
    for folder in enabled_features(root):
        path = os.path.join(folder, SANDBOX_CHECK)
        if os.path.exists(path):
            found.append(read_sandbox_check(path, os.path.relpath(folder, root)))
    return found


def declared_mounts(devcontainer_dir):
    """The mounts (Mount) that local/ and the optional features it enables
    declare. A mount declared with "overrides" replaces the other declaration
    at its target, like the devcontainers CLI keeps one mount per target.
    Raises ValueError, naming the file, if one of the files can't be read, or
    naming the target, if two declarations share it without one overriding."""
    found = declarations(devcontainer_dir)
    overriding = overriders(found)
    declared = [mount for declaration in found for mount in declaration.mounts
                if overriding.get(mount.target, mount.declared_by) == mount.declared_by]
    by_target = {}
    for mount in declared:
        if mount.target in by_target:
            raise ValueError("{} is declared more than once: by {} and {}".format(
                mount.target, by_target[mount.target], mount.declared_by))
        by_target[mount.target] = mount.declared_by
    return declared


def overriders(found):
    """Which folder overrides each overridden target, of the Declarations
    <found>. Raises ValueError, naming the target, if two folders do."""
    by_target = {}
    for declaration in found:
        for mount in declaration.mounts:
            if mount.target not in declaration.overrides:
                continue
            if mount.target in by_target:
                raise ValueError("{} is overridden more than once: by {} and {}".format(
                    mount.target, by_target[mount.target], mount.declared_by))
            by_target[mount.target] = mount.declared_by
    return by_target


def declared_credential_helpers(devcontainer_dir):
    """The CLIs whose git credential helper local/ and the optional features
    it enables allow, sorted."""
    return sorted({name for declaration in declarations(devcontainer_dir)
                   for name in declaration.credential_helpers})


def feature_check(path, label):
    """The output lines of the own check at <path> (named <label>), run as a
    separate process so it can't change the core checks. A non-zero exit adds
    a FAIL line."""
    r = subprocess.run([sys.executable, path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       timeout=60, universal_newlines=True)
    lines = r.stdout.splitlines()
    if r.returncode != 0:
        lines.append("FAIL  {} exited with {}".format(label, r.returncode))
    return lines


def print_feature_checks(paths, devcontainer_dir):
    """Run the own checks at <paths> and print their lines; return the FAIL
    lines."""
    failed = []
    for path in paths:
        label = os.path.relpath(path, devcontainer_dir)
        try:
            lines = feature_check(path, label)
        except (OSError, subprocess.SubprocessError) as e:
            lines = ["FAIL  {} couldn't run: {}".format(label, e)]
        for text in lines:
            print(text, flush=True)
        failed += [text for text in lines if text.startswith("FAIL")]
    return failed


def feature_checks(devcontainer_dir):
    """The paths of the own checks of local/ and the optional features it
    enables, in that order."""
    found = (os.path.join(folder, FEATURE_CHECK) for folder in enabled_features(devcontainer_dir))
    return [path for path in found if os.path.isfile(path)]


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


def credential_helpers_are_declared(workspace, credential_helpers):
    """Every credential helper in any git config scope, URL-scoped ones included,
    must be empty (resets the list) or exactly the helper of one of the CLIs in
    <credential_helpers> (such as gh, which only hands out the token from its own login
    volume). Anything else, such as an IDE's forwarding helper, could reach host
    credentials."""
    allowed = {""}
    for cli in credential_helpers:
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

    # What local/ and its features declare (sandbox-check.json) and their own
    # checks. Without local/ there are none.
    has_local = os.path.isdir(os.path.join(devcontainer_dir, LOCAL))
    declared, credential_helpers, own_checks, declaration_error = [], [], [], None
    if has_local:
        try:
            declared = declared_mounts(devcontainer_dir)
            credential_helpers = declared_credential_helpers(devcontainer_dir)
            own_checks = feature_checks(devcontainer_dir)
        except (ValueError, OSError) as e:
            declaration_error = str(e)

    def host_mounts():
        return unexpected_host_mounts(read_mountinfo(), workspace, devcontainer_dir, home, declared)

    def shown(path):
        return "~" + path[len(home):] if home and path.startswith(home + "/") else path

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
    check("only workspace, .devcontainer and declared mounts are mounted",
          lambda: not host_mounts())

    # Credentials are not forwarded
    check("no forwarded auth env vars (SSH agent, askpass, IDE IPC, tokens)", no_forwarded_auth_env)
    check("no forwarded auth sockets in /tmp", no_forwarded_auth_sockets)
    check(("git credential helpers are only the declared ones: " + ", ".join(credential_helpers))
          if credential_helpers else "no git credential helpers",
          lambda: credential_helpers_are_declared(workspace, credential_helpers))

    # Container config is protected
    check(".devcontainer is read-only", lambda: devcontainer_is_read_only(devcontainer_dir))

    # Each declared mount has its declared properties
    if has_local:
        check("sandbox-check.json of local/ and its features is valid", lambda: declaration_error is None)
        for problem in (declaration_error or "").splitlines():
            print("      " + problem)
    for mount in declared:
        check("{} is a {} {} (declared by {})".format(
            shown(mount.target), "read-only" if mount.readonly else "writable",
            "named volume" if mount.type == "volume" else "bind", mount.declared_by),
            lambda mount=mount: matches_declaration(read_mountinfo(), mount))
        if not mount.readonly:
            check("{} is writable (declared by {})".format(shown(mount.target), mount.declared_by),
                  lambda mount=mount: os.access(mount.target, os.W_OK))

    failed += print_feature_checks(own_checks, devcontainer_dir)

    # Name what tripped the mount check, so a FAIL is actionable.
    try:
        for mount_point in host_mounts():
            print("      unexpected mount: " + mount_point)
    except OSError:
        pass

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
