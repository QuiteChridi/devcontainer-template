"""`sandbox feature-list`, `sandbox feature-enable` and `sandbox feature-disable`:
the optional features of the installed config, toggled from the host."""

import json
import os
import pty
import subprocess
import unittest

from support import SandboxTestCase, sandbox_command, write

WARNING = "\u26a0"


class FeatureTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.config = self.repo / ".devcontainer"
        write(self.config / "check-sandbox.py", "# the in-sandbox check\n")

    def path(self):
        return self.config / "local" / "devcontainer-feature.json"

    def feature(self, name, depends_on=(), description=None, warning=None):
        """An optional feature in .devcontainer/features/<name>."""
        metadata = {"id": name, "version": "1.0.0"}
        if description is not None:
            metadata["description"] = description
        if depends_on:
            metadata["dependsOn"] = {"./features/" + dep: {} for dep in depends_on}
        write(self.config / "features" / name / "devcontainer-feature.json", json.dumps(metadata))
        if warning is not None:
            write(self.config / "features" / name / "sandbox-check.json", json.dumps({"warning": warning}))

    def local(self, depends_on=(), **extra):
        """The local/ Feature, enabled with `depends_on`, written the way
        `sandbox update` writes it. A ref that starts with "./" is used as
        written, so a test can point at a local Feature."""
        metadata = {"id": "local", "version": "1.0.0"}  # type: dict
        metadata.update(extra)
        metadata["dependsOn"] = {(ref if ref.startswith("./") else "./features/" + ref): {}
                                 for ref in depends_on}
        write(self.path(), json.dumps(metadata, indent=4) + "\n")

    def local_feature(self, name, depends_on=()):
        """This repo's own Feature in .devcontainer/local/<name>."""
        metadata = {"id": name, "version": "1.0.0"}  # type: dict
        if depends_on:
            metadata["dependsOn"] = {"./features/" + dep: {} for dep in depends_on}
        write(self.config / "local" / name / "devcontainer-feature.json", json.dumps(metadata))

    def run_feature(self, *args, input="", env=None):
        """A feature command, without the devcontainers CLI: it only reads and
        writes the installed config."""
        full_env = {"PATH": self.path_without("devcontainer")}
        full_env.update(env or {})
        return self.sandbox(*args, cwd=self.repo, input=input, env=full_env)

    def run_on_a_terminal(self, *args, answer="n\n"):
        """A feature command whose stdin is a terminal, so it prompts."""
        master, slave = pty.openpty()
        try:
            proc = subprocess.Popen(sandbox_command() + list(args), cwd=str(self.repo),
                                    env=self.env, stdin=slave, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            os.close(slave)
            os.write(master, answer.encode())
            stdout, stderr = proc.communicate(timeout=30)
            return proc.returncode, stdout, stderr
        finally:
            os.close(master)


class FeatureListTest(FeatureTestCase):

    def test_it_shows_every_optional_feature_with_state_warning_and_description(self):
        self.feature("claude", description="Claude Code.")
        self.feature("github", description="The GitHub CLI.", warning="Shares the gh login.")
        self.feature("github-axi", depends_on=["github", "claude"], description="gh-axi.")
        self.feature("uv-python", description="Python with uv.")
        self.local(["github-axi", "uv-python"])
        r = self.run_feature("feature-list")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "claude: on (via github-axi) - Claude Code.",
            "github: on (via github-axi) {} - The GitHub CLI.".format(WARNING),
            "github-axi: on - gh-axi.",
            "uv-python: on - Python with uv.",
        ])

    def test_a_feature_enabled_directly_is_on_without_the_requiring_feature(self):
        self.feature("python", description="Python.")
        self.local(["python"])
        r = self.run_feature("feature-list")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "python: on - Python.\n")

    def test_it_lists_features_nothing_enables_as_off(self):
        self.feature("python", description="Python.")
        self.local()
        r = self.run_feature("feature-list")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "python: off - Python.\n")

    def test_it_needs_no_terminal_and_takes_no_argument(self):
        self.feature("python", description="Python.")
        self.local()
        r = self.run_feature("feature-list", "python")
        self.assertFails(r, output_contains=["usage: sandbox feature-list"])

    def test_without_local_it_points_to_sandbox_update(self):
        r = self.run_feature("feature-list")
        self.assertFails(r, output_contains=["has no .devcontainer/local/", "sandbox update"])


