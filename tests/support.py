"""Shared fixtures for the black-box tests of the sandbox command.

The sandbox command runs as a subprocess through its shebang, the way a user
runs it, with the fake podman and devcontainer from tests/fakes first on PATH.
CI sets SANDBOX_PYTHON to the oldest Python the sandbox command supports
(ADR 0002); the tests then start the sandbox command with that Python.
Every test gets its own HOME, so the developer's git config never leaks in.
No child process inherits GIT_* variables: git exports GIT_DIR and friends to
the commands it runs (`git rebase --exec`, hooks), and a fixture's git would
then write into that repo.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SANDBOX = ROOT / "bin" / "sandbox"
FAKES = ROOT / "tests" / "fakes"
SANDBOX_PYTHON = os.environ.get("SANDBOX_PYTHON")

# Environment variables that would let the caller's setup change what the
# sandbox command or git sees.
_DROPPED_PREFIXES = ("GIT_", "FAKE_")
_DROPPED = {"SANDBOX_TEST", "SANDBOX_PYTHON", "XDG_CONFIG_HOME"}


def environ_without_git():
    """os.environ without the GIT_* variables, for any child process."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def sandbox_command(python=None, command=SANDBOX):
    """The command that starts the sandbox command at <command>: through
    <python>, else SANDBOX_PYTHON, else its shebang."""
    python = python or SANDBOX_PYTHON
    return ([python] if python else []) + [str(command)]


def in_container():
    return os.path.exists("/run/.containerenv") or os.path.exists("/.dockerenv")


def git(*args, cwd=None, check=True):
    """Run git as a fixture would, with a fixed identity for commits."""
    return subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", *args],
        cwd=cwd, check=check, capture_output=True, text=True, env=environ_without_git(),
    )


def write(path, text, executable=False):
    """Write a fixture file with a fixed mode (0o755 or 0o644), independent
    of the caller's umask."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755 if executable else 0o644)


def is_executable(path):
    return os.access(str(path), os.X_OK)


class SandboxTestCase(unittest.TestCase):
    """A temporary HOME, the fakes on PATH, and helpers to run the sandbox command."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._cleanup_tmp)
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.log = self.tmp / "calls.log"
        self.log.touch()
        self.gitconfig = self.home / ".gitconfig"
        self.gitconfig.write_text("[init]\n\tdefaultBranch = main\n")
        env = {k: v for k, v in os.environ.items()
               if k not in _DROPPED and not k.startswith(_DROPPED_PREFIXES)}
        env.update(
            HOME=str(self.home),
            GIT_CONFIG_NOSYSTEM="1",
            PATH="{}:{}".format(FAKES, os.environ["PATH"]),
            FAKE_STATE=str(self.state),
            FAKE_LOG=str(self.log),
            # Skips the sandbox command's "not inside a container" guard.
            SANDBOX_TEST="1",
        )
        self.env = env

    def _cleanup_tmp(self):
        # Let the cleanup remove what the tests made unreadable.
        for dirpath, dirnames, _ in os.walk(str(self.tmp)):
            for d in dirnames:
                p = os.path.join(dirpath, d)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        self._tmp.cleanup()

    def make_repo(self, name="repo", config='{}\n', identity=("Test", "test@example.com")):
        """A git repo with .devcontainer/devcontainer.json (unless config is None)."""
        repo = self.tmp / name
        repo.mkdir()
        git("init", "-q", cwd=repo)
        if identity:
            git("config", "user.name", identity[0], cwd=repo)
            git("config", "user.email", identity[1], cwd=repo)
        if config is not None:
            write(repo / ".devcontainer" / "devcontainer.json", config)
        return repo

    def sandbox(self, *args, cwd, env=None, input="", timeout=30, python=None, command=SANDBOX):
        """Run the sandbox command at <command> (with <python>, if given);
        returns the CompletedProcess."""
        full_env = dict(self.env)
        full_env.update(env or {})
        return subprocess.run(
            sandbox_command(python, command) + list(args), cwd=str(cwd), env=full_env, input=input,
            capture_output=True, text=True, timeout=timeout,
        )

    def path_without(self, *names):
        """A PATH (one directory) with every command on the test's PATH,
        fakes included, except <names>."""
        d = Path(tempfile.mkdtemp(dir=str(self.tmp), prefix="path."))
        for entry in self.env["PATH"].split(os.pathsep):
            if not entry or not os.path.isdir(entry):
                continue
            for n in sorted(os.listdir(entry)):
                target = os.path.join(entry, n)
                if n in names or (d / n).exists() or (d / n).is_symlink():
                    continue
                if os.path.isfile(target) and os.access(target, os.X_OK):
                    (d / n).symlink_to(target)
        return str(d)

    def calls(self, tool):
        """The logged calls to a fake, as argument lists."""
        out = []
        for line in self.log.read_text().splitlines():
            parts = line.split("\x1f")
            if parts[0] == tool:
                out.append(parts[1:])
        return out

    def add_container(self, workspace, cid="c0ffee", status="running"):
        with open(str(self.state / "containers"), "a") as f:
            f.write("{} {} {}\n".format(cid, workspace, status))

    def remove_containers(self):
        (self.state / "containers").write_text("")

    def assertFails(self, result, output_contains):
        """A non-zero exit whose stderr contains each string in <output_contains>."""
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        for part in output_contains:
            self.assertIn(part, result.stderr)
