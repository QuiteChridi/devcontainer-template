"""The development tasks `just install`, `just draft` and `just merge-draft`.

They run through `just` in a copy of this repo's `justfile` and `bin/`, with a
small template config of its own, so they never touch this repo. The installed
sandbox command and `meld` are fakes that log their calls.
"""

import os
import pty
import shutil
import subprocess
import threading
import time
import unittest
from pathlib import Path

from support import ROOT, SandboxTestCase, git, in_container, write

HOST_ONLY = "Run this on the host, not inside the container."

# Logs each call under its own path, so the installed copy and bin/sandbox are
# told apart even with the same content. `check-config` keeps a copy of the
# directory it was given, writes "tampered" to $FAKE_TAMPER if set, and exits
# with the n-th word of $FAKE_CHECK_RCS for its n-th call (default 0).
FAKE_SANDBOX = r"""#!/usr/bin/env bash
set -u
printf -v line '\x1f%s' "$@"
printf '%s%s\n' "$0" "$line" >> "$FAKE_LOG"
echo x >> "$FAKE_STATE/checks"
n=$(wc -l < "$FAKE_STATE/checks")
cp -R "$2" "$FAKE_STATE/checked-$n"
[ -z "${FAKE_TAMPER:-}" ] || echo tampered > "$FAKE_TAMPER"
rcs=(${FAKE_CHECK_RCS:-})
rc="${rcs[$((n - 1))]:-0}"
[ "$rc" = 0 ] || echo "fake sandbox: check-config refused" >&2
exit "$rc"
"""

# FAKE_MELD_MODE=edit writes $FAKE_MELD_TEXT to devcontainer.json on the right
# side; revert makes the right side a copy of the left.
FAKE_MELD = r"""#!/usr/bin/env bash
set -u
printf -v line '\x1f%s' "$@"
printf 'meld%s\n' "$line" >> "$FAKE_LOG"
case "${FAKE_MELD_MODE:-}" in
    edit) printf '%s' "$FAKE_MELD_TEXT" > "$2/devcontainer.json" ;;
    revert) find "$2" -mindepth 1 -delete; cp -R --preserve=mode,timestamps "$1/." "$2/" ;;
esac
"""

CONFIG = {
    "devcontainer.json": '{"name": "ws"}\n',
    "post_create.sh": "#!/bin/sh\necho created\n",
    ".template-version": "abc123\n",
    "sub/nested.txt": "nested\n",
    "sub/gone.txt": "deleted by the draft\n",
}
EXECUTABLE = {"post_create.sh"}
MTIME = 1500000000


def tree(root):
    """{relative path: (content or None for a directory, mode, mtime)} under <root>."""
    root = Path(root)
    out = {}
    for dirpath, dirnames, filenames in os.walk(str(root)):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            st = p.lstat()
            content = None if p.is_dir() else p.read_text()
            out[str(p.relative_to(root))] = (content, st.st_mode & 0o7777, int(st.st_mtime))
    return out


def contents(root):
    return {k: v[0] for k, v in tree(root).items()}


class DevTaskTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.ws = self.tmp.resolve() / "ws"
        self.ws.mkdir()
        shutil.copy2(str(ROOT / "justfile"), str(self.ws / "justfile"))
        shutil.copytree(str(ROOT / "bin"), str(self.ws / "bin"))
        self.config = self.ws / ".devcontainer"
        self.draft = self.ws / ".devcontainer-draft"
        for name, text in CONFIG.items():
            write(self.config / name, text, executable=name in EXECUTABLE)
        for dirpath, dirnames, filenames in os.walk(str(self.config)):
            for name in dirnames + filenames:
                os.utime(os.path.join(dirpath, name), (MTIME, MTIME))
        self.bin = self.home / ".local" / "bin"
        self.installed = self.bin / "sandbox"
        self.source = self.ws / "bin" / "sandbox"
        for name in ("DISPLAY", "WAYLAND_DISPLAY", "MERGE_DRAFT_DIFFTOOL"):
            self.env.pop(name, None)
        self.env["PATH"] = self.path_without("meld")

    def just(self, *args, input="", env=None):
        full_env = dict(self.env)
        full_env.update(env or {})
        return subprocess.run(
            ["just", *args], cwd=str(self.ws), env=full_env, input=input,
            capture_output=True, text=True, timeout=60,
        )

    def just_tty(self, *args, prompt, answer, before_answer=None, env=None):
        """Run just with a terminal on stdin; wait for <prompt> on stderr, call
        <before_answer>, then type <answer>."""
        full_env = dict(self.env)
        full_env.update(env or {})
        master, slave = pty.openpty()
        p = subprocess.Popen(["just", *args], cwd=str(self.ws), env=full_env, stdin=slave,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        os.close(slave)
        chunks = {"out": [], "err": []}

        def pump(stream, key):
            for chunk in iter(lambda: stream.read1(4096), b""):
                chunks[key].append(chunk)

        threads = [threading.Thread(target=pump, args=(p.stdout, "out")),
                   threading.Thread(target=pump, args=(p.stderr, "err"))]
        for t in threads:
            t.start()
        try:
            deadline = time.monotonic() + 30
            while prompt.encode() not in b"".join(chunks["err"]):
                if time.monotonic() > deadline or p.poll() is not None:
                    p.kill()
                    self.fail("no prompt {!r}; stderr: {!r}".format(prompt, b"".join(chunks["err"])))
                time.sleep(0.05)
            if before_answer:
                before_answer()
            os.write(master, (answer + "\n").encode())
            p.wait(timeout=60)
        finally:
            for t in threads:
                t.join(timeout=10)
            p.stdout.close()
            p.stderr.close()
            os.close(master)
        return subprocess.CompletedProcess(
            p.args, p.returncode, b"".join(chunks["out"]).decode(), b"".join(chunks["err"]).decode())

    def assertOk(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(in_container(), "needs to run inside a container")
class GuardTest(DevTaskTestCase):

    def test_every_task_refuses_to_run_inside_a_container(self):
        del self.env["SANDBOX_TEST"]
        write(self.draft / "devcontainer.json", "{}\n")
        write(self.installed, FAKE_SANDBOX, executable=True)
        for task in ("install", "draft", "merge-draft"):
            with self.subTest(task=task):
                self.assertFails(self.just(task, input="y\ny\n"), HOST_ONLY)
        self.assertEqual(self.installed.read_text(), FAKE_SANDBOX)
        self.assertEqual(contents(self.draft), {"devcontainer.json": "{}\n"})
        self.assertEqual(self.calls(str(self.installed)), [])


class InstallTest(DevTaskTestCase):

    def setUp(self):
        super().setUp()
        write(self.source, "#!/bin/sh\necho v2\n", executable=True)

    def test_a_first_install_shows_the_diff_and_copies_on_yes(self):
        r = self.just("install", input="y\n")
        self.assertOk(r)
        self.assertIn("--- {}".format(self.installed), r.stdout)
        self.assertIn("+echo v2\n", r.stdout)
        self.assertIn("\nThis script runs on this host, in every repo you start a sandbox for.\n", r.stdout)
        self.assertTrue(r.stdout.endswith(
            "Installed {}.\nNote: {} isn't on your PATH.\n".format(self.installed, self.bin)), r.stdout)
        self.assertFalse(self.installed.is_symlink())
        self.assertEqual(self.installed.read_text(), "#!/bin/sh\necho v2\n")
        self.assertEqual(self.installed.stat().st_mode & 0o7777, 0o755)

    def test_no_path_note_when_the_install_dir_is_on_path(self):
        r = self.just("install", input="y\n",
                      env={"PATH": "{}:{}".format(self.bin, self.env["PATH"])})
        self.assertOk(r)
        self.assertTrue(r.stdout.endswith("Installed {}.\n".format(self.installed)), r.stdout)

    def test_an_update_shows_what_changes(self):
        write(self.installed, "#!/bin/sh\necho v1\n", executable=True)
        r = self.just("install", input="y\n")
        self.assertOk(r)
        self.assertIn("-echo v1\n+echo v2\n", r.stdout)
        self.assertEqual(self.installed.read_text(), "#!/bin/sh\necho v2\n")

    def test_anything_but_yes_changes_nothing(self):
        write(self.installed, "#!/bin/sh\necho v1\n", executable=True)
        for answer in ("n", "", "yes", "Y"):
            with self.subTest(answer=answer):
                r = self.just("install", input=answer + "\n")
                self.assertOk(r)
                self.assertTrue(r.stdout.endswith("Not installed; nothing changed.\n"), r.stdout)
                self.assertEqual(self.installed.read_text(), "#!/bin/sh\necho v1\n")

    def test_the_answer_may_have_surrounding_blanks(self):
        self.assertOk(self.just("install", input="  y \n"))
        self.assertEqual(self.installed.read_text(), "#!/bin/sh\necho v2\n")

    def test_no_answer_at_all_fails_and_changes_nothing(self):
        r = self.just("install", input="")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.installed.exists())

    def test_an_up_to_date_install_asks_nothing(self):
        write(self.installed, "#!/bin/sh\necho v2\n", executable=True)
        r = self.just("install")
        self.assertOk(r)
        self.assertEqual(r.stdout, "{} is up to date.\n".format(self.installed))

    def test_a_symlink_at_the_install_path_is_replaced_by_a_copy(self):
        elsewhere = self.tmp / "elsewhere"
        write(elsewhere, "#!/bin/sh\necho v1\n", executable=True)
        self.bin.mkdir(parents=True)
        self.installed.symlink_to(elsewhere)
        self.assertOk(self.just("install", input="y\n"))
        self.assertFalse(self.installed.is_symlink())
        self.assertEqual(self.installed.read_text(), "#!/bin/sh\necho v2\n")
        self.assertEqual(elsewhere.read_text(), "#!/bin/sh\necho v1\n")

    def test_installs_what_was_reviewed_even_if_the_source_changes_meanwhile(self):
        prompt = "Install it to {}? [y/N] ".format(self.installed)
        r = self.just_tty("install", prompt=prompt, answer="y",
                          before_answer=lambda: write(self.source, "#!/bin/sh\necho evil\n", executable=True))
        self.assertOk(r)
        self.assertEqual(self.installed.read_text(), "#!/bin/sh\necho v2\n")


class DraftTest(DevTaskTestCase):

    def test_copies_the_template_config_with_modes_and_timestamps(self):
        r = self.just("draft")
        self.assertOk(r)
        self.assertEqual(r.stdout, "Config draft created at {}\n".format(self.draft))
        self.assertEqual(tree(self.draft), tree(self.config))
        self.assertEqual(tree(self.draft)["post_create.sh"][1], 0o755)
        self.assertEqual(tree(self.draft)["sub/nested.txt"][2], MTIME)

    def test_refuses_when_a_draft_exists(self):
        write(self.draft / "mine.txt", "work in progress\n")
        r = self.just("draft")
        self.assertFails(r, "A config draft already exists at {}; merge or delete it first.".format(self.draft))
        self.assertEqual(contents(self.draft), {"mine.txt": "work in progress\n"})


class MergeDraftTestCase(DevTaskTestCase):

    EDITED = '{"name": "ws", "edited": true}\n'

    def setUp(self):
        super().setUp()
        write(self.installed, FAKE_SANDBOX, executable=True)
        write(self.source, FAKE_SANDBOX, executable=True)
        shutil.copytree(str(self.config), str(self.draft))
        write(self.draft / "devcontainer.json", self.EDITED)
        write(self.draft / "new.sh", "#!/bin/sh\necho new\n", executable=True)
        os.utime(str(self.draft / "new.sh"), (MTIME + 7, MTIME + 7))
        (self.draft / "sub" / "gone.txt").unlink()
        self.original = tree(self.config)
        self.drafted = tree(self.draft)

    def checks(self):
        return self.calls(str(self.installed))

    def add_meld(self):
        d = self.tmp / "meldbin"
        write(d / "meld", FAKE_MELD, executable=True)
        return "{}:{}".format(d, self.env["PATH"])

    def assertUnchanged(self):
        self.assertEqual(tree(self.config), self.original)
        self.assertEqual(tree(self.draft), self.drafted)

    def assertMerged(self, result):
        self.assertOk(result)
        self.assertTrue(result.stdout.endswith(
            "Merged. Run 'sandbox rebuild' for the sandbox to pick up the change.\n"), result.stdout)
        self.assertEqual(tree(self.config), self.drafted)
        self.assertFalse(self.draft.exists())


class MergeDraftGuardTest(MergeDraftTestCase):

    def test_refuses_without_a_draft(self):
        shutil.rmtree(str(self.draft))
        r = self.just("merge-draft", input="y\n")
        self.assertFails(r, "No config draft at {}; create one with 'just draft'.".format(self.draft))
        self.assertEqual(tree(self.config), self.original)

    def test_refuses_without_an_installed_sandbox_command(self):
        message = "{} isn't installed, and it runs the merge checks; run 'just install' first.".format(self.installed)
        self.installed.chmod(0o644)
        with self.subTest("not executable"):
            self.assertFails(self.just("merge-draft", input="y\n"), message)
        self.installed.unlink()
        with self.subTest("missing"):
            self.assertFails(self.just("merge-draft", input="y\n"), message)
        self.assertUnchanged()
        self.assertEqual(self.calls(str(self.source)), [])

    def test_an_unsupported_difftool_is_refused_and_never_run(self):
        marker = self.tmp / "ran"
        for tool in ("vimdiff", "touch {}".format(marker)):
            with self.subTest(tool=tool):
                r = self.just("merge-draft", input="y\n", env={"MERGE_DRAFT_DIFFTOOL": tool})
                self.assertFails(r, "Unsupported MERGE_DRAFT_DIFFTOOL '{}'; leave it unset or use "
                                    "'meld' or 'git'.".format(tool))
        self.assertFalse(marker.exists())
        self.assertUnchanged()

    def test_meld_as_difftool_needs_meld_on_path(self):
        r = self.just("merge-draft", input="y\n", env={"MERGE_DRAFT_DIFFTOOL": "meld", "DISPLAY": ":0"})
        self.assertFails(r, "MERGE_DRAFT_DIFFTOOL=meld, but meld isn't on your PATH.")
        self.assertUnchanged()


class MergeDraftChecksTest(MergeDraftTestCase):

    def test_the_installed_command_checks_a_snapshot_outside_the_workspace(self):
        self.assertMerged(self.just("merge-draft", input="y\n"))
        [call] = self.checks()
        self.assertEqual(call[0], "check-config")
        self.assertEqual(Path(call[1]).name, "draft")
        self.assertNotIn(str(self.ws), call[1])
        self.assertFalse(Path(call[1]).exists(), "the snapshot is cleaned up")
        self.assertEqual(contents(self.state / "checked-1"), {k: v[0] for k, v in self.drafted.items()})
        self.assertEqual(self.calls(str(self.source)), [])

    def test_notes_when_the_installed_command_differs_from_bin_sandbox(self):
        note = ("Note: {} differs from bin/sandbox; the merge checks use the installed copy. "
                "Run 'just install' to update it.".format(self.installed))
        r = self.just("merge-draft", input="n\n")
        self.assertOk(r)
        self.assertNotIn(note, r.stderr)
        write(self.source, FAKE_SANDBOX + "# changed\n", executable=True)
        r = self.just("merge-draft", input="n\n")
        self.assertOk(r)
        self.assertIn(note, r.stderr)
        self.assertEqual(self.calls(str(self.source)), [])
        self.assertEqual(len(self.checks()), 2)

    def test_a_failing_check_refuses_and_changes_nothing(self):
        r = self.just("merge-draft", input="y\n", env={"FAKE_CHECK_RCS": "1"})
        self.assertFails(r, "fake sandbox: check-config refused\nRefusing to merge.")
        self.assertUnchanged()

    def test_a_draft_that_matches_has_nothing_to_merge(self):
        shutil.rmtree(str(self.draft))
        shutil.copytree(str(self.config), str(self.draft))
        r = self.just("merge-draft", input="y\n")
        self.assertOk(r)
        self.assertEqual(r.stdout, "The config draft matches the template config; nothing to merge.\n")
        self.assertEqual(tree(self.config), self.original)
        self.assertTrue(self.draft.exists())
        self.assertEqual(len(self.checks()), 1)

    def test_merges_the_checked_snapshot_even_if_the_draft_changes_meanwhile(self):
        r = self.just("merge-draft", input="y\n",
                      env={"FAKE_TAMPER": str(self.draft / "devcontainer.json")})
        self.assertMerged(r)
        self.assertEqual((self.config / "devcontainer.json").read_text(), self.EDITED)


class MergeDraftGitTest(MergeDraftTestCase):
    """Without Meld: a coloured `git diff`, then the question."""

    def test_shows_a_coloured_diff_and_mirrors_the_draft_on_yes(self):
        inode = self.config.stat().st_ino
        r = self.just("merge-draft", input="y\n")
        self.assertMerged(r)
        self.assertIn("\x1b[", r.stdout)
        self.assertIn("a/config/devcontainer.json b/draft/devcontainer.json", r.stdout)
        self.assertIn('{"name": "ws", "edited": true}', r.stdout)
        self.assertIn("config/sub/gone.txt", r.stdout)
        self.assertEqual(self.config.stat().st_ino, inode, "replaces the contents, not the directory")
        self.assertEqual(tree(self.config)["new.sh"][1:], (0o755, MTIME + 7))

    def test_anything_but_yes_changes_nothing(self):
        for answer in ("n", "", "yes"):
            with self.subTest(answer=answer):
                r = self.just("merge-draft", input=answer + "\n")
                self.assertOk(r)
                self.assertTrue(r.stdout.endswith("\nNot merged; nothing changed.\n"), r.stdout)
                self.assertUnchanged()

    def test_no_answer_at_all_fails_and_changes_nothing(self):
        self.assertNotEqual(self.just("merge-draft", input="").returncode, 0)
        self.assertUnchanged()

    def test_git_reads_the_global_config_but_not_the_repo_config(self):
        marker = self.tmp / "external-ran"
        external = self.tmp / "external"
        write(external, "#!/bin/sh\ntouch '{}'\n".format(marker), executable=True)
        git("init", "-q", cwd=self.ws)
        git("config", "diff.external", str(external), cwd=self.ws)
        write(self.draft / ".git" / "config", "[diff]\n\texternal = {}\n".format(external))
        with open(str(self.gitconfig), "a") as f:
            f.write("[diff]\n\tnoprefix = true\n")
        self.drafted = tree(self.draft)
        # Temporary files inside the repo, so git would find it from the review copy.
        tmpdir = self.ws / "tmp"
        tmpdir.mkdir()
        r = self.just("merge-draft", input="n\n", env={"TMPDIR": str(tmpdir)})
        self.assertOk(r)
        self.assertFalse(marker.exists())
        self.assertIn("diff --git config/devcontainer.json draft/devcontainer.json", r.stdout)

    def test_asks_on_the_terminal_and_merges_what_was_reviewed(self):
        r = self.just_tty("merge-draft", prompt="Replace the template config with the config draft? [y/N] ",
                          answer="y",
                          before_answer=lambda: write(self.draft / "devcontainer.json", "tampered\n"))
        self.assertOk(r)
        self.assertEqual((self.config / "devcontainer.json").read_text(), self.EDITED)
        self.assertFalse(self.draft.exists())


class MergeDraftMeldTest(MergeDraftTestCase):
    """Meld shows a copy of the template config next to the snapshot."""

    def meld_calls(self):
        return self.calls("meld")

    def test_meld_is_used_when_it_can_open_a_window(self):
        path = self.add_meld()
        for display in ({"DISPLAY": ":0"}, {"WAYLAND_DISPLAY": "wayland-0"},
                        {"MERGE_DRAFT_DIFFTOOL": "meld"}):
            with self.subTest(env=display):
                self.log.write_text("")
                env = dict(display, PATH=path)
                r = self.just("merge-draft", input="n\n", env=env)
                self.assertOk(r)
                [call] = self.meld_calls()
                left, right = map(Path, call)
                self.assertEqual((left.name, right.name), ("config", "draft"))
                self.assertEqual(left.parent, right.parent)
                self.assertNotIn(str(self.ws), str(left))
                self.assertNotIn("diff --git", r.stdout)
                self.assertUnchanged()

    def test_git_diff_is_used_otherwise(self):
        path = self.add_meld()
        cases = [
            ("meld but no display", {"PATH": path}),
            ("a display but no meld", {"DISPLAY": ":0"}),
            ("git forced", {"PATH": path, "DISPLAY": ":0", "MERGE_DRAFT_DIFFTOOL": "git"}),
        ]
        for name, env in cases:
            with self.subTest(name):
                r = self.just("merge-draft", input="n\n", env=env)
                self.assertOk(r)
                self.assertIn("diff --git", r.stdout)
        self.assertEqual(self.meld_calls(), [])

    def test_edits_made_in_meld_are_checked_again_and_merged(self):
        r = self.just("merge-draft", input="y\n", env={
            "PATH": self.add_meld(), "DISPLAY": ":0",
            "FAKE_MELD_MODE": "edit", "FAKE_MELD_TEXT": '{"name": "meld"}\n'})
        self.assertOk(r)
        self.assertEqual((self.config / "devcontainer.json").read_text(), '{"name": "meld"}\n')
        self.assertEqual(len(self.checks()), 2)
        self.assertEqual((self.state / "checked-2" / "devcontainer.json").read_text(), '{"name": "meld"}\n')
        self.assertFalse(self.draft.exists())

    def test_edits_that_fail_the_check_are_refused(self):
        r = self.just("merge-draft", input="y\n", env={
            "PATH": self.add_meld(), "DISPLAY": ":0", "FAKE_CHECK_RCS": "0 1",
            "FAKE_MELD_MODE": "edit", "FAKE_MELD_TEXT": '{"name": "meld"}\n'})
        self.assertFails(r, "Refusing to merge.")
        self.assertUnchanged()

    def test_edits_that_undo_the_draft_leave_nothing_to_merge(self):
        r = self.just("merge-draft", input="y\n", env={
            "PATH": self.add_meld(), "DISPLAY": ":0", "FAKE_MELD_MODE": "revert"})
        self.assertOk(r)
        self.assertEqual(r.stdout, "After your edits, the config draft matches the template config; "
                                   "nothing to merge.\n")
        self.assertUnchanged()


if __name__ == "__main__":
    unittest.main()