class FeatureEnableTest(FeatureTestCase):

    def test_it_enables_every_name_in_one_write(self):
        self.feature("github", description="The GitHub CLI.")
        self.feature("gitlab", description="The GitLab CLI.")
        self.local()
        r = self.run_feature("feature-enable", "github", "gitlab")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("github: enabled", r.stdout)
        self.assertIn("gitlab: enabled", r.stdout)
        self.assertIn("Run 'sandbox rebuild' to apply the change.", r.stdout)
        metadata = json.loads(self.path().read_text())
        self.assertEqual(metadata["dependsOn"], {"./features/github": {}, "./features/gitlab": {}})

    def test_it_keeps_every_other_key_and_entry_in_order(self):
        self.feature("github", description="The GitHub CLI.")
        self.local(["node"], containerEnv={"EDITOR": "vim"})
        # A registry Feature, which feature-enable neither manages nor touches.
        metadata = json.loads(self.path().read_text())
        metadata["dependsOn"] = {"ghcr.io/devcontainers/features/node:1": {},
                                 "./features/keep": {}}
        self.feature("keep", description="Kept.")
        write(self.path(), json.dumps(metadata, indent=4) + "\n")
        r = self.run_feature("feature-enable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.path().read_text()
        self.assertTrue(text.startswith('{\n    "id": "local",\n    "version": "1.0.0",\n'), text)
        metadata = json.loads(text)
        self.assertEqual(list(metadata), ["id", "version", "containerEnv", "dependsOn"])
        self.assertEqual(metadata["containerEnv"], {"EDITOR": "vim"})
        self.assertEqual(list(metadata["dependsOn"]), [
            "ghcr.io/devcontainers/features/node:1", "./features/keep", "./features/github"])

    def test_an_enabled_name_is_reported_and_skipped(self):
        self.feature("github", description="The GitHub CLI.")
        self.local(["github"])
        before = self.path().read_text()
        r = self.run_feature("feature-enable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "github: already enabled\n")
        self.assertEqual(self.path().read_text(), before)

    def test_a_name_a_local_feature_enables_is_reported_and_skipped(self):
        self.feature("github", description="The GitHub CLI.")
        self.local_feature("tools", depends_on=["github"])
        self.local(["./local/tools"])
        before = self.path().read_text()
        r = self.run_feature("feature-enable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "github: already enabled (via tools)\n")
        self.assertEqual(self.path().read_text(), before)

    def test_an_unknown_name_refuses_and_lists_the_valid_ones(self):
        self.feature("github", description="The GitHub CLI.")
        self.feature("gitlab", description="The GitLab CLI.")
        self.local()
        before = self.path().read_text()
        r = self.run_feature("feature-enable", "github", "nope")
        self.assertFails(r, output_contains=["unknown optional feature: nope",
                                             "Valid names: github, gitlab"])
        self.assertEqual(self.path().read_text(), before)

    def test_no_name_is_a_usage_error_that_points_to_the_list(self):
        self.feature("github")
        self.local()
        r = self.run_feature("feature-enable")
        self.assertFails(r, output_contains=["usage: sandbox feature-enable <name...>",
                                             "sandbox feature-list"])

    def test_a_new_features_dependencies_warn_too(self):
        self.feature("github", warning="Shares the gh login.")
        self.feature("claude", warning="Claude runs with your account.")
        self.feature("github-axi", depends_on=["github", "claude"])
        self.local()
        before = self.path().read_text()
        r = self.run_feature("feature-enable", "github-axi")
        self.assertFails(r, output_contains=["Shares the gh login.",
                                             "Claude runs with your account.",
                                             "no terminal to ask on", "--yes"])
        self.assertEqual(self.path().read_text(), before)

    def test_without_a_terminal_a_warning_needs_yes(self):
        self.feature("github", warning="Shares the gh login.")
        self.local()
        r = self.run_feature("feature-enable", "github", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[WARNING] Shares the gh login.", r.stderr)
        self.assertEqual(json.loads(self.path().read_text())["dependsOn"],
                         {"./features/github": {}})

    def test_a_feature_without_a_warning_needs_no_prompt(self):
        self.feature("uv-python", description="Python with uv.")
        self.local()
        r = self.run_feature("feature-enable", "uv-python")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("[WARNING]", r.stderr)
        self.assertEqual(json.loads(self.path().read_text())["dependsOn"],
                         {"./features/uv-python": {}})

    def test_the_prompt_shows_every_warning_and_n_leaves_the_file_alone(self):
        self.feature("github", warning="Shares the gh login.")
        self.feature("gitlab", warning="Shares the glab login.")
        self.local()
        before = self.path().read_text()
        rc, stdout, stderr = self.run_on_a_terminal("feature-enable", "github", "gitlab", answer="n\n")
        self.assertEqual(rc, 0, stderr)
        for warning in ("Shares the gh login.", "Shares the glab login."):
            self.assertIn("[WARNING] " + warning, stderr)
        self.assertIn("[y/N]", stderr)
        self.assertIn("Nothing changed.", stdout)
        self.assertEqual(self.path().read_text(), before)

    def test_the_prompt_writes_the_file_on_yes(self):
        self.feature("github", warning="Shares the gh login.")
        self.local()
        rc, _stdout, stderr = self.run_on_a_terminal("feature-enable", "github", answer="y\n")
        self.assertEqual(rc, 0, stderr)
        self.assertEqual(json.loads(self.path().read_text())["dependsOn"],
                         {"./features/github": {}})

    def test_a_malformed_feature_metadata_is_refused_by_name(self):
        self.feature("github")
        write(self.config / "features" / "github" / "devcontainer-feature.json", "[")
        self.local()
        before = self.path().read_text()
        r = self.run_feature("feature-enable", "github")
        self.assertFails(r, output_contains=[".devcontainer/features/github/devcontainer-feature.json"])
        self.assertEqual(self.path().read_text(), before)


class FeatureDisableTest(FeatureTestCase):

    def test_it_removes_the_entries_and_hints_at_the_requirer(self):
        self.feature("github", description="The GitHub CLI.")
        self.feature("github-axi", depends_on=["github"], description="gh-axi.")
        self.local(["github", "github-axi"])
        r = self.run_feature("feature-disable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("github: disabled", r.stdout)
        self.assertIn("github stays enabled: required by github-axi. "
                      "To turn it off: sandbox feature-disable github-axi github", r.stdout)
        self.assertEqual(json.loads(self.path().read_text())["dependsOn"],
                         {"./features/github-axi": {}})

    def test_disabling_the_requirer_too_prints_no_hint(self):
        self.feature("github", description="The GitHub CLI.")
        self.feature("github-axi", depends_on=["github"], description="gh-axi.")
        self.local(["github", "github-axi"])
        r = self.run_feature("feature-disable", "github", "github-axi")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stays enabled", r.stdout)
        self.assertEqual(json.loads(self.path().read_text())["dependsOn"], {})

    def test_a_disabled_name_is_reported_and_skipped(self):
        self.feature("github", description="The GitHub CLI.")
        self.local()
        before = self.path().read_text()
        r = self.run_feature("feature-disable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "github: already disabled\n")
        self.assertEqual(self.path().read_text(), before)

    def test_an_unknown_name_refuses_and_leaves_the_file_alone(self):
        self.feature("github", description="The GitHub CLI.")
        self.local(["github"])
        before = self.path().read_text()
        r = self.run_feature("feature-disable", "github", "nope")
        self.assertFails(r, output_contains=["unknown optional feature: nope",
                                             "Valid names: github"])
        self.assertEqual(self.path().read_text(), before)

    def test_it_needs_no_terminal_even_for_a_warning(self):
        self.feature("github", warning="Shares the gh login.")
        self.local(["github"])
        r = self.run_feature("feature-disable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("[y/N]", r.stderr)
        self.assertEqual(json.loads(self.path().read_text())["dependsOn"], {})

    def test_a_local_feature_requirer_is_named_with_its_file_not_a_command(self):
        self.feature("github", description="The GitHub CLI.")
        self.local_feature("tools", depends_on=["github"])
        self.local(["github", "./local/tools"])
        r = self.run_feature("feature-disable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("github: disabled", r.stdout)
        self.assertIn("github stays enabled: required by tools, a local Feature. "
                      "To turn it off: remove the dependency from "
                      ".devcontainer/local/tools/devcontainer-feature.json", r.stdout)
        self.assertNotIn("sandbox feature-disable tools", r.stdout)
        self.assertEqual(json.loads(self.path().read_text())["dependsOn"],
                         {"./local/tools": {}})

    def test_a_name_only_a_local_feature_lists_is_reported_and_skipped(self):
        self.feature("github", description="The GitHub CLI.")
        self.local_feature("tools", depends_on=["github"])
        self.local(["./local/tools"])
        before = self.path().read_text()
        r = self.run_feature("feature-disable", "github")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "github: enabled (via tools); the dependency is in "
                                   ".devcontainer/local/tools/devcontainer-feature.json\n")
        self.assertEqual(self.path().read_text(), before)


if __name__ == "__main__":
    unittest.main()
