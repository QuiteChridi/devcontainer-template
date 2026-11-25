"""The parts of the sandbox check, .devcontainer/check-sandbox.py, that can be
tested anywhere, CI included: the mount checks on sample mountinfo text (a CI
container can't reproduce the sandbox's mounts).

The check's code runs in a `python3` subprocess from PATH, never in the test
interpreter.
"""

import json
import subprocess
import unittest

from support import ROOT

CHECK = ROOT / ".devcontainer" / "check-sandbox.py"

WS = "/workspaces/app"
HOME = "/home/vscode"

# Loads the check as a module (so its checks don't run) and calls one function
# with the JSON arguments on stdin; prints the JSON result.
_CALL = (
    "import importlib.util, json, sys\n"
    "spec = importlib.util.spec_from_file_location('check_sandbox', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(m)\n"
    "req = json.load(sys.stdin)\n"
    "print(json.dumps(getattr(m, req['fn'])(*req['args'])))\n"
)


def call(fn, *args):
    r = subprocess.run(["python3", "-B", "-c", _CALL, str(CHECK)], input=json.dumps({"fn": fn, "args": args}),
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise AssertionError("python3 failed: " + r.stderr)
    return json.loads(r.stdout)


def line(root, mount_point, fstype, source="/dev/sda1", optional="", options="rw,relatime"):
    """One mountinfo line; <optional> is the optional fields before the "-"."""
    fields = ["2023", "2855", "0:38", root, mount_point, options]
    if optional:
        fields.append(optional)
    return " ".join(fields + ["-", fstype, source, "rw"]) + "\n"


VOLUMES = "/home/host/.local/share/containers/storage/volumes"

# What the sandbox of /workspaces/app looks like, cut down from a real one.
SANDBOX = "".join([
    line("/home/host/Git/app", WS, "btrfs"),
    line("/home/host/Git/app/.devcontainer", WS + "/.devcontainer", "btrfs"),
    line(VOLUMES + "/claude-config/_data", HOME + "/.claude", "btrfs"),
    line(VOLUMES + "/gh-config/_data", HOME + "/.config/gh", "btrfs"),
    line(VOLUMES + "/glab-config/_data", HOME + "/.config/glab-cli", "btrfs"),
    line(VOLUMES + "/gemini-config/_data", HOME + "/.gemini", "btrfs"),
    line("/home/host/.gemini/GEMINI.md", HOME + "/.gemini/GEMINI.md", "btrfs", options="ro,relatime"),
    line("/home/host/.gemini/config/skills", HOME + "/.gemini/config/skills", "btrfs", options="ro,relatime"),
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


def unexpected(mountinfo):
    return call("unexpected_host_mounts", mountinfo, WS, WS + "/.devcontainer", HOME)


class UnexpectedHostMountsTest(unittest.TestCase):

    def test_the_sandboxs_own_mounts_are_expected(self):
        self.assertEqual(unexpected(SANDBOX), [])

    def test_a_host_bind_mount_is_unexpected(self):
        self.assertEqual(unexpected(SANDBOX + line("/home/host/.ssh", HOME + "/.ssh", "btrfs")), [HOME + "/.ssh"])

    def test_every_unexpected_mount_is_named_in_order(self):
        extra = line("/home/host/.ssh", HOME + "/.ssh", "ext4") + line("/srv", "/mnt/srv", "xfs")
        self.assertEqual(unexpected(extra + SANDBOX), [HOME + "/.ssh", "/mnt/srv"])

    def test_the_deliberate_mount_points_are_expected_whatever_is_mounted_there(self):
        mounts = "".join(line("/elsewhere", m, "ext4") for m in [
            WS, WS + "/.devcontainer", HOME + "/.claude", HOME + "/.config/gh", HOME + "/.config/glab-cli",
            HOME + "/.gemini", HOME + "/.gemini/GEMINI.md", HOME + "/.gemini/config/skills"])
        self.assertEqual(unexpected(mounts), [])

    def test_dockers_network_files_are_expected(self):
        mounts = "".join(line("/var/lib/docker/containers/80c5/" + f, "/etc/" + f, "ext4")
                         for f in ["resolv.conf", "hostname", "hosts"])
        self.assertEqual(unexpected(mounts), [])

    def test_other_files_in_etc_are_unexpected(self):
        self.assertEqual(unexpected(line("/home/host/passwd", "/etc/passwd", "ext4")), ["/etc/passwd"])

    def test_a_mount_below_the_gemini_rules_or_skills_is_unexpected(self):
        self.assertEqual(unexpected(line("/home/host/x", HOME + "/.gemini/config/skills/x", "btrfs")),
                         [HOME + "/.gemini/config/skills/x"])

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


class IsNamedVolumeTest(unittest.TestCase):

    def test_a_named_volume_is_one(self):
        for mount_point in [HOME + "/.claude", HOME + "/.config/gh", HOME + "/.config/glab-cli", HOME + "/.gemini"]:
            with self.subTest(mount_point=mount_point):
                self.assertIs(call("is_named_volume", SANDBOX, mount_point), True)

    def test_a_bind_mount_of_a_host_directory_isnt_one(self):
        mounts = line("/home/host/.claude", HOME + "/.claude", "btrfs")
        self.assertIs(call("is_named_volume", mounts, HOME + "/.claude"), False)

    def test_a_path_that_only_resembles_a_volume_isnt_one(self):
        for root in [VOLUMES + "/claude-config/_data/sub", VOLUMES + "/_data", "/volumes/a/b/_data",
                     VOLUMES + "/claude-config/_dataX"]:
            with self.subTest(root=root):
                self.assertIs(call("is_named_volume", line(root, HOME + "/.claude", "btrfs"), HOME + "/.claude"),
                              False)

    def test_a_volume_at_another_mount_point_doesnt_count(self):
        self.assertIs(call("is_named_volume", SANDBOX, HOME + "/.config"), False)

    def test_nothing_mounted_isnt_one(self):
        self.assertIs(call("is_named_volume", "", HOME + "/.claude"), False)


class IsReadOnlyMountTest(unittest.TestCase):

    def test_the_gemini_rules_and_skills_are_read_only(self):
        for mount_point in [HOME + "/.gemini/GEMINI.md", HOME + "/.gemini/config/skills"]:
            with self.subTest(mount_point=mount_point):
                self.assertIs(call("is_read_only_mount", SANDBOX, mount_point), True)

    def test_a_writable_mount_isnt(self):
        self.assertIs(call("is_read_only_mount", SANDBOX, HOME + "/.gemini"), False)

    def test_ro_must_be_a_whole_option(self):
        for options in ["rw,errors=remount-ro", "rw,nosuid,rootcontext=ro"]:
            with self.subTest(options=options):
                mounts = line("/h", HOME + "/.gemini/GEMINI.md", "btrfs", options=options)
                self.assertIs(call("is_read_only_mount", mounts, HOME + "/.gemini/GEMINI.md"), False)

    def test_ro_is_found_anywhere_in_the_options(self):
        mounts = line("/h", HOME + "/.gemini/GEMINI.md", "btrfs", options="nosuid,ro,relatime")
        self.assertIs(call("is_read_only_mount", mounts, HOME + "/.gemini/GEMINI.md"), True)

    def test_nothing_mounted_isnt_read_only(self):
        self.assertIs(call("is_read_only_mount", "", HOME + "/.gemini/GEMINI.md"), False)


if __name__ == "__main__":
    unittest.main()
