"""The parts of the sandbox check, template/check-sandbox.py, that can be
tested anywhere, CI included: the mount checks on sample mountinfo text (a CI
container can't reproduce the sandbox's mounts).

The check's code runs in a `python3` subprocess from PATH, never in the test
interpreter.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import ROOT, environ_without_git, write

CHECK = ROOT / "template" / "check-sandbox.py"

WS = "/workspaces/app"
HOME = "/home/vscode"

# Loads the check as a module (so its checks don't run) and calls one function
# with the JSON arguments on stdin; prints the JSON result. A declared mount
# (a Mount) goes in as an object with its fields; any named tuple comes out as one.
_CALL = (
    "import importlib.util, json, sys\n"
    "spec = importlib.util.spec_from_file_location('check_sandbox', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(m)\n"
    "def arg(x):\n"
    "    if isinstance(x, dict) and sorted(x) == sorted(m.Mount._fields):\n"
    "        return m.Mount(**x)\n"
    "    return [arg(i) for i in x] if isinstance(x, list) else x\n"
    "def result(x):\n"
    "    if hasattr(x, '_asdict'):\n"
    "        return {k: result(v) for k, v in x._asdict().items()}\n"
    "    return [result(i) for i in x] if isinstance(x, list) else x\n"
    "req = json.load(sys.stdin)\n"
    "print(json.dumps(result(getattr(m, req['fn'])(*[arg(a) for a in req['args']]))))\n"
)


def _run(fn, args):
    return subprocess.run(["python3", "-B", "-c", _CALL, str(CHECK)], input=json.dumps({"fn": fn, "args": args}),
                          capture_output=True, text=True, timeout=30, env=environ_without_git())


def call(fn, *args):
    r = _run(fn, args)
    if r.returncode != 0:
        raise AssertionError("python3 failed: " + r.stderr)
    return json.loads(r.stdout)


def call_error(fn, *args):
    """The exception that a call that must raise ends its traceback with, all
    lines of its message."""
    r = _run(fn, args)
    if r.returncode == 0:
        raise AssertionError("expected an error, got " + r.stdout)
    lines = r.stderr.strip().splitlines()
    start = max(i for i, text in enumerate(lines) if re.match(r"\w+(Error|Exception): ", text))
    return "\n".join(lines[start:])


def line(root, mount_point, fstype, source="/dev/sda1", optional="", options="rw,relatime"):
    """One mountinfo line; <optional> is the optional fields before the "-"."""
    fields = ["2023", "2855", "0:38", root, mount_point, options]
    if optional:
        fields.append(optional)
    return " ".join(fields + ["-", fstype, source, "rw"]) + "\n"


VOLUMES = "/home/host/.local/share/containers/storage/volumes"

# The mounts the optional features add, and what their sandbox-check.json
# declare for them.
# The binds of mount-host-agent-config replace the login volumes of claude and
# agy.
FEATURE_MOUNTS = "".join([
    line(VOLUMES + "/gh-config/_data", HOME + "/.config/gh", "btrfs"),
    line(VOLUMES + "/glab-config/_data", HOME + "/.config/glab-cli", "btrfs"),
    line("/home/host/.claude", HOME + "/.claude", "btrfs"),
    line("/home/host/.gemini", HOME + "/.gemini", "btrfs"),
])


def _declared(feature, target, type_, readonly=False):
    return {"target": target, "type": type_, "readonly": readonly, "declared_by": "features/" + feature}


AGENT_CONFIG = "mount-host-agent-config"
FEATURES_DECLARED = [
    _declared("github", HOME + "/.config/gh", "volume"),
    _declared("gitlab", HOME + "/.config/glab-cli", "volume"),
    _declared(AGENT_CONFIG, HOME + "/.claude", "bind"),
    _declared(AGENT_CONFIG, HOME + "/.gemini", "bind"),
]

# What the sandbox of /workspaces/app looks like with the features above, cut
# down from a real one.
SANDBOX = "".join([
    line("/home/host/Git/app", WS, "btrfs"),
    line("/home/host/Git/app/.devcontainer", WS + "/.devcontainer", "btrfs"),
    FEATURE_MOUNTS,
    line("/containers/overlay-containers/80c5/userdata/hosts", "/etc/hosts", "tmpfs", "tmpfs"),
    line("/containers/overlay-containers/80c5/userdata/resolv.conf", "/etc/resolv.conf", "tmpfs", "tmpfs"),
    line("/crun/abc/hostname", "/etc/hostname", "tmpfs", "tmpfs"),
    line("/", "/dev/shm", "tmpfs", "shm"),
    line("/null", "/dev/null", "devtmpfs", "devtmpfs"),
    line("/", "/", "overlay", "overlay"),
    line("/", "/proc", "proc", "proc"),
    line("/sys", "/proc/sys", "proc", "proc"),
    line("/", "/dev", "tmpfs", "tmpfs"),
    line("/", "/sys", "sysfs", "sysfs"),
    line("/", "/dev/pts", "devpts", "devpts"),
    line("/", "/dev/mqueue", "mqueue", "mqueue"),
    line("/", "/sys/fs/cgroup", "cgroup2", "cgroup2"),
    line("/", "/sys/fs/cgroup/cpu", "cgroup", "cgroup"),
    line("/", "/proc/acpi", "tmpfs", "tmpfs"),
] + [line("/", "/x/" + fs, fs, fs) for fs in [
    "devtmpfs", "securityfs", "debugfs", "tracefs", "bpf", "pstore", "hugetlbfs", "fusectl", "configfs"]])


def unexpected(mountinfo, declared=()):
    return call("unexpected_host_mounts", mountinfo, WS, WS + "/.devcontainer", HOME, list(declared))


class UnexpectedHostMountsTest(unittest.TestCase):

    def test_the_sandboxs_own_mounts_are_expected(self):
        self.assertEqual(unexpected(SANDBOX, FEATURES_DECLARED), [])
        self.assertEqual(unexpected(SANDBOX.replace(FEATURE_MOUNTS, "")), [])

    def test_the_feature_mounts_are_unexpected_unless_declared(self):
        # Core mounts only the workspace and .devcontainer/.
        self.assertEqual(unexpected(SANDBOX), [mount["target"] for mount in FEATURES_DECLARED])

    def test_a_host_bind_mount_is_unexpected(self):
        self.assertEqual(unexpected(SANDBOX + line("/home/host/.ssh", HOME + "/.ssh", "btrfs"), FEATURES_DECLARED),
                         [HOME + "/.ssh"])

    def test_every_unexpected_mount_is_named_in_order(self):
        extra = line("/home/host/.ssh", HOME + "/.ssh", "ext4") + line("/srv", "/mnt/srv", "xfs")
        self.assertEqual(unexpected(extra + SANDBOX, FEATURES_DECLARED), [HOME + "/.ssh", "/mnt/srv"])

    def test_the_deliberate_mount_points_are_expected_whatever_is_mounted_there(self):
        mounts = "".join(line("/elsewhere", m, "ext4") for m in [WS, WS + "/.devcontainer"])
        self.assertEqual(unexpected(mounts), [])

    def test_dockers_network_files_are_expected(self):
        mounts = "".join(line("/var/lib/docker/containers/80c5/" + f, "/etc/" + f, "ext4")
                         for f in ["resolv.conf", "hostname", "hosts"])
        self.assertEqual(unexpected(mounts), [])

    def test_other_files_in_etc_are_unexpected(self):
        self.assertEqual(unexpected(line("/home/host/passwd", "/etc/passwd", "ext4")), ["/etc/passwd"])

    def test_a_mount_below_the_host_agent_config_is_unexpected(self):
        self.assertEqual(unexpected(line("/home/host/x", HOME + "/.gemini/config/skills", "btrfs"),
                                    FEATURES_DECLARED),
                         [HOME + "/.gemini/config/skills"])

    def test_a_mount_below_a_deliberate_one_is_unexpected(self):
        self.assertEqual(unexpected(line("/home/host", WS + "/host", "btrfs")), [WS + "/host"])
        self.assertEqual(unexpected(line("/home/host", HOME + "/.config", "btrfs")), [HOME + "/.config"])

    def test_a_tmpfs_with_host_data_is_unexpected(self):
        mounts = (line("/home/host/secrets", "/run/secrets", "tmpfs", "tmpfs")
                  + line("/containersX/overlay-containers/a/hosts", "/etc/a", "tmpfs", "tmpfs")
                  + line("/x/containers/overlay-containers/a/hosts", "/etc/b", "tmpfs", "tmpfs"))
        self.assertEqual(unexpected(mounts), ["/run/secrets", "/etc/a", "/etc/b"])

    def test_an_overlay_anywhere_but_the_root_is_unexpected(self):
        self.assertEqual(unexpected(line("/", "/mnt/layer", "overlay", "overlay")), ["/mnt/layer"])

    def test_a_filesystem_type_that_only_looks_pseudo_is_unexpected(self):
        mounts = line("/", "/mnt/a", "procfs") + line("/", "/mnt/b", "cgroup3") + line("/", "/mnt/c", "fuse.sshfs")
        self.assertEqual(unexpected(mounts), ["/mnt/a", "/mnt/b", "/mnt/c"])

    def test_optional_fields_dont_shift_the_filesystem_type(self):
        mounts = (line("/", "/proc", "proc", "proc", optional="shared:5 master:1")
                  + line("/home/host", "/mnt/host", "btrfs", optional="shared:7"))
        self.assertEqual(unexpected(mounts), ["/mnt/host"])

    def test_no_mounts_is_nothing_unexpected(self):
        self.assertEqual(unexpected(""), [])

    def test_a_declared_mount_is_expected(self):
        mounts = SANDBOX + line("/home/host/.cache/uv", HOME + "/.cache/uv", "btrfs")
        declared = [{"target": HOME + "/.cache/uv", "type": "bind", "readonly": False, "declared_by": "uv-python"}]
        self.assertEqual(unexpected(mounts, FEATURES_DECLARED + declared), [])

    def test_a_mount_below_a_declared_one_is_unexpected(self):
        declared = [{"target": HOME + "/.cache", "type": "bind", "readonly": False, "declared_by": "local"}]
        self.assertEqual(unexpected(line("/home/host/x", HOME + "/.cache/x", "btrfs"), declared),
                         [HOME + "/.cache/x"])


def declared(target, type_, readonly):
    return {"target": target, "type": type_, "readonly": readonly, "declared_by": "local"}


class MatchesDeclarationTest(unittest.TestCase):

    def matches(self, mountinfo, mount):
        return call("matches_declaration", mountinfo, mount)

    def test_a_mount_with_the_declared_properties_matches(self):
        for mount in [declared(HOME + "/.config/gh", "volume", False),
                      declared(HOME + "/.gemini", "bind", False),
                      declared(WS, "bind", False)]:
            with self.subTest(mount=mount):
                self.assertIs(self.matches(SANDBOX, mount), True)

    def test_a_writable_bind_declared_read_only_doesnt_match(self):
        mounts = line("/home/host/.gemini/GEMINI.md", HOME + "/.gemini/GEMINI.md", "btrfs")
        self.assertIs(self.matches(mounts, declared(HOME + "/.gemini/GEMINI.md", "bind", True)), False)

    def test_a_read_only_mount_declared_writable_doesnt_match(self):
        mounts = line("/home/host/.gemini/GEMINI.md", HOME + "/.gemini/GEMINI.md", "btrfs", options="ro,relatime")
        self.assertIs(self.matches(mounts, declared(HOME + "/.gemini/GEMINI.md", "bind", False)), False)

    def test_a_bind_declared_as_a_volume_doesnt_match(self):
        self.assertIs(self.matches(SANDBOX, declared(WS, "volume", False)), False)

    def test_a_volume_declared_as_a_bind_doesnt_match(self):
        self.assertIs(self.matches(SANDBOX, declared(HOME + "/.config/gh", "bind", False)), False)

    def test_ro_must_be_a_whole_option(self):
        for options in ["rw,errors=remount-ro", "rw,nosuid,rootcontext=ro"]:
            with self.subTest(options=options):
                mounts = line("/h", HOME + "/.gemini/GEMINI.md", "btrfs", options=options)
                self.assertIs(self.matches(mounts, declared(HOME + "/.gemini/GEMINI.md", "bind", True)), False)

    def test_ro_is_found_anywhere_in_the_options(self):
        mounts = line("/h", HOME + "/.gemini/GEMINI.md", "btrfs", options="nosuid,ro,relatime")
        self.assertIs(self.matches(mounts, declared(HOME + "/.gemini/GEMINI.md", "bind", True)), True)

    def test_a_declared_mount_that_isnt_mounted_doesnt_match(self):
        self.assertIs(self.matches(SANDBOX, declared(HOME + "/.cache/uv", "volume", False)), False)


class DeclaredMountsTest(unittest.TestCase):
    """The mounts that local/ and the optional features it enables declare in
    their sandbox-check.json."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dc = Path(tmp.name) / ".devcontainer"
        self.dc.mkdir()

    def feature(self, path, depends_on=(), check=None, metadata=None):
        """A local Feature at .devcontainer/<path>, with its dependsOn and,
        unless None, its sandbox-check.json (an object or raw text)."""
        if metadata is None:
            metadata = json.dumps({"id": path.split("/")[-1], "version": "1.0.0",
                                   "dependsOn": {d: {} for d in depends_on}})
        write(self.dc / path / "devcontainer-feature.json", metadata)
        if check is not None:
            write(self.dc / path / "sandbox-check.json", check if isinstance(check, str) else json.dumps(check))

    def declared(self):
        return call("declared_mounts", str(self.dc))

    def error(self):
        return call_error("declared_mounts", str(self.dc))

    def test_without_local_its_metadata_is_missing(self):
        # Whether there's a local/ at all is the caller's question.
        self.feature("features/python", check={"mounts": [{"target": "/x", "type": "volume"}]})
        self.assertEqual(self.error(), "ValueError: {}: no such file".format(
            self.dc / "local" / "devcontainer-feature.json"))

    def test_locals_mounts_are_declared(self):
        self.feature("local", check={"mounts": [
            {"target": HOME + "/.cache/uv", "type": "volume"},
            {"target": HOME + "/notes", "type": "bind", "readonly": True}]})
        self.assertEqual(self.declared(), [
            {"target": HOME + "/.cache/uv", "type": "volume", "readonly": False, "declared_by": "local"},
            {"target": HOME + "/notes", "type": "bind", "readonly": True, "declared_by": "local"}])

    def test_the_features_local_depends_on_declare_their_mounts(self):
        self.feature("local", depends_on=["./features/agy"])
        self.feature("features/agy", depends_on=["./features/base"],
                     check={"mounts": [{"target": HOME + "/.gemini", "type": "volume"}]})
        self.feature("features/base", check={"mounts": [{"target": "/opt/base", "type": "volume"}]})
        self.assertEqual(self.declared(), [
            {"target": HOME + "/.gemini", "type": "volume", "readonly": False, "declared_by": "features/agy"},
            {"target": "/opt/base", "type": "volume", "readonly": False, "declared_by": "features/base"}])

    def test_a_feature_that_isnt_enabled_is_ignored(self):
        self.feature("local", depends_on=["./features/python"])
        self.feature("features/python")
        self.feature("features/agy", check={"mounts": [{"target": HOME + "/.gemini", "type": "volume"}]})
        self.assertEqual(self.declared(), [])

    def test_features_from_a_registry_are_ignored(self):
        self.feature("local", depends_on=["ghcr.io/devcontainers/features/python:1"])
        self.assertEqual(self.declared(), [])

    def test_a_dependency_cycle_is_read_once(self):
        self.feature("local", depends_on=["./features/a"], check={"mounts": [{"target": "/l", "type": "volume"}]})
        self.feature("features/a", depends_on=["./local"], check={"mounts": [{"target": "/a", "type": "volume"}]})
        self.assertEqual([m["target"] for m in self.declared()], ["/l", "/a"])

    def test_comments_or_trailing_commas_are_not_valid_JSON(self):
        # Strict JSON, like the sandbox command reads Feature metadata.
        for metadata in ['{"id": "local", // a comment\n "version": "1.0.0"}', '{"id": "local",}']:
            with self.subTest(metadata=metadata):
                self.feature("local", metadata=metadata)
                self.assertEqual(self.error(), "ValueError: {}: not valid JSON".format(
                    self.dc / "local" / "devcontainer-feature.json"))
        self.feature("local", check='{"mounts": [\n  // uv cache\n  {"target": "/u", "type": "volume"}]}')
        self.assertEqual(self.error(), "ValueError: {}: not valid JSON".format(self.dc / "local" / "sandbox-check.json"))

    def test_a_malformed_sandbox_check_json_fails_naming_the_file(self):
        for check, reason in [
                ("{", "not valid JSON"),
                ([], "must be an object"),
                ({"mount": []}, 'unknown key "mount"'),
                ({"mounts": {}}, '"mounts" must be a list'),
                ({"mounts": ["/x"]}, "mount 1 must be an object"),
                ({"mounts": [{"type": "volume"}]}, 'mount 1: "target" must be an absolute path'),
                ({"mounts": [{"target": "x", "type": "volume"}]}, 'mount 1: "target" must be an absolute path'),
                ({"mounts": [{"target": "/x"}]}, 'mount 1: "type" must be "volume" or "bind"'),
                ({"mounts": [{"target": "/x", "type": "tmpfs"}]}, 'mount 1: "type" must be "volume" or "bind"'),
                ({"mounts": [{"target": "/x", "type": "bind", "readonly": "yes"}]},
                 'mount 1: "readonly" must be true or false'),
                ({"mounts": [{"target": "/x", "type": "bind", "readOnly": True}]}, 'mount 1: unknown key "readOnly"'),
                ({"mounts": [{"target": "/x", "type": "bind", "overrides": "yes"}]},
                 'mount 1: "overrides" must be true or false'),
                ({"credential_helpers": "gh"}, '"credential_helpers" must be a list of command names'),
                ({"credential_helpers": ["gh", "!evil"]}, '"credential_helpers" must be a list of command names'),
                ({"credential_helpers": [1]}, '"credential_helpers" must be a list of command names'),
                ({"warning": 1}, '"warning" must be one line of text'),
                ({"warning": ""}, '"warning" must be one line of text'),
                ({"warning": "two\nlines"}, '"warning" must be one line of text')]:
            with self.subTest(check=check):
                self.feature("local", check=check)
                path = self.dc / "local" / "sandbox-check.json"
                self.assertEqual(self.error(), "ValueError: {}: {}".format(path, reason))

    def test_a_warning_is_allowed(self):
        # The sandbox command prints it; the check only accepts it.
        self.feature("local", check={"warning": "Shares a login.", "mounts": [{"target": "/x", "type": "volume"}]})
        self.assertEqual([m["target"] for m in self.declared()], ["/x"])

    def test_every_problem_of_a_sandbox_check_json_is_reported(self):
        self.feature("local", check={"extra": 1, "mounts": [
            {"target": "x", "type": "tmpfs", "readOnly": True},
            {"target": "/ok", "type": "volume"},
            {"target": "/y", "type": "bind", "readonly": "yes"}]})
        path = self.dc / "local" / "sandbox-check.json"
        self.assertEqual(self.error(), "ValueError: " + "\n".join("{}: {}".format(path, problem) for problem in [
            'unknown key "extra"',
            'mount 1: unknown key "readOnly"',
            'mount 1: "target" must be an absolute path',
            'mount 1: "type" must be "volume" or "bind"',
            'mount 3: "readonly" must be true or false']))

    def test_a_target_declared_twice_fails_naming_both(self):
        self.feature("local", depends_on=["./features/a"], check={"mounts": [{"target": "/x", "type": "bind"}]})
        self.feature("features/a", check={"mounts": [{"target": "/x", "type": "bind", "readonly": True}]})
        self.assertEqual(self.error(), "ValueError: /x is declared more than once: by local and features/a")

    def test_a_mount_that_overrides_replaces_the_other_declaration_at_its_target(self):
        volume = {"mounts": [{"target": "/x", "type": "volume"}, {"target": "/y", "type": "volume"}]}
        bind = {"mounts": [{"target": "/x", "type": "bind", "overrides": True}]}
        for order in (["./features/volume", "./features/bind"], ["./features/bind", "./features/volume"]):
            with self.subTest(order=order):
                self.feature("local", depends_on=order)
                self.feature("features/volume", check=volume)
                self.feature("features/bind", check=bind)
                self.assertEqual(sorted((m["target"], m["declared_by"]) for m in self.declared()),
                                 [("/x", "features/bind"), ("/y", "features/volume")])

    def test_a_mount_that_overrides_nothing_is_declared(self):
        self.feature("local", check={"mounts": [{"target": "/x", "type": "bind", "overrides": True}]})
        self.assertEqual(self.declared(), [
            {"target": "/x", "type": "bind", "readonly": False, "declared_by": "local"}])

    def test_two_overrides_of_one_target_fail_naming_both(self):
        self.feature("local", depends_on=["./features/a"],
                     check={"mounts": [{"target": "/x", "type": "bind", "overrides": True}]})
        self.feature("features/a", check={"mounts": [{"target": "/x", "type": "bind", "overrides": True}]})
        self.assertEqual(self.error(), "ValueError: /x is overridden more than once: by local and features/a")

    def test_local_and_its_features_declare_credential_helpers(self):
        self.feature("local", depends_on=["./features/github"], check={"credential_helpers": ["glab"]})
        self.feature("features/github", check={"credential_helpers": ["gh"]})
        self.assertEqual(call("declared_credential_helpers", str(self.dc)), ["gh", "glab"])

    def test_a_disabled_features_credential_helpers_are_ignored(self):
        self.feature("local", check={"mounts": []})
        self.feature("features/github", check={"credential_helpers": ["gh"]})
        self.assertEqual(call("declared_credential_helpers", str(self.dc)), [])

    def test_malformed_feature_metadata_fails_naming_the_file(self):
        self.feature("local", metadata="{")
        self.assertEqual(self.error(), "ValueError: {}: not valid JSON".format(
            self.dc / "local" / "devcontainer-feature.json"))

    def test_feature_metadata_that_isnt_an_object_fails(self):
        self.feature("local", metadata="[]")
        self.assertEqual(self.error(), "ValueError: {}: must be an object".format(
            self.dc / "local" / "devcontainer-feature.json"))

    def test_a_depends_on_that_isnt_an_object_fails(self):
        self.feature("local", metadata='{"id": "local", "dependsOn": ["./features/python"]}')
        self.assertEqual(self.error(), 'ValueError: {}: "dependsOn" must be an object'.format(
            self.dc / "local" / "devcontainer-feature.json"))

    def test_a_missing_enabled_feature_fails(self):
        self.feature("local", depends_on=["./features/nope"])
        self.assertEqual(self.error(), "ValueError: {}: no such file".format(
            self.dc / "features" / "nope" / "devcontainer-feature.json"))

    def test_a_local_feature_outside_devcontainer_fails(self):
        self.feature("local", depends_on=["../../elsewhere"])
        self.assertEqual(self.error(), 'ValueError: {}: dependsOn "../../elsewhere" is outside {}'.format(
            self.dc / "local" / "devcontainer-feature.json", self.dc))


