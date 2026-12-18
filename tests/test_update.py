"""`sandbox update`: install a template repo's sandbox command and template
config (template/) into the repo it runs in. Core and features/ are
overwritten; local/ is created once from template/local/ and never touched
again; only the repo's "name" survives. No diff, no prompt (ADR 0005).

The tests run an installed copy of bin/sandbox from the test's HOME, since
update replaces the running command. The template repo is a local one:
--from takes its path, and git's url.<base>.insteadOf in the test's HOME points
the sandbox command's URL at it, so nothing reaches the network.
"""

import os
import re
import shutil
import unittest

from support import SANDBOX, SandboxTestCase, git, is_executable, write

# HTTPS, so update needs no SSH key; the tests reach it through file://.
TEMPLATE_URL = "https://github.com/QuiteChridi/devcontainer-template.git"
UPDATED = "Updated. Commit .devcontainer/, then run 'sandbox rebuild' for the sandbox to pick up the change."


def devcontainer_json(name="ContainerTemplate", image="example:1"):
    return '{{\n    "name": "{}",\n    "image": "{}",\n    "features": {{}}\n}}\n'.format(name, image)


LOCAL = '{\n    "id": "local",\n    "version": "1.0.0"\n}\n'

# The template config in the template repo's template/: path -> (content, executable).
TEMPLATE = {
    "devcontainer.json": (devcontainer_json(), False),
    "post_create.sh": ("echo setup\n", True),
    "check-sandbox.py": ("print('ok')\n", False),
    "notes.txt": ("notes\n", False),
    "features/agy/devcontainer-feature.json": ('{\n    "id": "agy"\n}\n', False),
    "features/agy/install.sh": ("echo agy\n", True),
    "features/uv-python/devcontainer-feature.json": ('{\n    "id": "uv-python"\n}\n', False),
    "features/uv-python/install.sh": ("echo uv\n", True),
    "local/devcontainer-feature.json": (LOCAL, False),
    "local/install.sh": ("echo local\n", True),
}


def with_version(command, version):
    """The sandbox command source <command> as a release <version> installs it."""
    stamped, n = re.subn(r'(?m)^VERSION = "unreleased"$', 'VERSION = "{}"'.format(version), command)
    assert n == 1
    return stamped


def tree(root):
    """{relative path: (content, executable)} of the files under <root>."""
    out = {}
    for dirpath, _, filenames in os.walk(str(root)):
        for name in filenames:
            path = os.path.join(dirpath, name)
            with open(path) as f:
                out[os.path.relpath(path, str(root))] = (f.read(), is_executable(path))
    return out


class UpdateTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.template = self.tmp / "template-repo"
        self.template.mkdir()
        git("init", "-q", "-b", "main", cwd=self.template)
        with open(str(self.gitconfig), "a") as f:
            f.write('[url "file://{}"]\n\tinsteadOf = {}\n'.format(self.template, TEMPLATE_URL))
        # The template repo's sandbox command: this repo's, marked so it can
        # be told apart from the installed one.
        self.checkout_command = SANDBOX.read_text() + "# the checkout's\n"
        write(self.template / "bin" / "sandbox", self.checkout_command, executable=True)
        self.c1 = self.template_commit(TEMPLATE)
        # The installed sandbox command, which update replaces.
        self.command = self.home / ".local" / "bin" / "sandbox"
        write(self.command, SANDBOX.read_text(), executable=True)
        self.repo = self.make_repo("my-app", config=None)
        git("remote", "add", "origin", "git@gitlab.com:someone-else/my-app.git", cwd=self.repo)
        self.config = self.repo / ".devcontainer"

    def template_change(self, changes):
        """Apply <changes> (path -> (content, executable), or None to delete)
        to the template repo's template/, uncommitted."""
        for path, spec in changes.items():
            target = self.template / "template" / path
            if spec is None:
                target.unlink()
            else:
                write(target, spec[0], spec[1])

    def template_commit(self, changes):
        self.template_change(changes)
        git("add", "-A", cwd=self.template)
        git("commit", "-q", "-m", "template change", cwd=self.template)
        return git("rev-parse", "HEAD", cwd=self.template).stdout.strip()

    def commit_local(self):
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "local change", cwd=self.repo)

    def local(self, path):
        return (self.config / path).read_text()

    def update(self, *args, cwd=None, command=None):
        # No answer on stdin: update asks nothing.
        return self.sandbox("update", *args, cwd=cwd or self.repo, command=command or self.command)

    def update_from(self, cwd=None):
        return self.update("--from", str(self.template), cwd=cwd)

    def installed(self, name="MyApp"):
        """Install the template config, rename the repo to <name> and commit."""
        self.assertUpdated(self.update_from())
        write(self.config / "devcontainer.json", devcontainer_json(name=name))
        self.commit_local()

    def from_marker(self, commit, dirty="no"):
        return "from={}\ncommit={}\ndirty={}\n".format(self.template, commit, dirty)

    def assertUpdated(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stderr, "")
        self.assertTrue(r.stdout.endswith(UPDATED + "\n"), r.stdout)

    def assertUnchanged(self):
        status = git("status", "--porcelain", "--untracked-files=all", cwd=self.repo).stdout
        self.assertEqual(status, "")

    def assertCommandUnchanged(self, before=None):
        """The installed sandbox command is still <before>, by default the one
        the test started with."""
        self.assertEqual(self.command.read_text(), before or SANDBOX.read_text())


