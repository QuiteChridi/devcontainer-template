"""The shared fixtures themselves: they must never reach outside the test's
temporary directory."""

import os
import subprocess
import unittest
from unittest import mock

from support import SandboxTestCase, environ_without_git, git


class InheritedGitEnvTest(SandboxTestCase):
    """git exports GIT_DIR and friends to the commands it runs, such as
    `git rebase --exec`; fixtures that inherit them would write into that repo."""

    def setUp(self):
        super().setUp()
        self.outer = self.tmp / "outer"
        subprocess.run(["git", "init", "-q", str(self.outer)], check=True, capture_output=True,
                       env=environ_without_git())
        self.outer_config = (self.outer / ".git" / "config").read_text()

    def test_fixtures_leave_the_repo_in_git_dir_untouched(self):
        outer_env = {"GIT_DIR": str(self.outer / ".git"), "GIT_WORK_TREE": str(self.outer),
                     "GIT_INDEX_FILE": str(self.outer / ".git" / "index")}
        with mock.patch.dict(os.environ, outer_env):
            repo = self.make_repo("inner")
            git("add", "-A", cwd=repo)
            git("commit", "-q", "-m", "inner", cwd=repo)
        self.assertEqual((self.outer / ".git" / "config").read_text(), self.outer_config)
        self.assertNotEqual(git("rev-parse", "-q", "--verify", "HEAD", cwd=self.outer, check=False).returncode, 0)
        self.assertEqual(git("log", "--format=%s", cwd=repo).stdout, "inner\n")

    def test_environ_without_git_drops_every_git_variable(self):
        with mock.patch.dict(os.environ, {"GIT_DIR": "/x", "GIT_PREFIX": "y/", "GIT_CONFIG_COUNT": "1"}):
            self.assertEqual([k for k in environ_without_git() if k.startswith("GIT_")], [])


if __name__ == "__main__":
    unittest.main()