@unittest.skipIf(os.geteuid() == 0, "root can write a read-only folder")
class DeclaredMountChecksTest(unittest.TestCase):
    """The check lines for the declared mounts: the whole check, run from a
    copy in a template config whose local/ declares mounts at temporary
    folders (nothing is mounted there, so only the writable lines can pass)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dc = self.tmp / "app" / ".devcontainer"
        write(self.dc / "check-sandbox.py", CHECK.read_text())
        write(self.dc / "local" / "devcontainer-feature.json", json.dumps({"id": "local", "version": "1.0.0"}))

    def run_check(self, mounts):
        write(self.dc / "local" / "sandbox-check.json", json.dumps({"mounts": mounts}))
        r = subprocess.run(["python3", "-B", str(self.dc / "check-sandbox.py")], capture_output=True, text=True,
                           timeout=60, env=dict(environ_without_git(), HOME=str(self.tmp / "home")))
        return r.stdout.splitlines()

    def test_each_declared_writable_mount_must_be_writable(self):
        writable, read_only = self.tmp / "rw", self.tmp / "ro"
        writable.mkdir()
        read_only.mkdir()
        read_only.chmod(0o555)
        self.addCleanup(read_only.chmod, 0o755)
        lines = self.run_check([{"target": str(writable), "type": "volume"},
                                {"target": str(read_only), "type": "bind"}])
        self.assertIn("ok    {} is writable (declared by local)".format(writable), lines)
        self.assertIn("FAIL  {} is writable (declared by local)".format(read_only), lines)

    def test_without_local_there_are_no_declaration_lines(self):
        shutil.rmtree(str(self.dc / "local"))
        r = subprocess.run(["python3", "-B", str(self.dc / "check-sandbox.py")], capture_output=True, text=True,
                           timeout=60, env=dict(environ_without_git(), HOME=str(self.tmp / "home")))
        self.assertNotIn("sandbox-check.json", r.stdout)
        self.assertNotIn("declared by", r.stdout)

    def test_a_read_only_mount_gets_no_writable_line(self):
        lines = self.run_check([{"target": str(self.tmp), "type": "bind", "readonly": True}])
        self.assertEqual([line for line in lines if "is writable (declared" in line], [])


class FeatureCheckTest(unittest.TestCase):
    """The own check of a feature or local/, its check.py, run as a separate
    process."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.script = Path(tmp.name) / "check.py"

    def lines(self, code):
        write(self.script, code)
        return call("feature_check", str(self.script), "features/a/check.py")

    def test_its_lines_are_shown_as_printed(self):
        self.assertEqual(self.lines('print("ok    a works")\nprint("FAIL  a breaks")\n'),
                         ["ok    a works", "FAIL  a breaks"])

    def test_a_non_zero_exit_is_a_failure(self):
        self.assertEqual(self.lines('print("ok    a works")\nraise SystemExit(3)\n'),
                         ["ok    a works", "FAIL  features/a/check.py exited with 3"])

    def test_a_check_that_cant_run_is_a_failure(self):
        self.assertEqual(self.lines("this isn't python\n"), ["FAIL  features/a/check.py exited with 1"])