class FromTest(UpdateTestCase):
    """--from <checkout>: the development path."""

    def test_a_new_repo_gets_the_template_config_named_after_its_folder(self):
        r = self.update_from()
        self.assertUpdated(r)
        expected = {path: spec for path, spec in TEMPLATE.items()}
        expected["devcontainer.json"] = (devcontainer_json(name="my-app"), False)
        expected[".template-version"] = (self.from_marker(self.c1), False)
        self.assertEqual(tree(self.config), expected)
        self.assertEqual(r.stderr, "")

    def test_the_checkouts_sandbox_command_is_installed_first_and_writes_the_config(self):
        new = self.checkout_command.replace("Updated. Commit", "Updated by the new command. Commit")
        write(self.template / "bin" / "sandbox", new, executable=True)
        r = self.update_from()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.command.read_text(), new)
        self.assertTrue(is_executable(self.command))
        self.assertIn("Installed the new sandbox command at {}.\n".format(self.command), r.stdout)
        self.assertTrue(r.stdout.endswith("Updated by the new command. Commit .devcontainer/, then run "
                                          "'sandbox rebuild' for the sandbox to pick up the change.\n"), r.stdout)

    def test_the_same_sandbox_command_isnt_replaced(self):
        write(self.command, self.checkout_command, executable=True)
        r = self.update_from()
        self.assertUpdated(r)
        self.assertNotIn("Installed the new sandbox command", r.stdout)

    def test_committed_edits_to_core_and_features_are_overwritten(self):
        self.installed(name="MyApp")
        write(self.config / "notes.txt", "my notes\n")
        write(self.config / "mine.txt", "mine\n")
        write(self.config / "features" / "uv-python" / "install.sh", "echo mine\n", executable=True)
        os.chmod(str(self.config / "post_create.sh"), 0o644)
        self.commit_local()
        self.assertUpdated(self.update_from())
        self.assertEqual(self.local("notes.txt"), "notes\n")
        self.assertFalse((self.config / "mine.txt").exists())
        self.assertEqual(self.local("features/uv-python/install.sh"), "echo uv\n")
        self.assertTrue(is_executable(self.config / "post_create.sh"))
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="MyApp"))

    def test_template_changes_are_applied_and_only_local_and_the_name_kept(self):
        self.installed(name="MyApp")
        write(self.config / "local" / "devcontainer-feature.json", '{"id": "local", "dependsOn": {}}\n')
        (self.config / "local" / "install.sh").unlink()
        self.commit_local()
        c2 = self.template_commit({
            "devcontainer.json": (devcontainer_json(name="Renamed", image="example:2"), False),
            "notes.txt": None,
            "features/uv-python/install.sh": ("echo uv 2\n", False),
            "features/node/install.sh": ("echo node\n", True),
            "local/devcontainer-feature.json": ('{"id": "local", "new": 1}\n', False)})
        self.assertUpdated(self.update_from())
        self.assertEqual(self.local("devcontainer.json"), devcontainer_json(name="MyApp", image="example:2"))
        self.assertFalse((self.config / "notes.txt").exists())
        self.assertEqual(self.local("features/uv-python/install.sh"), "echo uv 2\n")
        self.assertFalse(is_executable(self.config / "features" / "uv-python" / "install.sh"))
        self.assertTrue(is_executable(self.config / "features" / "node" / "install.sh"))
        self.assertEqual(sorted(p.name for p in (self.config / "local").iterdir()), ["devcontainer-feature.json"])
        self.assertEqual(self.local("local/devcontainer-feature.json"), '{"id": "local", "dependsOn": {}}\n')
        self.assertEqual(self.local(".template-version"), self.from_marker(c2))

    def test_a_second_update_writes_nothing(self):
        self.installed()
        r = self.update_from()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("The installed config is up to date ({} at {}).\n".format(self.template, self.c1), r.stdout)
        self.assertUnchanged()

    def test_the_working_tree_of_the_checkout_is_installed_and_marked_dirty(self):
        self.template_change({"notes.txt": ("uncommitted\n", False), "new.txt": ("untracked\n", False)})
        write(self.template / ".gitignore", "*.pyc\n")
        write(self.template / "template" / "cache.pyc", "ignored\n")
        self.assertUpdated(self.update_from())
        self.assertEqual(self.local("notes.txt"), "uncommitted\n")
        self.assertEqual(self.local("new.txt"), "untracked\n")
        self.assertFalse((self.config / "cache.pyc").exists())
        self.assertEqual(self.local(".template-version"), self.from_marker(self.c1, dirty="yes"))

    def test_uncommitted_changes_to_the_installed_config_are_refused(self):
        self.installed()
        self.template_commit({"notes.txt": ("new notes\n", False)})
        write(self.template / "bin" / "sandbox", self.checkout_command + "# newer\n", executable=True)
        for change in ["modified", "untracked"]:
            with self.subTest(change=change):
                if change == "modified":
                    write(self.config / "local" / "install.sh", "dirty\n")
                    listed = " M .devcontainer/local/install.sh\n"
                else:
                    git("checkout", "-q", ".devcontainer", cwd=self.repo)
                    write(self.config / "sub" / "new.txt", "new\n")
                    listed = "?? .devcontainer/sub/new.txt\n"
                r = self.update_from()
                self.assertFails(r, output_contains=["commit or discard the changes to .devcontainer/", listed])
                self.assertEqual(self.local("notes.txt"), "notes\n")
                self.assertCommandUnchanged(self.checkout_command)

    def test_a_result_that_fails_the_merge_checks_is_refused(self):
        def template_hook():
            self.template_change({"features/uv-python/devcontainer-feature.json": (
                '{"id": "uv-python", "initializeCommand": "id"}\n', False)})
            return "./features/uv-python/devcontainer-feature.json"

        def local_hook():
            write(self.config / "local" / "devcontainer-feature.json", '{"id": "local", "initializeCommand": "id"}\n')
            self.commit_local()
            return "./local/devcontainer-feature.json"

        def template_symlink():
            os.symlink("/etc/passwd", str(self.template / "template" / "features" / "evil"))
            return "./features/evil"

        self.installed()
        clean = git("rev-parse", "HEAD", cwd=self.repo).stdout.strip()
        write(self.template / "bin" / "sandbox", self.checkout_command + "# newer\n", executable=True)
        for edit in [template_hook, local_hook, template_symlink]:
            with self.subTest(edit=edit.__name__):
                git("reset", "-q", "--hard", clean, cwd=self.repo)
                git("checkout", "-q", "template", cwd=self.template)
                git("clean", "-qfd", "template", cwd=self.template)
                path = edit()
                r = self.update_from()
                self.assertFails(r, output_contains=["fails the merge checks", path + "\n"])
                self.assertUnchanged()
                self.assertCommandUnchanged(self.checkout_command)

    def test_a_folder_that_isnt_a_template_repo_checkout_is_refused(self):
        other = self.make_repo("other", config=None)
        for path, why in [(other, "has no template/ and bin/sandbox"),
                          (self.template / "template", "isn't the root of a git repo"),
                          (self.tmp / "missing", "isn't the root of a git repo")]:
            with self.subTest(path=path):
                r = self.update("--from", str(path))
                self.assertFails(r, output_contains=[why])
                self.assertFalse(self.config.exists())

    def test_it_works_in_the_template_repo_itself(self):
        git("remote", "add", "origin", "git@gitlab.com:schmidiandchridi-group/devcontainer-template.git",
            cwd=self.template)
        r = self.update("--from", ".", cwd=self.template)
        self.assertUpdated(r)
        installed = self.template / ".devcontainer"
        self.assertEqual((installed / "local" / "install.sh").read_text(), "echo local\n")
        self.assertEqual((installed / ".template-version").read_text(), self.from_marker(self.c1))


