"""`sandbox update`: apply the template config from the template repo's main
to the repo it runs in. Core and features/ are overwritten; local/ is created
once and never touched again.

The template repo is a local one: git's url.<base>.insteadOf in the test's HOME
points the sandbox command's GitHub URL at it, so nothing reaches the network.
"""

import os
import unittest

from support import SandboxTestCase, git, is_executable, write

TEMPLATE_URL = "git@github.com:QuiteChridi/devcontainer-template.git"
UPDATED = "Updated. Commit .devcontainer/, then run 'sandbox rebuild' for the sandbox to pick up the change."


def lines(n, **changed):
    """A file of <n> numbered lines, line <k> replaced by changed["l<k>"]."""
    return "".join(changed.get("l{}".format(i), "line {}".format(i)) + "\n" for i in range(1, n + 1))


def devcontainer_json(name="ContainerTemplate", image="example:1"):
    return '{{\n    "name": "{}",\n    "image": "{}",\n    "features": {{}}\n}}\n'.format(name, image)


# The template config before the split (old layout): path -> (content, executable).
OLD_BASE = {
    "devcontainer.json": (devcontainer_json(), False),
    "post_create.sh": ("echo setup\n", True),
    "check-sandbox.py": (lines(12), False),
    "notes.txt": ("notes\n", False),
}

SKELETON = '{\n    "id": "local",\n    "version": "1.0.0"\n}\n'

# What the split adds: features/, the skeleton of local/, and the template
# repo's own local/; neither of the last two reaches other repos.
SPLIT = {
    "features/agy/devcontainer-feature.json": ('{\n    "id": "agy"\n}\n', False),
    "features/agy/install.sh": ("echo agy\n", True),
    "features/python/devcontainer-feature.json": ('{\n    "id": "python"\n}\n', False),
    "features/python/install.sh": ("echo uv\n", True),
    "skeleton/local/devcontainer-feature.json": (SKELETON, False),
    "skeleton/local/install.sh": ("echo local\n", True),
    "local/devcontainer-feature.json": ('{\n    "id": "local",\n    "dependsOn": {"./features/python": {}}\n}\n',
                                        False),
    "local/install.sh": ("echo template repo only\n", True),
}

# The template config of the first template commit on the new layout.
BASE = dict(OLD_BASE, **SPLIT)


class UpdateTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.template = self.tmp / "template"
        self.template.mkdir()
        git("init", "-q", cwd=self.template)
        with open(str(self.gitconfig), "a") as f:
            f.write('[url "file://{}"]\n\tinsteadOf = {}\n'.format(self.template, TEMPLATE_URL))
            f.write("[uploadpack]\n\tallowFilter = true\n")
        self.c0 = self.template_commit(OLD_BASE)
        self.c1 = self.template_commit(SPLIT)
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
        """Give the repo the template config of the first new-layout template
        commit as sandbox update would have left it (local/ from the
        skeleton), and commit it."""
        for path, (content, executable) in BASE.items():
            if path.startswith("local/"):
                continue
            if path.startswith("skeleton/local/"):
                path = path[len("skeleton/"):]
            elif path == "devcontainer.json":
                content = devcontainer_json(name=name)
            write(self.config / path, content, executable)
        self.mark(marker and (commit or self.c1))
        self.commit_local()

    def adopt_old(self, name="MyApp", marker=True):
        """Give the repo the old-layout template config (no local/) and commit it."""
        for path, (content, executable) in OLD_BASE.items():
            if path == "devcontainer.json":
                content = devcontainer_json(name=name)
            write(self.config / path, content, executable)
        self.mark(marker and self.c0)
        self.commit_local()

    def mark(self, commit):
        if commit:
            write(self.config / ".template-version", "url={}\ncommit={}\n".format(TEMPLATE_URL, commit))

    def commit_local(self):
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "local change", cwd=self.repo)

    def local(self, path):
        return (self.config / path).read_text()

    def update(self, answer="y\n"):
        return self.sandbox("update", cwd=self.repo, input=answer)

    def assertUpdated(self, r, head, end=UPDATED + "\n"):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.endswith(end), r.stdout)
        self.assertEqual(self.local(".template-version"), "url={}\ncommit={}\n".format(TEMPLATE_URL, head))

    def assertUnchanged(self):
        status = git("status", "--porcelain", "--untracked-files=all", cwd=self.repo).stdout
        self.assertEqual(status, "")

    def assertRefusedEdits(self, r, *paths):
        """Refused because of local edits to <paths>, with nothing written."""
        self.assertFails(r, output_contains=[
            "not updating: these files differ from the template version (template commit {}):\n".format(self.c1)
            + "".join("  .devcontainer/{}\n".format(p) for p in paths),
            "Move your changes to .devcontainer/local/"])
        self.assertNotIn("Template commit:", r.stdout)
        self.assertUnchanged()


