"""`sandbox check-config <dir>`: the merge checks that merge-draft, sandbox
update and CI run on a template config."""

import os
import shutil
import unittest

from support import ROOT, SandboxTestCase, write

SPECIAL = "sandbox: a template config may contain only regular files and directories."
INIT = "sandbox: the files above contain initializeCommand, which runs on the host."
ESCAPE = "sandbox: the files above contain \\u escapes, which could hide initializeCommand."


class CheckConfigTest(SandboxTestCase):

    def setUp(self):
        super().setUp()
        # A fresh copy of this repo's template config per test.
        self.config = self.tmp / "config"
        shutil.copytree(str(ROOT / ".devcontainer"), str(self.config))
        # It runs anywhere, even inside a container without SANDBOX_TEST.
        del self.env["SANDBOX_TEST"]

    def check(self, *args):
        return self.sandbox("check-config", *args, cwd=self.tmp)

    def test_the_template_config_passes(self):
        r = self.check(str(self.config))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout + r.stderr, "")

    def test_a_symlink_is_refused_and_named(self):
        os.symlink("/etc/passwd", str(self.config / "evil"))
        r = self.check(str(self.config))
        self.assertFails(r, SPECIAL)
        self.assertIn("./evil\n", r.stderr)

    def test_a_symlink_in_a_subdirectory_is_refused(self):
        (self.config / "sub").mkdir()
        os.symlink("../devcontainer.json", str(self.config / "sub" / "link"))
        r = self.check(str(self.config))
        self.assertFails(r, SPECIAL)
        self.assertIn("./sub/link\n", r.stderr)

    def test_a_fifo_is_refused(self):
        os.mkfifo(str(self.config / "pipe"))
        self.assertFails(self.check(str(self.config)), SPECIAL)

    def test_initializeCommand_is_refused_and_the_file_named(self):
        with open(str(self.config / "devcontainer.json"), "a") as f:
            f.write('"initializeCommand": "id"\n')
        r = self.check(str(self.config))
        self.assertFails(r, INIT)
        self.assertIn("./devcontainer.json\n", r.stderr)

    def test_initializeCommand_in_any_file_is_refused(self):
        write(self.config / "notes.txt", "initializeCommand\n")
        r = self.check(str(self.config))
        self.assertFails(r, INIT)
        self.assertIn("./notes.txt\n", r.stderr)

    def test_a_unicode_escape_is_refused(self):
        with open(str(self.config / "devcontainer.json"), "a") as f:
            f.write('"\\u0069nitializeCommand": "id"\n')
        r = self.check(str(self.config))
        self.assertFails(r, ESCAPE)
        self.assertNotIn(INIT, r.stderr)

    def test_every_problem_is_reported(self):
        os.symlink("/etc/passwd", str(self.config / "evil"))
        write(self.config / "notes.txt", 'initializeCommand "\\u0041"\n')
        r = self.check(str(self.config))
        self.assertFails(r, SPECIAL)
        self.assertIn(INIT, r.stderr)
        self.assertIn(ESCAPE, r.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root reads files regardless of their mode")
    def test_an_unreadable_file_is_refused(self):
        write(self.config / "secret", "x\n")
        os.chmod(str(self.config / "secret"), 0)
        self.assertFails(self.check(str(self.config)), "couldn't read all of")

    @unittest.skipIf(os.geteuid() == 0, "root reads directories regardless of their mode")
    def test_an_unreadable_directory_is_refused(self):
        (self.config / "hidden" / "sub").mkdir(parents=True)
        os.chmod(str(self.config / "hidden"), 0)
        self.assertFails(self.check(str(self.config)), "couldn't read all of")

    def test_a_missing_directory_is_refused(self):
        missing = self.tmp / "does-not-exist"
        self.assertFails(self.check(str(missing)), "sandbox: {} isn't a directory.".format(missing))

    def test_a_file_instead_of_a_directory_is_refused(self):
        self.assertFails(self.check(str(self.config / "devcontainer.json")), "isn't a directory.")

    def test_without_a_directory_it_shows_the_usage(self):
        self.assertFails(self.check(), "sandbox: usage: sandbox check-config <dir>")

    def test_with_two_directories_it_shows_the_usage(self):
        self.assertFails(self.check(str(self.config), str(self.config)),
                         "sandbox: usage: sandbox check-config <dir>")


if __name__ == "__main__":
    unittest.main()