class ReleaseTest(UpdateTestCase):
    """No --from: a release of the template repo, a tag vX.Y.Z."""

    def setUp(self):
        super().setUp()
        self.releases = {}
        for version in ["v1.0.0", "v1.10.0", "v1.2.0"]:
            self.release(version)
        # A commit after the last release, and tags that aren't releases.
        self.template_commit({"notes.txt": ("unreleased\n", False)})
        git("tag", "v2.0", cwd=self.template)
        git("tag", "latest", cwd=self.template)

    def release(self, version, command=None):
        """Commit a template config whose notes.txt names <version>, tag it
        (annotated) and return its commit."""
        if command is not None:
            write(self.template / "bin" / "sandbox", command, executable=True)
        commit = self.template_commit({"notes.txt": ("{}\n".format(version), False)})
        git("tag", "-a", "-m", version, version, cwd=self.template)
        self.releases[version] = commit
        return commit

    def install_command(self, version):
        write(self.command, with_version(SANDBOX.read_text(), version), executable=True)

    def marker(self, version):
        return "url={}\nversion={}\ncommit={}\n".format(TEMPLATE_URL, version, self.releases[version])

    def test_the_highest_release_is_installed(self):
        r = self.update()
        self.assertUpdated(r)
        self.assertTrue(r.stdout.startswith("Fetching release v1.10.0 of {} ...\n".format(TEMPLATE_URL)), r.stdout)
        self.assertEqual(self.local("notes.txt"), "v1.10.0\n")
        self.assertEqual(self.local("local/devcontainer-feature.json"), LOCAL)
        self.assertEqual(self.local(".template-version"), self.marker("v1.10.0"))

    def test_a_given_release_is_installed(self):
        self.assertUpdated(self.update("--version", "v1.2.0"))
        self.assertEqual(self.local("notes.txt"), "v1.2.0\n")
        self.assertEqual(self.local(".template-version"), self.marker("v1.2.0"))

    def test_an_unknown_release_is_refused(self):
        for version in ["v9.9.9", "v2.0", "latest", "1.2.0"]:
            with self.subTest(version=version):
                r = self.update("--version", version)
                self.assertFails(r, output_contains=["no release {}".format(version)])
                self.assertFalse(self.config.exists())
                self.assertCommandUnchanged()

    def test_a_sandbox_command_tracked_in_a_git_repo_isnt_replaced(self):
        # Such as bin/sandbox in a template repo checkout, run directly.
        r = self.update(command=self.template / "bin" / "sandbox")
        self.assertFails(r, output_contains=["is tracked in a git repo", "run the installed sandbox command"])
        self.assertEqual((self.template / "bin" / "sandbox").read_text(), self.checkout_command)
        self.assertFalse(self.config.exists())

    def test_version_and_from_together_are_refused(self):
        r = self.update("--version", "v1.2.0", "--from", str(self.template))
        self.assertFails(r, output_contains=["usage: sandbox update"])
        self.assertFalse(self.config.exists())

    def test_an_older_sandbox_command_is_replaced_by_the_release(self):
        for installed in ["v1.2.0", "unreleased"]:
            with self.subTest(installed=installed):
                self.install_command(installed)
                r = self.update()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("Installed the new sandbox command at {}.\n".format(self.command), r.stdout)
                self.assertEqual(self.command.read_text(), with_version(self.checkout_command, "v1.10.0"))
                self.assertTrue(is_executable(self.command))
                shutil.rmtree(str(self.config))

    def test_the_new_command_writes_the_config(self):
        new = self.checkout_command.replace("Updated. Commit", "Updated by the new command. Commit")
        self.release("v1.11.0", command=new)
        self.install_command("v1.10.0")
        r = self.update()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Updated by the new command.", r.stdout)
        self.assertEqual(self.local(".template-version"), self.marker("v1.11.0"))

    def test_an_equal_or_newer_sandbox_command_isnt_replaced(self):
        for installed in ["v1.10.0", "v1.10.1", "v2.0.0"]:
            with self.subTest(installed=installed):
                self.install_command(installed)
                r = self.update()
                self.assertUpdated(r)
                self.assertNotIn("Installed the new sandbox command", r.stdout)
                self.assertEqual(self.command.read_text(), with_version(SANDBOX.read_text(), installed))
                shutil.rmtree(str(self.config))

    def test_updating_twice_at_the_same_release_writes_nothing(self):
        self.assertUpdated(self.update())
        self.commit_local()
        command = self.command.read_text()
        r = self.update()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("The installed config is up to date (release v1.10.0).\n", r.stdout)
        self.assertUnchanged()
        self.assertEqual(self.command.read_text(), command)

    def test_the_marker_is_only_a_record(self):
        # The URL in the marker is never read (#20): update goes to the template repo.
        self.assertUpdated(self.update("--version", "v1.0.0"))
        write(self.config / ".template-version", "url=https://example.com/elsewhere.git\nversion=v1.0.0\n")
        self.commit_local()
        self.assertUpdated(self.update())
        self.assertEqual(self.local(".template-version"), self.marker("v1.10.0"))

    def test_without_any_release_nothing_changes(self):
        for tag in ["v1.0.0", "v1.10.0", "v1.2.0"]:
            git("tag", "-d", tag, cwd=self.template)
        r = self.update()
        self.assertFails(r, output_contains=["no release"])
        self.assertFalse(self.config.exists())

    def test_an_unreachable_template_repo_changes_nothing(self):
        self.gitconfig.write_text('[url "file://{}/missing"]\n\tinsteadOf = {}\n'.format(self.tmp, TEMPLATE_URL))
        r = self.update()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.config.exists())
        self.assertCommandUnchanged()


class VersionTest(UpdateTestCase):
    """`sandbox --version`."""

    def version(self):
        r = self.sandbox("--version", cwd=self.tmp, command=self.command)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_a_released_command_prints_its_release(self):
        write(self.command, with_version(SANDBOX.read_text(), "v1.2.0"), executable=True)
        self.assertEqual(self.version(), "sandbox v1.2.0\n")

    def test_a_command_installed_from_a_checkout_is_unreleased(self):
        self.assertUpdated(self.update_from())
        self.assertEqual(self.version(), "sandbox unreleased\n")

if __name__ == "__main__":
    unittest.main()
