"""`sandbox help`: the terminal summary and the command reference
(`sandbox help --full`), both made from the one table of commands in the sandbox
command."""

import re
import unittest

from support import ROOT, SandboxTestCase

COMMANDS = ["sandbox", "sandbox up", "sandbox exec <cmd...>", "sandbox down", "sandbox rebuild",
            "sandbox verify", "sandbox claude [<args>]", "sandbox agy [<args>]",
            "sandbox update [--version vX.Y.Z | --from <checkout>]",
            "sandbox forward <port> [<host-port>]",
            "sandbox feature-list", "sandbox feature-enable <name...> [--yes]",
            "sandbox feature-disable <name...>", "sandbox check-config <dir>",
            "sandbox --version", "sandbox help [--full]"]


class HelpTest(SandboxTestCase):

    def run_help(self, *args):
        """Outside any git repo: help needs neither a repo nor the devcontainers CLI."""
        r = self.sandbox(*args, cwd=self.tmp, env={"PATH": self.path_without("devcontainer")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        return r.stdout

    def test_every_help_flag_prints_the_same_summary(self):
        outputs = {flag: self.run_help(flag) for flag in ["help", "-h", "--help"]}
        self.assertEqual(len(set(outputs.values())), 1, outputs)

    def test_the_summary_lists_every_command_and_points_to_the_reference(self):
        out = self.run_help("help")
        self.assertTrue(out.startswith("Sandbox command: "), out)
        self.assertIn("usage: sandbox [--engine podman|docker] [<command>] [<args>]\n", out)
        self.assertIn("  --engine podman|docker", out)
        for usage in COMMANDS:
            with self.subTest(usage=usage):
                self.assertIn("\n  " + usage + "\n", out)
        self.assertTrue(out.endswith("\nDetails: sandbox help --full\n"), out)

    def test_the_summary_fits_a_terminal(self):
        for line in self.run_help("help").splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_the_reference_has_a_section_per_command(self):
        md = self.run_help("help", "--full")
        self.assertTrue(md.startswith("# Command reference\n"), md)
        self.assertIn("\n## `--engine podman|docker`\n", md)
        for usage in COMMANDS:
            with self.subTest(usage=usage):
                self.assertIn("\n## `{}`\n".format(usage), md)

    def test_the_reference_links_to_how_to_guides_that_exist(self):
        guides = re.findall(r"^How-to: .*\((docs/how-to/[\w-]+\.md)\)\.$", self.run_help("help", "--full"), re.M)
        self.assertTrue(guides)
        for guide in guides:
            with self.subTest(guide=guide):
                self.assertTrue((ROOT / guide).is_file())

    def test_an_unknown_help_option_is_refused(self):
        r = self.sandbox("help", "--html", cwd=self.tmp)
        self.assertFails(r, output_contains=["usage: sandbox help"])


if __name__ == "__main__":
    unittest.main()
