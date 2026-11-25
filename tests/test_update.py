"""`sandbox update`: merge the template config from the template repo's main
into the repo it runs in.

The template repo is a local one: git's url.<base>.insteadOf in the test's HOME
points the sandbox command's GitHub URL at it, so nothing reaches the network.
"""

import os
import unittest

from support import SandboxTestCase, git, is_executable, write

TEMPLATE_URL = "git@github.com:QuiteChridi/devcontainer-template.git"
UPDATED = "Updated. Commit .devcontainer/, then run 'sandbox rebuild' for the sandbox to pick up the change."
UNDO = "To undo the update: git checkout .devcontainer && git clean -fd .devcontainer"


def lines(n, **changed):
    """A file of <n> numbered lines, line <k> replaced by changed["l<k>"]."""
    return "".join(changed.get("l{}".format(i), "line {}".format(i)) + "\n" for i in range(1, n + 1))


def devcontainer_json(name="ContainerTemplate", image="example:1"):
    return '{{\n    "name": "{}",\n    "image": "{}",\n    "features": {{}}\n}}\n'.format(name, image)


# The template config of the first template commit: path -> (content, executable).
BASE = {
    "devcontainer.json": (devcontainer_json(), False),
    "post_create.sh": ("echo setup\n", True),
    "check-sandbox.py": (lines(12), False),
    "notes.txt": ("notes\n", False),
}


class UpdateTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.template = self.tmp / "template"
        self.template.mkdir()
        git("init", "-q", cwd=self.template)
        with open(str(self.gitconfig), "a") as f:
            f.write('[url "file://{}"]\n\tinsteadOf = {}\n'.format(self.template, TEMPLATE_URL))
            f.write("[uploadpack]\n\tallowFilter = true\n")
        self.c1 = self.template_commit(BASE)
        self.repo = self.make_repo("my-app", config=None)
        git("remote", "add", "origin", "git@gitlab.com:someone-else/my-app.git", cwd=self.repo)
        self.config = self.repo / ".devcontainer"

    def template_commit(self, changes):
        """Apply <changes> (path -> (content, executable), or None to delete)
        to the template repo's .devcontainer/ and commit."""
        for path, spec in changes.items():
            target = self.template / ".devcontainer" / path
            if spec is None:
                target.unlink()
            else:
                write(target, spec[0], spec[1])
        git("add", "-A", cwd=self.template)
        git("commit", "-q", "-m", "template change", cwd=self.template)
        return git("rev-parse", "HEAD", cwd=self.template).stdout.strip()

    def adopt(self, commit=None, name="MyApp", marker=True):
        """Give the repo the template config of the first template commit, as
        sandbox update would have left it, and commit it."""
        for path, (content, executable) in BASE.items():
            if path == "devcontainer.json":
                content = devcontainer_json(name=name)
            write(self.config / path, content, executable)
        if marker:
            write(self.config / ".template-version",
                  "url={}\ncommit={}\n".format(TEMPLATE_URL, commit or self.c1))
        self.commit_local()

    def commit_local(self):
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "local change", cwd=self.repo)

    def local(self, path):
        return (self.config / path).read_text()

    def update(self, answer="y\n"):
        return self.sandbox("update", cwd=self.repo, input=answer)

    def assertUpdated(self, r, head):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.endswith(UPDATED + "\n"), r.stdout)
        self.assertEqual(self.local(".template-version"), "url={}\ncommit={}\n".format(TEMPLATE_URL, head))

    def assertUnchanged(self):
        status = git("status", "--porcelain", "--untracked-files=all", cwd=self.repo).stdout
        self.assertEqual(status, "")


