"""The development task `just release X.Y.Z`: tag a commit on main whose
pipeline passed as the release vX.Y.Z, and push the tag.

It runs through `just` in a clone of a local origin holding a copy of this
repo's `justfile` and `bin/`, so it never touches this repo. `glab` is a fake
that logs its calls and prints $FAKE_PIPELINES as the GitLab API's answer.
"""

import json
import os
import shutil
import subprocess
import unittest

from support import ROOT, SandboxTestCase, git, in_container, write

FAKE_GLAB = r"""#!/usr/bin/env bash
set -u
printf -v line '\x1f%s' "$@"
printf 'glab%s\n' "$line" >> "$FAKE_LOG"
printf '%s\n' "${FAKE_PIPELINES:-[]}"
"""


class ReleaseTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        with open(str(self.gitconfig), "a") as f:
            f.write("[user]\n\tname = Dev\n\temail = dev@example.com\n")
        self.origin = self.tmp / "origin.git"
        git("init", "-q", "--bare", "-b", "main", str(self.origin))
        self.ws = self.tmp / "ws"
        git("clone", "-q", str(self.origin), str(self.ws))
        git("checkout", "-q", "-b", "main", cwd=self.ws)
        shutil.copy2(str(ROOT / "justfile"), str(self.ws / "justfile"))
        shutil.copytree(str(ROOT / "bin"), str(self.ws / "bin"))
        self.commit("first")
        git("push", "-q", "origin", "main", cwd=self.ws)
        self.head = self.rev("HEAD")
        write(self.tmp / "fakebin" / "glab", FAKE_GLAB, executable=True)
        self.env["PATH"] = "{}:{}".format(self.tmp / "fakebin", self.env["PATH"])
        self.passed(self.head)

    def commit(self, message):
        write(self.ws / "notes.txt", message + "\n")
        git("add", "-A", cwd=self.ws)
        git("commit", "-q", "-m", message, cwd=self.ws)

    def rev(self, ref, repo=None):
        return git("rev-parse", ref, cwd=repo or self.ws).stdout.strip()

    def passed(self, sha, status="success"):
        self.env["FAKE_PIPELINES"] = json.dumps([{"id": 2, "sha": sha, "ref": "main", "status": status}])

    def just(self, *args):
        return subprocess.run(["just", *args], cwd=str(self.ws), env=self.env, input="",
                              capture_output=True, text=True, timeout=60)

    def origin_tags(self):
        return git("tag", "-l", cwd=self.origin).stdout.split()

    def assertRefused(self, r, why):
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(why, r.stderr)
        self.assertEqual(self.origin_tags(), [])
        self.assertEqual(git("tag", "-l", cwd=self.ws).stdout, "")


class ReleaseTest(ReleaseTestCase):

    def test_tags_head_and_pushes_the_tag(self):
        r = self.just("release", "1.2.0")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.origin_tags(), ["v1.2.0"])
        self.assertEqual(self.rev("v1.2.0^{commit}", repo=self.origin), self.head)
        # Annotated, so it records who released it and when.
        self.assertEqual(git("cat-file", "-t", "v1.2.0", cwd=self.origin).stdout.strip(), "tag")
        self.assertEqual(self.calls("glab"),
                         [["api", "projects/:id/pipelines?sha={}&ref=main".format(self.head)]])
        self.assertIn("Released v1.2.0", r.stdout)

    def test_an_older_commit_on_main_can_be_released(self):
        self.commit("second")
        git("push", "-q", "origin", "main", cwd=self.ws)
        git("checkout", "-q", self.head, cwd=self.ws)
        self.assertEqual(self.just("release", "1.0.0").returncode, 0)
        self.assertEqual(self.rev("v1.0.0^{commit}", repo=self.origin), self.head)

    def test_a_dirty_tree_is_refused(self):
        write(self.ws / "untracked.txt", "x\n")
        self.assertRefused(self.just("release", "1.0.0"), "working tree isn't clean")
        os.unlink(str(self.ws / "untracked.txt"))
        write(self.ws / "notes.txt", "changed\n")
        self.assertRefused(self.just("release", "1.0.0"), "working tree isn't clean")

    def test_a_commit_not_on_main_is_refused(self):
        self.commit("unpushed")
        self.passed(self.rev("HEAD"))
        self.assertRefused(self.just("release", "1.0.0"), "isn't on main of origin")

    def test_a_pipeline_that_hasnt_passed_is_refused(self):
        for status in ["failed", "running", "canceled"]:
            with self.subTest(status=status):
                self.passed(self.head, status=status)
                self.assertRefused(self.just("release", "1.0.0"), "pipeline for {} is {}".format(self.head, status))
        self.env["FAKE_PIPELINES"] = "[]"
        self.assertRefused(self.just("release", "1.0.0"), "no pipeline for {}".format(self.head))

    def test_a_version_that_isnt_X_Y_Z_is_refused(self):
        for version in ["v1.0.0", "1.0", "01.0.0", "1.0.0-rc1", ""]:
            with self.subTest(version=version):
                self.assertRefused(self.just("release", version), "usage: bin/dev release X.Y.Z")

    def test_a_version_not_above_the_last_release_is_refused(self):
        self.assertEqual(self.just("release", "1.2.0").returncode, 0)
        self.commit("second")
        git("push", "-q", "origin", "main", cwd=self.ws)
        self.passed(self.rev("HEAD"))
        for version in ["1.2.0", "1.1.9"]:
            with self.subTest(version=version):
                r = self.just("release", version)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("isn't above the last release v1.2.0", r.stderr)
        self.assertEqual(self.origin_tags(), ["v1.2.0"])


@unittest.skipUnless(in_container(), "needs to run inside a container")
class GuardTest(ReleaseTestCase):

    def test_refuses_to_run_inside_a_container(self):
        del self.env["SANDBOX_TEST"]
        self.assertRefused(self.just("release", "1.0.0"), "on the host")


if __name__ == "__main__":
    unittest.main()