@unittest.skipIf(os.geteuid() == 0, "root can write a read-only folder")
class EnabledFeatureChecksTest(unittest.TestCase):
    """The whole check, run from a copy in a template config whose local/
    enables features/a: the credential helpers they declare and their own
    checks. Outside the sandbox the whole check fails, so only lines count."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dc = self.tmp / "app" / ".devcontainer"
        write(self.dc / "check-sandbox.py", CHECK.read_text())
        self.feature("local", ["./features/a"])
        self.feature("features/a", [])

    def feature(self, path, depends_on, check=None, script=None):
        write(self.dc / path / "devcontainer-feature.json", json.dumps(
            {"id": path.split("/")[-1], "version": "1.0.0", "dependsOn": {d: {} for d in depends_on}}))
        if check is not None:
            write(self.dc / path / "sandbox-check.json", json.dumps(check))
        if script is not None:
            write(self.dc / path / "check.py", script)

    def run_check(self, helper=None):
        env = dict(environ_without_git(), HOME=str(self.tmp / "home"), GIT_CONFIG_NOSYSTEM="1")
        if helper is not None:
            env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="credential.helper", GIT_CONFIG_VALUE_0=helper)
        r = subprocess.run(["python3", "-B", str(self.dc / "check-sandbox.py")], capture_output=True, text=True,
                           timeout=60, env=env)
        return r.stdout.splitlines()

    def test_a_declared_credential_helper_is_allowed(self):
        self.feature("features/a", [], check={"credential_helpers": ["gh"]})
        self.assertIn("ok    git credential helpers are only the declared ones: gh",
                      self.run_check("!gh auth git-credential"))

    def test_an_undeclared_credential_helper_fails(self):
        self.feature("features/a", [], check={"credential_helpers": ["gh"]})
        self.assertIn("FAIL  git credential helpers are only the declared ones: gh",
                      self.run_check("!glab auth git-credential"))

    def test_without_declared_helpers_no_helper_is_allowed(self):
        self.assertIn("FAIL  no git credential helpers", self.run_check("!gh auth git-credential"))
        self.assertIn("ok    no git credential helpers", self.run_check(""))

    def test_the_checks_of_local_and_its_features_run_transitively(self):
        self.feature("local", ["./features/a"], script='print("ok    own check of local")\n')
        self.feature("features/a", ["./features/b"], script='print("FAIL  own check of a")\n')
        self.feature("features/b", [], script='print("ok    own check of b")\n')
        lines = self.run_check()
        self.assertEqual([line for line in lines if "own check of" in line],
                         ["ok    own check of local", "FAIL  own check of a", "ok    own check of b"])

    def test_a_disabled_features_check_doesnt_run(self):
        self.feature("features/off", [], script='print("ok    off ran")\n')
        self.assertNotIn("ok    off ran", self.run_check())


class TemplateConfigTest(unittest.TestCase):
    """The template config in template/, as the sandbox check reads it."""

    DC = ROOT / "template"
    # Strict JSON: whether the devcontainers CLI takes comments in Feature
    # metadata is unverified, and the sandbox command reads it with json.
    FEATURES = [DC / "local"] + sorted((DC / "features").iterdir())

    def test_every_feature_enabled_declares_its_mounts_and_helpers(self):
        features = ["uv-python", "claude", "github", "gitlab", "agy", "github-axi", "lavish-axi", AGENT_CONFIG]
        with tempfile.TemporaryDirectory() as tmp:
            dc = Path(tmp) / ".devcontainer"
            shutil.copytree(str(self.DC), str(dc))
            write(dc / "local" / "devcontainer-feature.json", json.dumps(
                {"id": "local", "dependsOn": {"./features/" + f: {} for f in features}}))
            self.assertEqual(call("enabled_features", str(dc)),
                             [str(dc / "local")] + [str(dc / "features" / f) for f in features])
            self.assertEqual(call("declared_mounts", str(dc)), FEATURES_DECLARED)
            self.assertEqual(call("declared_credential_helpers", str(dc)), ["gh", "glab"])

    def test_each_features_mounts_are_the_ones_its_sandbox_check_declares(self):
        # String form only: the object form silently drops "readonly": true.
        for folder in self.FEATURES:
            with self.subTest(folder=folder.name):
                metadata = json.loads((folder / "devcontainer-feature.json").read_text())
                found = []
                for mount in metadata.get("mounts", []):
                    self.assertIsInstance(mount, str)
                    fields = [field.split("=", 1) for field in mount.split(",")]
                    options = {field[0]: field[1] if len(field) > 1 else True for field in fields}
                    found.append({"target": options["target"], "type": options["type"],
                                  "readonly": options.get("readonly", False)})
                check = folder / "sandbox-check.json"
                declared = call("read_sandbox_check", str(check), "x")["mounts"] if check.exists() else []
                self.assertEqual([dict(mount, declared_by="x") for mount in found], declared)

    def test_every_feature_that_shares_a_credential_or_writable_host_folder_warns(self):
        # A dangerous setting: the agent can use a credential helper's login,
        # or write to a host folder, without breaking out. Volumes and
        # read-only binds are exempt.
        dangerous = []
        for folder in self.FEATURES:
            path = folder / "sandbox-check.json"
            if not path.exists():
                continue
            data = json.loads(path.read_text())
            if data.get("credential_helpers") or any(
                    mount["type"] == "bind" and not mount.get("readonly", False) for mount in data.get("mounts", [])):
                dangerous.append(folder.name)
                with self.subTest(folder=folder.name):
                    self.assertIsInstance(data.get("warning"), str)
                    call("read_sandbox_check", str(path), "x")
        # Found by what they declare, so a future one is covered too.
        self.assertIn("github", dangerous)

    def test_the_agent_config_installs_after_the_volumes_it_replaces(self):
        # The devcontainers CLI keeps the last mount per target.
        metadata = json.loads((self.DC / "features" / AGENT_CONFIG / "devcontainer-feature.json").read_text())
        self.assertEqual(metadata["installsAfter"], ["./features/claude", "./features/agy"])

    def test_the_templates_local_is_a_no_op_feature(self):
        self.assertEqual(call("enabled_features", str(self.DC)), [str(self.DC / "local")])
        self.assertEqual(call("declared_mounts", str(self.DC)), [])

    def test_every_feature_is_named_after_its_folder(self):
        for folder in self.FEATURES:
            with self.subTest(folder=folder.name):
                metadata = json.loads((folder / "devcontainer-feature.json").read_text())
                self.assertEqual(metadata["id"], folder.name)
                self.assertTrue((folder / "install.sh").is_file())


if __name__ == "__main__":
    unittest.main()