class MergeTest(UpdateTestCase):

    def test_up_to_date_changes_nothing(self):
        self.adopt()
        r = self.update(answer="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "Fetching {} ...\nThe template config is up to date (template commit {}).\n"
                         .format(TEMPLATE_URL, self.c1))
        self.assertUnchanged()

    def test_a_template_change_is_shown_then_applied(self):
        self.adopt()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        r = self.update()
        self.assertUpdated(r, c2)
        self.assertEqual(self.local("check-sandbox.py"), lines(12, l2="line 2 template"))
        self.assertTrue(r.stdout.startswith(
            "Fetching {} ...\nMerging template commit {} -> {} with your changes.\n".format(TEMPLATE_URL, self.c1, c2)),
            r.stdout)
        diff, _, after = r.stdout.partition("\nTemplate commit: {}\n".format(c2))
        self.assertIn("\n-line 2\n+line 2 template\n", diff)
        self.assertIn("\n-commit={}\n+commit={}\n".format(self.c1, c2), diff)
        self.assertEqual(after, UPDATED + "\n")
        self.assertEqual(r.stderr, "")

    def test_a_local_change_is_kept(self):
        self.adopt()
        write(self.config / "notes.txt", "my notes\n")
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("notes.txt"), "my notes\n")
        self.assertEqual(self.local("check-sandbox.py"), lines(12, l2="line 2 template"))

    def test_a_local_only_file_is_kept(self):
        self.adopt()
        write(self.config / "mine" / "extra.sh", "mine\n", executable=True)
        self.commit_local()
        c2 = self.template_commit({"notes.txt": ("new notes\n", False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("mine/extra.sh"), "mine\n")
        self.assertTrue(is_executable(self.config / "mine" / "extra.sh"))

    def test_local_and_template_changes_to_one_file_merge(self):
        self.adopt()
        write(self.config / "check-sandbox.py", lines(12, l10="line 10 local"))
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("check-sandbox.py"), lines(12, l2="line 2 template", l10="line 10 local"))

    def test_the_same_change_on_both_sides_is_no_conflict(self):
        self.adopt()
        write(self.config / "notes.txt", "same\n")
        self.commit_local()
        c2 = self.template_commit({"notes.txt": ("same\n", False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("notes.txt"), "same\n")

    def test_conflicting_changes_are_written_with_markers_and_reported(self):
        self.adopt()
        write(self.config / "check-sandbox.py", lines(12, l6="line 6 local"))
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l6="line 6 template"), False),
                                   "notes.txt": ("new notes\n", False)})
        r = self.update()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.local("check-sandbox.py"), lines(12, l6=(
            "<<<<<<< local\nline 6 local\n=======\nline 6 template\n>>>>>>> template {}".format(c2[:7]))))
        # The rest of the update is written too.
        self.assertEqual(self.local("notes.txt"), "new notes\n")
        self.assertEqual(self.local(".template-version"), "url={}\ncommit={}\n".format(TEMPLATE_URL, c2))
        self.assertTrue(r.stderr.endswith(
            "\nsandbox: conflicts in these files; resolve them, then commit:\n"
            "  .devcontainer/check-sandbox.py\n" + UNDO + "\n"), r.stderr)
        self.assertNotIn(UPDATED, r.stdout)

    def test_a_file_deleted_in_the_template_is_deleted(self):
        self.adopt()
        c2 = self.template_commit({"notes.txt": None})
        self.assertUpdated(self.update(), c2)
        self.assertFalse((self.config / "notes.txt").exists())

    def test_a_file_deleted_in_the_template_but_changed_locally_is_kept(self):
        self.adopt()
        write(self.config / "notes.txt", "my notes\n")
        self.commit_local()
        c2 = self.template_commit({"notes.txt": None})
        r = self.update()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.local("notes.txt"), "my notes\n")
        self.assertIn("sandbox: ./notes.txt was deleted in the template but you changed it; kept.\n", r.stderr)
        self.assertIn("  .devcontainer/notes.txt\n", r.stderr)
        self.assertEqual(self.local(".template-version"), "url={}\ncommit={}\n".format(TEMPLATE_URL, c2))

    def test_a_file_you_deleted_stays_deleted_when_the_template_didnt_change_it(self):
        self.adopt()
        (self.config / "notes.txt").unlink()
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        self.assertUpdated(self.update(), c2)
        self.assertFalse((self.config / "notes.txt").exists())

    def test_a_file_you_deleted_is_restored_when_the_template_changed_it(self):
        self.adopt()
        (self.config / "notes.txt").unlink()
        self.commit_local()
        self.template_commit({"notes.txt": ("new notes\n", False)})
        r = self.update()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.local("notes.txt"), "new notes\n")
        self.assertIn("sandbox: you deleted ./notes.txt but the template changed it; "
                      "restored the template's version.\n", r.stderr)
        self.assertIn("  .devcontainer/notes.txt\n", r.stderr)

    def test_a_new_template_file_is_added_with_its_mode(self):
        self.adopt()
        c2 = self.template_commit({"hooks/new.sh": ("echo new\n", True), "hooks/data.txt": ("data\n", False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("hooks/new.sh"), "echo new\n")
        self.assertTrue(is_executable(self.config / "hooks" / "new.sh"))
        self.assertFalse(is_executable(self.config / "hooks" / "data.txt"))

    def test_the_templates_executable_bit_change_is_taken(self):
        self.adopt()
        # A content change on your side doesn't stop the mode change.
        write(self.config / "post_create.sh", "echo my setup\n", executable=True)
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12), True),
                                   "post_create.sh": ("echo setup\n", False)})
        self.assertUpdated(self.update(), c2)
        self.assertTrue(is_executable(self.config / "check-sandbox.py"))
        self.assertFalse(is_executable(self.config / "post_create.sh"))
        self.assertEqual(self.local("post_create.sh"), "echo my setup\n")

    def test_your_executable_bit_is_kept_when_the_template_didnt_change_it(self):
        self.adopt()
        os.chmod(str(self.config / "notes.txt"), 0o755)
        os.chmod(str(self.config / "post_create.sh"), 0o644)
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        self.assertUpdated(self.update(), c2)
        self.assertTrue(is_executable(self.config / "notes.txt"))
        self.assertFalse(is_executable(self.config / "post_create.sh"))

    def test_the_repos_name_is_kept(self):
        self.adopt(name="MyApp")
        c2 = self.template_commit({"devcontainer.json": (devcontainer_json(name="Renamed", image="example:2"), False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="MyApp", image="example:2"))

    def test_a_repo_without_a_template_config_gets_it_named_after_its_folder(self):
        c2 = self.template_commit({"hooks/new.sh": ("echo new\n", True)})
        r = self.update()
        self.assertUpdated(r, c2)
        self.assertIn("No .devcontainer/ yet; installing the template config.\n", r.stdout)
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="my-app"))
        self.assertEqual(self.local("check-sandbox.py"), lines(12))
        self.assertTrue(is_executable(self.config / "post_create.sh"))
        self.assertTrue(is_executable(self.config / "hooks" / "new.sh"))
        self.assertIn("+++ ", r.stdout)

    def test_without_a_template_version_it_offers_a_full_replace(self):
        self.adopt(name="MyApp", marker=False)
        write(self.config / "notes.txt", "my notes\n")
        write(self.config / "mine.txt", "mine\n")
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        r = self.update()
        self.assertUpdated(r, c2)
        self.assertIn("sandbox: .devcontainer/ has no .template-version; offering a full replace.\n", r.stderr)
        self.assertEqual(self.local("notes.txt"), "notes\n")
        self.assertFalse((self.config / "mine.txt").exists())
        self.assertEqual(self.local("check-sandbox.py"), lines(12, l2="line 2 template"))
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="MyApp"))

    def test_an_unknown_template_version_offers_a_full_replace(self):
        gone = "0123456789abcdef0123456789abcdef01234567"
        self.adopt(commit=gone)
        write(self.config / "mine.txt", "mine\n")
        self.commit_local()
        r = self.update()
        self.assertUpdated(r, self.c1)
        self.assertIn("sandbox: base commit {} not found in the template repo; offering a full replace.\n"
                      .format(gone), r.stderr)
        self.assertFalse((self.config / "mine.txt").exists())

    def test_answering_no_changes_nothing(self):
        self.adopt()
        self.template_commit({"notes.txt": ("new notes\n", False)})
        for answer in ["n\n", "\n", "yes\n", ""]:
            with self.subTest(answer=answer):
                r = self.update(answer=answer)
                self.assertUnchanged()
                if answer:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertTrue(r.stdout.endswith("Not updated; nothing changed.\n"), r.stdout)

    def test_uncommitted_changes_to_the_template_config_are_refused(self):
        self.adopt()
        self.template_commit({"notes.txt": ("new notes\n", False)})
        for change in ["modified", "untracked"]:
            with self.subTest(change=change):
                if change == "modified":
                    write(self.config / "notes.txt", "dirty\n")
                    listed = " M .devcontainer/notes.txt\n"
                else:
                    git("checkout", "-q", ".devcontainer", cwd=self.repo)
                    write(self.config / "sub" / "new.txt", "new\n")
                    listed = "?? .devcontainer/sub/new.txt\n"
                r = self.update()
                self.assertFails(r, "sandbox: commit or discard the changes to .devcontainer/ first.")
                self.assertIn(listed, r.stderr)
                self.assertNotIn("Fetching", r.stdout)

    def test_a_result_that_fails_the_merge_checks_is_refused(self):
        self.adopt()
        c2 = self.template_commit({"devcontainer.json": (
            devcontainer_json().replace('"features"', '"initializeCommand": "id",\n    "features"'), False)})
        r = self.update()
        self.assertFails(r, "sandbox: not updating: the merged template config fails the merge checks "
                            "(template commit {}).".format(c2))
        self.assertIn("initializeCommand", r.stderr)
        self.assertUnchanged()

    def test_a_template_symlink_is_refused_in_a_full_replace(self):
        self.adopt(marker=False)
        os.symlink("/etc/passwd", str(self.template / ".devcontainer" / "evil"))
        c2 = self.template_commit({})
        r = self.update()
        self.assertFails(r, "fails the merge checks (template commit {}).".format(c2))
        self.assertIn("./evil\n", r.stderr)
        self.assertIn("only regular files and directories", r.stderr)
        self.assertUnchanged()

    def test_a_template_symlink_is_left_out_of_a_merge(self):
        # The merge goes through regular files only.
        self.adopt()
        os.symlink("/etc/passwd", str(self.template / ".devcontainer" / "evil"))
        c2 = self.template_commit({"notes.txt": ("new notes\n", False)})
        self.assertUpdated(self.update(), c2)
        self.assertFalse(os.path.lexists(str(self.config / "evil")))
        self.assertEqual(self.local("notes.txt"), "new notes\n")

    def test_an_unreachable_template_repo_changes_nothing(self):
        self.adopt()
        self.gitconfig.write_text('[url "file://{}/missing"]\n\tinsteadOf = {}\n'.format(self.tmp, TEMPLATE_URL))
        r = self.update()
        self.assertNotEqual(r.returncode, 0)
        self.assertUnchanged()