class UpdateTest(UpdateTestCase):
    """A repo on the new layout."""

    def test_up_to_date_changes_nothing(self):
        self.adopt()
        r = self.update(answer="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("up to date (template commit {})".format(self.c1), r.stdout)
        self.assertUnchanged()

    def test_a_template_change_is_shown_then_applied(self):
        self.adopt()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        r = self.update()
        self.assertUpdated(r, c2)
        self.assertEqual(self.local("check-sandbox.py"), lines(12, l2="line 2 template"))
        self.assertTrue(r.stdout.startswith(
            "Fetching {} ...\nUpdating from template commit {} to {}.\n".format(TEMPLATE_URL, self.c1, c2)),
            r.stdout)
        diff, _, after = r.stdout.partition("\nTemplate commit: {}\n".format(c2))
        self.assertIn("\n-line 2\n+line 2 template\n", diff)
        self.assertIn("\n-commit={}\n+commit={}\n".format(self.c1, c2), diff)
        self.assertEqual(after, UPDATED + "\n")
        self.assertEqual(r.stderr, "")

    def test_a_feature_change_is_applied(self):
        self.adopt()
        c2 = self.template_commit({"features/python/install.sh": ("echo uv 2\n", True),
                                   "features/node/install.sh": ("echo node\n", True)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("features/python/install.sh"), "echo uv 2\n")
        self.assertEqual(self.local("features/node/install.sh"), "echo node\n")
        self.assertTrue(is_executable(self.config / "features" / "node" / "install.sh"))

    def test_a_file_deleted_in_the_template_is_deleted(self):
        self.adopt()
        c2 = self.template_commit({"notes.txt": None, "features/python/install.sh": None})
        self.assertUpdated(self.update(), c2)
        self.assertFalse((self.config / "notes.txt").exists())
        self.assertFalse((self.config / "features" / "python" / "install.sh").exists())

    def test_the_templates_modes_are_taken(self):
        self.adopt()
        c2 = self.template_commit({"check-sandbox.py": (lines(12), True),
                                   "post_create.sh": ("echo setup\n", False),
                                   "hooks/data.txt": ("data\n", False)})
        self.assertUpdated(self.update(), c2)
        self.assertTrue(is_executable(self.config / "check-sandbox.py"))
        self.assertFalse(is_executable(self.config / "post_create.sh"))
        self.assertFalse(is_executable(self.config / "hooks" / "data.txt"))

    def test_local_is_never_changed(self):
        self.adopt()
        write(self.config / "local" / "devcontainer-feature.json", '{"id": "local", "dependsOn": {}}\n')
        write(self.config / "local" / "sandbox-check.json", '{"mounts": []}\n')
        (self.config / "local" / "install.sh").unlink()
        self.commit_local()
        # Neither a changed skeleton nor the template repo's own local/ reaches it.
        c2 = self.template_commit({
            "skeleton/local/devcontainer-feature.json": ('{"id": "local", "new": 1}\n', False),
            "skeleton/local/extra.sh": ("echo extra\n", True),
            "local/devcontainer-feature.json": ('{"id": "local", "own": 1}\n', False),
            "notes.txt": ("new notes\n", False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("local/devcontainer-feature.json"), '{"id": "local", "dependsOn": {}}\n')
        self.assertEqual(sorted(p.name for p in (self.config / "local").iterdir()),
                         ["devcontainer-feature.json", "sandbox-check.json"])
        self.assertFalse((self.config / "skeleton").exists())
        self.assertEqual(self.local("notes.txt"), "new notes\n")

    def test_the_repos_name_is_kept(self):
        self.adopt(name="MyApp")
        c2 = self.template_commit({"devcontainer.json": (devcontainer_json(name="Renamed", image="example:2"), False)})
        self.assertUpdated(self.update(), c2)
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="MyApp", image="example:2"))

    def test_a_local_edit_to_core_or_features_is_refused(self):
        self.adopt()
        self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        write(self.config / "check-sandbox.py", lines(12, l10="line 10 local"))
        write(self.config / "features" / "python" / "install.sh", "echo mine\n", executable=True)
        self.commit_local()
        self.assertRefusedEdits(self.update(), "check-sandbox.py", "features/python/install.sh")

    def test_every_kind_of_local_edit_outside_local_is_refused(self):
        def added():
            write(self.config / "mine" / "extra.sh", "mine\n", executable=True)
            return "mine/extra.sh"

        def deleted():
            (self.config / "notes.txt").unlink()
            return "notes.txt"

        def mode():
            os.chmod(str(self.config / "post_create.sh"), 0o644)
            return "post_create.sh"


        def symlink():
            os.symlink("notes.txt", str(self.config / "link"))
            return "link"

        self.adopt()
        self.template_commit({"notes.txt": ("new notes\n", False)})
        clean = git("rev-parse", "HEAD", cwd=self.repo).stdout.strip()
        for edit in [added, deleted, mode, symlink]:
            with self.subTest(edit=edit.__name__):
                git("reset", "-q", "--hard", clean, cwd=self.repo)
                path = edit()
                self.commit_local()
                self.assertRefusedEdits(self.update(), path)

    def test_without_a_template_version_core_and_features_are_replaced(self):
        self.adopt(marker=False)
        write(self.config / "notes.txt", "my notes\n")
        write(self.config / "mine.txt", "mine\n")
        write(self.config / "local" / "install.sh", "echo mine\n", executable=True)
        self.commit_local()
        c2 = self.template_commit({"check-sandbox.py": (lines(12, l2="line 2 template"), False)})
        r = self.update()
        self.assertUpdated(r, c2)
        self.assertIn("sandbox: .devcontainer/ has no .template-version, so local edits to core and features/ "
                      "can't be found; offering a full replace of them.\n", r.stderr)
        self.assertEqual(self.local("notes.txt"), "notes\n")
        self.assertFalse((self.config / "mine.txt").exists())
        self.assertEqual(self.local("local/install.sh"), "echo mine\n")
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="MyApp"))

    def test_an_unknown_template_version_offers_a_full_replace(self):
        gone = "0123456789abcdef0123456789abcdef01234567"
        self.adopt(commit=gone)
        write(self.config / "mine.txt", "mine\n")
        self.commit_local()
        r = self.update()
        self.assertUpdated(r, self.c1)
        self.assertIn("sandbox: template commit {} isn't in the template repo, so local edits to core and "
                      "features/ can't be found; offering a full replace of them.\n".format(gone), r.stderr)
        self.assertFalse((self.config / "mine.txt").exists())
        self.assertEqual(self.local("local/devcontainer-feature.json"), SKELETON)

    def test_answering_no_changes_nothing(self):
        self.adopt()
        self.template_commit({"notes.txt": ("new notes\n", False)})
        for answer in ["n\n", "\n", "yes\n", ""]:
            with self.subTest(answer=answer):
                r = self.update(answer=answer)
                self.assertUnchanged()
                if answer:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertIn("Not updated", r.stdout)

    def test_uncommitted_changes_to_the_template_config_are_refused(self):
        self.adopt()
        self.template_commit({"notes.txt": ("new notes\n", False)})
        for change in ["modified", "untracked"]:
            with self.subTest(change=change):
                if change == "modified":
                    write(self.config / "local" / "install.sh", "dirty\n")
                    listed = " M .devcontainer/local/install.sh\n"
                else:
                    git("checkout", "-q", ".devcontainer", cwd=self.repo)
                    write(self.config / "sub" / "new.txt", "new\n")
                    listed = "?? .devcontainer/sub/new.txt\n"
                r = self.update()
                self.assertFails(r, output_contains=["commit or discard the changes to .devcontainer/"])
                self.assertIn(listed, r.stderr)
                self.assertNotIn("Fetching", r.stdout)

    def test_a_result_that_fails_the_merge_checks_is_refused(self):
        self.adopt()
        c2 = self.template_commit({"features/python/devcontainer-feature.json": (
            '{"id": "python", "initializeCommand": "id"}\n', False)})
        r = self.update()
        self.assertFails(r, output_contains=["fails the merge checks", c2])
        self.assertIn("./features/python/devcontainer-feature.json\n", r.stderr)
        self.assertUnchanged()

    def test_the_merge_checks_cover_local(self):
        self.adopt()
        write(self.config / "local" / "devcontainer-feature.json", '{"id": "local", "initializeCommand": "id"}\n')
        self.commit_local()
        c2 = self.template_commit({"notes.txt": ("new notes\n", False)})
        r = self.update()
        self.assertFails(r, output_contains=["fails the merge checks", c2])
        self.assertIn("./local/devcontainer-feature.json\n", r.stderr)
        self.assertUnchanged()

    def test_a_template_symlink_is_refused(self):
        self.adopt()
        os.symlink("/etc/passwd", str(self.template / ".devcontainer" / "features" / "evil"))
        c2 = self.template_commit({})
        r = self.update()
        self.assertFails(r, output_contains=["fails the merge checks", c2])
        self.assertIn("./features/evil\n", r.stderr)
        self.assertIn("only regular files and directories", r.stderr)
        self.assertUnchanged()

    def test_an_unreachable_template_repo_changes_nothing(self):
        self.adopt()
        self.gitconfig.write_text('[url "file://{}/missing"]\n\tinsteadOf = {}\n'.format(self.tmp, TEMPLATE_URL))
        r = self.update()
        self.assertNotEqual(r.returncode, 0)
        self.assertUnchanged()


