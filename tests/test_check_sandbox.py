"""The sandbox check's in-sandbox part, .devcontainer/check-sandbox.py.

These run only inside the sandbox of this repo: anywhere else (CI, the host, a
git worktree of this repo) the check is meant to fail. They take the sandbox as
it is and provoke each failure that environment variables or git config can
reach, without touching the template config.
"""

import os
import subprocess
import unittest

from support import ROOT, environ_without_git

CHECK = ROOT / ".devcontainer" / "check-sandbox.py"

# The lines every sandbox prints, whatever local/ enables; the features it
# enables add their own lines.
CORE_OK = [
    "ok    in a user namespace (container root is not host root)",
    "ok    workspace is owned by and writable for vscode user",
    "ok    no host ~/.ssh",
    "ok    git config has no include/ssh/askpass settings",
    "ok    only workspace, .devcontainer and declared mounts are mounted",
    "ok    no forwarded auth env vars (SSH agent, askpass, IDE IPC, tokens)",
    "ok    no forwarded auth sockets in /tmp",
    "ok    .devcontainer is read-only",
]

AUTH_ENV = "no forwarded auth env vars (SSH agent, askpass, IDE IPC, tokens)"
GIT_SETTINGS = "git config has no include/ssh/askpass settings"
HELPERS_PREFIXES = ("git credential helpers are only the declared ones: ", "no git credential helpers")
CLAUDE_CONFIG_DIR = "CLAUDE_CONFIG_DIR is ~/.claude (features/claude)"


def _mount_points():
    with open("/proc/self/mountinfo") as f:
        return {line.split()[4] for line in f}


def in_this_repos_sandbox():
    """The sandbox mounts .devcontainer/ read-only over itself."""
    try:
        return (os.path.exists("/run/.containerenv") or os.path.exists("/.dockerenv")) and str(CHECK.parent) in _mount_points()
    except OSError:
        return False


@unittest.skipUnless(in_this_repos_sandbox(),
                     "runs only inside this repo's sandbox ({}/ isn't mounted here)".format(CHECK.parent))
class SandboxCheckTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # What this sandbox prints as it is: the expected lines of every test.
        cls.all_ok = cls.run_check().stdout.splitlines()
        cls.helpers = next((line[len("ok    "):] for line in cls.all_ok
                            if line[len("ok    "):].startswith(HELPERS_PREFIXES)), None)

    @staticmethod
    def run_check(env=None, unset=(), git_config=()):
        """Run the check from the workspace, as the sandbox command does, with
        extra env vars and git config entries (through GIT_CONFIG_COUNT)."""
        full = {k: v for k, v in environ_without_git().items() if k not in unset}
        full.update(env or {})
        if git_config:
            full["GIT_CONFIG_COUNT"] = str(len(git_config))
            for i, (key, value) in enumerate(git_config):
                full["GIT_CONFIG_KEY_{}".format(i)] = key
                full["GIT_CONFIG_VALUE_{}".format(i)] = value
        return subprocess.run(["python3", ".devcontainer/check-sandbox.py"], cwd=str(ROOT), env=full,
                              capture_output=True, text=True, timeout=60)

    def assertOnlyFails(self, result, *descriptions):
        """Exactly <descriptions> fail; every other line stays ok."""
        expected = []
        for line in self.all_ok:
            desc = line[len("ok    "):]
            expected.append("FAIL  " + desc if desc in descriptions else line)
        self.assertTrue(set(descriptions) <= {line[len("ok    "):] for line in self.all_ok}, descriptions)
        self.assertEqual(result.stdout.splitlines(), expected)
        self.assertEqual(result.returncode, 1)

    def require_helpers(self, *names):
        if self.helpers != HELPERS_PREFIXES[0] + ", ".join(names):
            self.skipTest("local/ doesn't allow exactly the credential helpers " + ", ".join(names))

    def require_line(self, description):
        if "ok    " + description not in self.all_ok:
            self.skipTest("local/ doesn't enable the check: " + description)

    def test_every_line_is_ok_as_is(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual([line for line in r.stdout.splitlines() if not line.startswith("ok    ")], [])
        self.assertTrue(set(CORE_OK) <= set(r.stdout.splitlines()), r.stdout)
        self.assertIsNotNone(self.helpers, r.stdout)

    def test_the_result_doesnt_depend_on_the_working_directory(self):
        r = subprocess.run(["python3", str(CHECK)], cwd="/", capture_output=True, text=True, timeout=60,
                           env=environ_without_git())
        self.assertEqual(r.stdout.splitlines(), self.all_ok)
        self.assertEqual(r.returncode, 0)

    def test_each_forwarded_auth_env_var_fails(self):
        for var in ["SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS", "VSCODE_GIT_IPC_HANDLE",
                    "VSCODE_GIT_ASKPASS_NODE", "VSCODE_GIT_ASKPASS_MAIN",
                    "REMOTE_CONTAINERS_IPC", "REMOTE_CONTAINERS_SOCKETS",
                    "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
                    "GITLAB_TOKEN", "GL_TOKEN", "GITLAB_ACCESS_TOKEN", "OAUTH_TOKEN"]:
            with self.subTest(var=var):
                self.assertOnlyFails(self.run_check(env={var: "/tmp/forwarded"}), AUTH_ENV)

    def test_an_empty_auth_env_var_is_ok(self):
        r = self.run_check(env={"SSH_AUTH_SOCK": "", "GH_TOKEN": ""})
        self.assertEqual(r.stdout.splitlines(), self.all_ok)

    def test_each_host_git_setting_fails(self):
        for key in ["include.path", "includeIf.gitdir:/.path", "core.sshCommand", "core.askPass",
                    "core.sshcommand", "INCLUDE.path"]:
            with self.subTest(key=key):
                # The value must not point at a file that exists, or git reads it.
                self.assertOnlyFails(self.run_check(git_config=[(key, "/nonexistent/x")]), GIT_SETTINGS)

    def test_other_git_settings_are_ok(self):
        r = self.run_check(git_config=[("core.editor", "vi"), ("user.name", "Someone"),
                                       ("alias.include", "log")])
        self.assertEqual(r.stdout.splitlines(), self.all_ok)

    def test_the_tracker_credential_helpers_are_ok(self):
        self.require_helpers("gh", "glab")
        r = self.run_check(git_config=[("credential.helper", ""),
                                       ("credential.helper", "!gh auth git-credential"),
                                       ("credential.https://gitlab.com.helper", "!glab auth git-credential")])
        self.assertEqual(r.stdout.splitlines(), self.all_ok)

    def test_a_tracker_helper_by_its_full_path_is_ok(self):
        self.require_helpers("gh", "glab")
        found = [p for p in (os.path.join(d, "gh") for d in os.environ["PATH"].split(os.pathsep))
                 if os.access(p, os.X_OK)]
        if not found:
            self.skipTest("gh isn't installed")
        r = self.run_check(git_config=[("credential.helper", "!{} auth git-credential".format(found[0]))])
        self.assertEqual(r.stdout.splitlines(), self.all_ok)

    def test_any_other_credential_helper_fails(self):
        for key, value in [("credential.helper", "store"),
                           ("credential.helper", "!gh auth git-credential --extra"),
                           ("credential.helper", "!gh auth git-credential\n!evil"),
                           ("credential.https://example.com.helper", "cache"),
                           ("credential.helper", "gh")]:
            with self.subTest(key=key, value=value):
                self.assertOnlyFails(self.run_check(git_config=[(key, value)]), self.helpers)

    def test_a_bad_helper_after_a_good_one_fails(self):
        self.require_helpers("gh", "glab")
        r = self.run_check(git_config=[("credential.helper", "!gh auth git-credential"),
                                       ("credential.helper", "store")])
        self.assertOnlyFails(r, self.helpers)

    def test_git_config_that_cant_be_read_fails(self):
        # A count without the entries makes every git config call fail.
        r = self.run_check(env={"GIT_CONFIG_COUNT": "1"})
        self.assertOnlyFails(r, GIT_SETTINGS, self.helpers)

    def test_a_missing_or_wrong_CLAUDE_CONFIG_DIR_fails(self):
        self.require_line(CLAUDE_CONFIG_DIR)
        self.assertOnlyFails(self.run_check(unset=["CLAUDE_CONFIG_DIR"]), CLAUDE_CONFIG_DIR)
        self.assertOnlyFails(self.run_check(env={"CLAUDE_CONFIG_DIR": "/tmp/claude"}), CLAUDE_CONFIG_DIR)

    def test_several_failures_are_all_reported(self):
        r = self.run_check(env={"GH_TOKEN": "x"},
                           git_config=[("core.sshCommand", "ssh"), ("credential.helper", "store")])
        self.assertOnlyFails(r, AUTH_ENV, GIT_SETTINGS, self.helpers)


if __name__ == "__main__":
    unittest.main()