class TemplateRepoGuardTest(SandboxTestCase):
    """update refuses to run in the template repo itself, which is developed on
    GitLab and released on GitHub, and only there."""

    REFUSAL = ("sandbox: this is the template repo; change its template config with "
               "'just draft' and 'just merge-draft'.")

    def setUp(self):
        super().setUp()
        # Past the guard, update clones the template repo over SSH; make that
        # fail at once instead of reaching the network.
        self.env["GIT_ALLOW_PROTOCOL"] = "file"

    def update_with_remotes(self, *urls):
        repo = self.make_repo("repo{}".format(len(list(self.tmp.iterdir()))), config=None)
        for i, url in enumerate(urls):
            git("remote", "add", "r{}".format(i), url, cwd=repo)
        return self.sandbox("update", cwd=repo)

    def test_the_template_repo_is_refused(self):
        for url in ["git@github.com:QuiteChridi/devcontainer-template.git",
                    "https://github.com/QuiteChridi/devcontainer-template",
                    "ssh://git@github.com/QuiteChridi/devcontainer-template.git",
                    "git@gitlab.com:schmidiandchridi-group/devcontainer-template.git",
                    "https://gitlab.com/schmidiandchridi-group/devcontainer-template.git",
                    "https://gitlab.com/schmidiandchridi-group/devcontainer-template"]:
            with self.subTest(url=url):
                r = self.update_with_remotes(url)
                self.assertFails(r, self.REFUSAL)
                self.assertNotIn("Fetching", r.stdout)

    def test_any_remote_pointing_at_the_template_repo_counts(self):
        r = self.update_with_remotes("git@gitlab.com:someone-else/my-app.git",
                                     "https://github.com/QuiteChridi/devcontainer-template")
        self.assertFails(r, self.REFUSAL)

    def test_other_repos_are_allowed(self):
        for urls in [["git@gitlab.com:someone-else/my-app.git"],
                     ["git@github.com:someone-else/devcontainer-template.git"],
                     ["https://github.com/QuiteChridi/devcontainer-template-fork"],
                     []]:
            with self.subTest(urls=urls):
                r = self.update_with_remotes(*urls)
                self.assertNotIn(self.REFUSAL, r.stderr)
                self.assertIn("Fetching {} ...".format(TEMPLATE_URL), r.stdout)


if __name__ == "__main__":
    unittest.main()