class InstallTest(UpdateTestCase):
    """A repo without .devcontainer/."""

    def test_it_gets_the_template_config_named_after_its_folder(self):
        c2 = self.template_commit({"hooks/new.sh": ("echo new\n", True)})
        r = self.update()
        self.assertUpdated(r, c2)
        self.assertIn("No .devcontainer/ yet", r.stdout)
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="my-app"))
        self.assertEqual(self.local("check-sandbox.py"), lines(12))
        self.assertTrue(is_executable(self.config / "post_create.sh"))
        self.assertTrue(is_executable(self.config / "hooks" / "new.sh"))
        self.assertEqual(self.local("features/python/install.sh"), "echo uv\n")
        self.assertIn("+++ ", r.stdout)

    def test_local_is_created_from_the_skeleton(self):
        self.assertUpdated(self.update(), self.c1)
        self.assertEqual(self.local("local/devcontainer-feature.json"), SKELETON)
        self.assertEqual(self.local("local/install.sh"), "echo local\n")
        self.assertTrue(is_executable(self.config / "local" / "install.sh"))
        # The skeleton stays in the template repo.
        self.assertFalse((self.config / "skeleton").exists())


class MigrationTest(UpdateTestCase):
    """A repo on the old layout: a template version but no local/."""

    FORMER_CORE = ("agy and python were part of the old core and are optional features now. "
                   "To keep them, enable them in .devcontainer/local/devcontainer-feature.json, "
                   "then run 'sandbox rebuild':\n"
                   '    "dependsOn": {\n'
                   '        "./features/agy": {},\n'
                   '        "./features/python": {}\n'
                   '    }\n')

    def test_it_names_the_former_core_parts_that_are_optional_features_now(self):
        self.adopt_old()
        r = self.update()
        self.assertIn(UPDATED + "\n\n" + self.FORMER_CORE + "\nYou had no changes", r.stdout)
        self.assertEqual(self.local("local/devcontainer-feature.json"), SKELETON)

    def test_only_the_former_core_parts_the_template_still_has_are_named(self):
        self.template_commit({"features/agy/devcontainer-feature.json": None, "features/agy/install.sh": None})
        self.adopt_old()
        r = self.update()
        self.assertIn("python was part of the old core and is an optional feature now. To keep it, enable it in "
                      ".devcontainer/local/devcontainer-feature.json, then run 'sandbox rebuild':\n"
                      '    "dependsOn": {\n'
                      '        "./features/python": {}\n'
                      '    }\n', r.stdout)

    def port_hint(self):
        return ("Your changes to the old template config (template commit {}); "
                "port them to .devcontainer/local/ by hand:\n".format(self.c0))

    def test_core_features_and_local_are_written_and_your_old_edits_printed(self):
        self.adopt_old(name="MyApp")
        write(self.config / "notes.txt", "my notes\n")
        write(self.config / "mine" / "extra.sh", "mine\n", executable=True)
        self.commit_local()
        r = self.update()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Migrating from template commit {} (old layout, no local/) to {}.\n"
                      .format(self.c0, self.c1), r.stdout)
        self.assertEqual(self.local(".template-version"), "url={}\ncommit={}\n".format(TEMPLATE_URL, self.c1))
        self.assertEqual(self.local("notes.txt"), "notes\n")
        self.assertFalse((self.config / "mine").exists())
        self.assertEqual(self.local("features/python/install.sh"), "echo uv\n")
        self.assertEqual(self.local("local/devcontainer-feature.json"), SKELETON)
        self.assertFalse((self.config / "skeleton").exists())
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="MyApp"))
        _, updated, old = r.stdout.partition(UPDATED + "\n")
        self.assertTrue(updated, r.stdout)
        self.assertTrue(old.startswith("\n" + self.FORMER_CORE + "\n" + self.port_hint()), old)
        self.assertIn("\n-notes\n+my notes\n", old)
        self.assertIn("mine/extra.sh", old)
        self.assertIn("\n+mine\n", old)
        # Neither the name nor the template version is an edit to port.
        self.assertNotIn("MyApp", old)
        self.assertNotIn("commit=", old)

    def test_without_old_edits_it_says_so(self):
        self.adopt_old()
        self.assertUpdated(self.update(), self.c1, end="\n\nYou had no changes to the old template "
                                                        "config (template commit {}).\n".format(self.c0))

    def test_answering_no_changes_nothing(self):
        self.adopt_old()
        r = self.update(answer="n\n")
        self.assertIn("Not updated", r.stdout)
        self.assertUnchanged()

    def test_without_a_template_version_it_offers_a_full_replace(self):
        self.adopt_old(marker=False)
        write(self.config / "mine.txt", "mine\n")
        self.commit_local()
        r = self.update()
        # The former core parts are named; there are no old edits to show.
        self.assertUpdated(r, self.c1, end=UPDATED + "\n\n" + self.FORMER_CORE)
        self.assertIn("sandbox: .devcontainer/ has no .template-version, so local edits to core and features/ "
                      "can't be found; offering a full replace of them.\n", r.stderr)
        self.assertFalse((self.config / "mine.txt").exists())
        self.assertEqual(self.local("local/devcontainer-feature.json"), SKELETON)


class TemplateRepoGuardTest(SandboxTestCase):
    """update refuses to run in the template repo itself, which is developed on
    GitLab and released on GitHub, and only there."""

    REFUSAL = "this is the template repo"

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
                self.assertFails(r, output_contains=[self.REFUSAL, "'just draft' and 'just merge-draft'"])
                self.assertNotIn("Fetching", r.stdout)

    def test_any_remote_pointing_at_the_template_repo_counts(self):
        r = self.update_with_remotes("git@gitlab.com:someone-else/my-app.git",
                                     "https://github.com/QuiteChridi/devcontainer-template")
        self.assertFails(r, output_contains=[self.REFUSAL])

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
