"""The sandbox command's guards and the subcommands that start the sandbox:
`sandbox`, `rebuild`, `verify`, `claude` and `agy`, plus unknown commands
and the choice of container engine. `help` is in test_help.py."""

import json
import os
import pty
import shutil
import subprocess
import unittest

from support import ROOT, SandboxTestCase, git, in_container, sandbox_command, write

CHECK = ["python3", ".devcontainer/check-sandbox.py"]
CHECK_FAILED = "THE SANDBOX CHECK FAILED"
NO_IDENTITY = "user.name or user.email isn't set"


class CommandTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.ws = str(self.repo.resolve())
        self.engine = "podman"

    @property
    def flags(self):
        return ["--docker-path", self.engine, "--workspace-folder", self.ws]

    @property
    def up_flags(self):
        """Podman builds without BuildKit (buildah#6503)."""
        return self.flags + (["--buildkit", "never"] if self.engine == "podman" else [])

    def make_repo(self, name="repo", config='{}\n', **kwargs):
        """A repo whose template config (if any) has the in-sandbox check."""
        repo = super().make_repo(name, config, **kwargs)
        if config is not None:
            write(repo / ".devcontainer" / "check-sandbox.py", "# the in-sandbox check\n")
        return repo

    def run_sandbox(self, *args, **kwargs):
        kwargs.setdefault("cwd", self.repo)
        return self.sandbox(*args, **kwargs)

    def devcontainer_calls(self):
        return self.calls("devcontainer")

    def stderr_on_a_terminal(self, *args, env=None):
        """Run the sandbox command with stderr on a pseudo-terminal; returns
        what it wrote there."""
        main, terminal = pty.openpty()
        try:
            subprocess.run(sandbox_command() + list(args), cwd=str(self.repo), env=dict(self.env, **(env or {})),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=terminal, timeout=30)
        finally:
            os.close(terminal)
        data = b""
        while True:
            try:
                chunk = os.read(main, 4096)
            except OSError:  # EIO: the terminal's other end is closed.
                break
            if not chunk:
                break
            data += chunk
        os.close(main)
        return data.decode().replace("\r\n", "\n")

    def exec_commands(self):
        """The commands run through `devcontainer exec`, flags stripped."""
        out = []
        for call in self.devcontainer_calls():
            if call[0] != "exec":
                continue
            args = call[1:]
            self.assertEqual(args[:4], self.flags)
            args = args[4:]
            while args and args[0] == "--remote-env":
                args = args[2:]
            out.append(args)
        return out

    def remote_env(self, command):
        """The --remote-env values of the `devcontainer exec` that ran <command>."""
        for call in self.devcontainer_calls():
            if call[0] == "exec" and call[-len(command):] == command:
                args = call[5:]
                return [args[i + 1] for i in range(len(args)) if args[i] == "--remote-env"]
        self.fail("{} wasn't run in the sandbox: {}".format(command, self.devcontainer_calls()))


class GuardTest(CommandTestCase):

    @unittest.skipUnless(in_container(), "needs to run inside a container")
    def test_refuses_to_run_inside_a_container(self):
        env = dict(self.env)
        del env["SANDBOX_TEST"]
        self.env = env
        for args in [(), ("verify",), ("claude",), ("update",), ("forward", "4387"), ("rebuild",)]:
            with self.subTest(args=args):
                r = self.run_sandbox(*args)
                self.assertFails(r, output_contains=["on the host"])
        self.assertEqual(self.calls("devcontainer") + self.calls("podman"), [])

    def test_refuses_outside_a_git_repo(self):
        outside = self.tmp / "plain"
        outside.mkdir()
        self.assertFails(self.run_sandbox(cwd=outside), output_contains=["not inside a git repo"])

    def test_refuses_without_the_devcontainers_cli(self):
        path = self.path_without("devcontainer")
        # update needs only git.
        for args in [(), ("verify",), ("claude",), ("rebuild",)]:
            with self.subTest(args=args):
                r = self.run_sandbox(*args, env={"PATH": path})
                self.assertFails(r, output_contains=["devcontainers CLI isn't installed",
                                                    "npm install -g @devcontainers/cli"])

    def test_refuses_without_a_template_config(self):
        bare = self.make_repo("bare", config=None)
        for args in [(), ("verify",), ("claude",), ("rebuild",)]:
            with self.subTest(args=args):
                r = self.run_sandbox(*args, cwd=bare)
                self.assertFails(r, output_contains=[".devcontainer/devcontainer.json", str(bare.resolve())])
        self.assertEqual(self.calls("devcontainer"), [])

    def test_works_from_a_subdirectory_of_the_repo(self):
        sub = self.repo / "src" / "deep"
        sub.mkdir(parents=True)
        r = self.run_sandbox("verify", cwd=sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.up_flags)

    def test_an_unknown_command_is_refused_with_a_pointer_to_help(self):
        r = self.run_sandbox("frobnicate")
        self.assertFails(r, output_contains=["frobnicate", "sandbox help"])


class ShellTest(CommandTestCase):
    """`sandbox` with no arguments: start the sandbox, then open zsh."""

    def test_a_new_container_gets_the_sandbox_check_then_zsh(self):
        r = self.run_sandbox()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.up_flags)
        self.assertEqual(self.exec_commands(), [CHECK, ["zsh"]])
        self.assertIn("ok    in-sandbox check\nok    no published ports (host side)\n", r.stdout)
        self.assertTrue(r.stdout.endswith("fake devcontainer: ran zsh\n"), r.stdout)

    def test_an_existing_container_opens_zsh_without_the_check(self):
        self.add_container(self.ws)
        r = self.run_sandbox()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [["zsh"]])

    def test_a_stopped_container_is_started_without_the_check(self):
        self.add_container(self.ws, status="stopped")
        r = self.run_sandbox()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.up_flags)
        self.assertEqual(self.exec_commands(), [["zsh"]])

    def test_another_repos_container_doesnt_count(self):
        self.add_container("/somewhere/else", cid="beef")
        self.run_sandbox()
        self.assertEqual(self.exec_commands(), [CHECK, ["zsh"]])

    def test_a_failed_check_warns_and_opens_zsh_after_enter(self):
        r = self.run_sandbox(env={"FAKE_CHECK_RC": "1", "FAKE_CHECK_OUTPUT": "FAIL  in-sandbox check"},
                             input="\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(CHECK_FAILED, r.stderr)
        self.assertIn("FAIL  in-sandbox check", r.stdout)
        self.assertEqual(self.exec_commands(), [CHECK, ["zsh"]])

    def test_a_published_port_fails_the_check_of_a_new_container(self):
        r = self.run_sandbox(env={"FAKE_PORTS": "8080/tcp -> 0.0.0.0:8080"}, input="\n")
        self.assertIn(CHECK_FAILED, r.stderr)
        self.assertIn("FAIL  no published ports (host side)\n"
                      "      published port: 8080/tcp -> 0.0.0.0:8080\n", r.stdout)

    def test_a_failed_up_stops_before_the_shell(self):
        r = self.run_sandbox(env={"FAKE_UP_RC": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.exec_commands(), [])

    def test_passes_the_repos_git_identity(self):
        self.run_sandbox()
        self.assertEqual(self.remote_env(["zsh"]), [
            "GIT_AUTHOR_NAME=Test", "GIT_COMMITTER_NAME=Test",
            "GIT_AUTHOR_EMAIL=test@example.com", "GIT_COMMITTER_EMAIL=test@example.com",
        ])

    def test_the_repo_identity_wins_over_the_global_one(self):
        with open(str(self.gitconfig), "a") as f:
            f.write("[user]\n\tname = Global\n\temail = global@example.com\n")
        self.run_sandbox()
        self.assertIn("GIT_AUTHOR_NAME=Test", self.remote_env(["zsh"]))

    def test_an_includeIf_identity_counts(self):
        other = self.make_repo("other", identity=None)
        (self.home / "work.gitconfig").write_text("[user]\n\tname = Work Name\n\temail = work@example.com\n")
        with open(str(self.gitconfig), "a") as f:
            f.write('[includeIf "gitdir:{}/"]\n\tpath = {}\n'.format(other.resolve(), self.home / "work.gitconfig"))
        self.run_sandbox(cwd=other)
        self.assertEqual(self.remote_env(["zsh"]), [
            "GIT_AUTHOR_NAME=Work Name", "GIT_COMMITTER_NAME=Work Name",
            "GIT_AUTHOR_EMAIL=work@example.com", "GIT_COMMITTER_EMAIL=work@example.com",
        ])

    def test_a_missing_identity_warns_and_passes_none(self):
        for name, only_name in [("none", False), ("noemail", True)]:
            with self.subTest(only_name=only_name):
                repo = self.make_repo(name, identity=None)
                if only_name:
                    git("config", "user.name", "Only Name", cwd=repo)
                r = self.run_sandbox(cwd=repo)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(NO_IDENTITY, r.stderr)
                ws = str(repo.resolve())
                last = self.devcontainer_calls()[-1]
                self.assertEqual(last, ["exec", "--docker-path", "podman", "--workspace-folder", ws, "zsh"])


class RebuildTest(CommandTestCase):

    def test_recreates_the_container_checks_it_and_opens_zsh(self):
        self.add_container(self.ws, cid="old")
        r = self.run_sandbox("rebuild")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.up_flags + ["--remove-existing-container"])
        self.assertEqual(self.exec_commands(), [CHECK, ["zsh"]])
        self.assertIn("ok    no published ports (host side)", r.stdout)
        self.assertIn("GIT_AUTHOR_NAME=Test", self.remote_env(["zsh"]))

    def test_a_failed_check_warns_and_opens_zsh_after_enter(self):
        r = self.run_sandbox("rebuild", env={"FAKE_CHECK_RC": "1"}, input="\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(CHECK_FAILED, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK, ["zsh"]])


class VerifyTest(CommandTestCase):

    def test_starts_the_sandbox_and_runs_both_parts_of_the_check(self):
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.up_flags)
        self.assertEqual(self.exec_commands(), [CHECK])
        self.assertEqual(r.stdout, "fake devcontainer: created c0ffee\n"
                                   "ok    in-sandbox check\n"
                                   "ok    no published ports (host side)\n")

    def test_checks_an_existing_container_too(self):
        self.add_container(self.ws)
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])

    def test_a_failing_in_sandbox_part_fails_but_the_host_side_part_still_runs(self):
        r = self.run_sandbox("verify", env={"FAKE_CHECK_RC": "1", "FAKE_CHECK_OUTPUT": "FAIL  something"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL  something\nok    no published ports (host side)\n", r.stdout)

    def test_a_port_published_on_127_0_0_1_fails_and_is_named(self):
        self.assert_ports_fail(["8080/tcp -> 127.0.0.1:8080"])

    def test_a_port_published_on_0_0_0_0_fails_and_is_named(self):
        self.assert_ports_fail(["4387/tcp -> 0.0.0.0:4387"])

    def test_a_port_published_on_ipv6_any_fails_and_is_named(self):
        self.assert_ports_fail(["4387/tcp -> [::]:4387"])

    def test_several_published_ports_are_all_named(self):
        self.assert_ports_fail(["80/tcp -> 0.0.0.0:8000", "443/tcp -> 0.0.0.0:8443"])

    def assert_ports_fail(self, ports):
        r = self.run_sandbox("verify", env={"FAKE_PORTS": "\n".join(ports)})
        self.assertEqual(r.returncode, 1)
        expected = "ok    in-sandbox check\nFAIL  no published ports (host side)\n" + "".join(
            "      published port: {}\n".format(p) for p in ports)
        self.assertTrue(r.stdout.endswith(expected), r.stdout)
        self.assertEqual(self.calls("podman")[-1], ["port", "c0ffee"])

    def test_a_failing_podman_port_fails_the_check(self):
        r = self.run_sandbox("verify", env={"FAKE_PORT_RC": "1"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL  no published ports (host side)\n      podman port c0ffee failed\n", r.stdout)

    def test_a_failing_podman_ps_fails_the_check(self):
        r = self.run_sandbox("verify", env={"FAKE_PS_RC": "1"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL  no published ports (host side)\n      podman ps failed\n", r.stdout)

    def test_no_running_container_fails_the_check(self):
        # `up` succeeds, but the container isn't running afterwards.
        r = self.run_sandbox("verify", env={"FAKE_UP_STATUS": "stopped"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL  no published ports (host side)\n"
                      "      this repo's sandbox isn't running", r.stdout)

    def test_several_running_containers_fail_the_check(self):
        self.add_container(self.ws, cid="c0ffee")
        self.add_container(self.ws, cid="beef")
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 1)
        self.assertIn("several containers are running for {}: c0ffee beef".format(self.ws), r.stdout)


class UpTest(CommandTestCase):
    """`sandbox up`: create or start the sandbox and check it, no shell."""

    def test_starts_the_sandbox_and_runs_the_check_without_a_shell(self):
        r = self.run_sandbox("up")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls(),
                         [["up"] + self.up_flags, ["exec"] + self.flags + CHECK])
        self.assertEqual(r.stdout, "fake devcontainer: created c0ffee\n"
                                   "ok    in-sandbox check\n"
                                   "ok    no published ports (host side)\n")

    def test_checks_an_existing_container_too(self):
        self.add_container(self.ws)
        r = self.run_sandbox("up")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])

    def test_a_published_port_fails_it(self):
        r = self.run_sandbox("up", env={"FAKE_PORTS": "4387/tcp -> 0.0.0.0:4387"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("      published port: 4387/tcp -> 0.0.0.0:4387\n", r.stdout)

    def test_a_failing_in_sandbox_check_fails_it(self):
        r = self.run_sandbox("up", env={"FAKE_CHECK_RC": "1", "FAKE_CHECK_OUTPUT": "FAIL  something"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL  something\n", r.stdout)

    def test_a_failed_up_stops_before_the_check(self):
        r = self.run_sandbox("up", env={"FAKE_UP_RC": "3"})
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.exec_commands(), [])


class ExecTest(CommandTestCase):
    """`sandbox exec <cmd...>`: run a command in the running container."""

    def test_runs_the_command_in_the_running_container(self):
        self.add_container(self.ws)
        r = self.run_sandbox("exec", "echo-ok")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [["echo-ok"]])
        self.assertEqual(r.stdout, "fake devcontainer: ran echo-ok\n")

    def test_doesnt_run_the_sandbox_check(self):
        self.add_container(self.ws)
        r = self.run_sandbox("exec", "echo-ok")
        self.assertNotIn("in-sandbox check", r.stdout)
        self.assertNotIn(CHECK, self.exec_commands())

    def test_doesnt_start_the_sandbox(self):
        self.add_container(self.ws)
        self.run_sandbox("exec", "echo-ok")
        self.assertEqual([call[0] for call in self.devcontainer_calls()], ["exec"])

    def test_passes_its_arguments_through(self):
        self.add_container(self.ws)
        self.run_sandbox("exec", "python3", "-m", "unittest", "-v")
        self.assertEqual(self.exec_commands(), [["python3", "-m", "unittest", "-v"]])

    def test_passes_the_repos_git_identity(self):
        self.add_container(self.ws)
        self.run_sandbox("exec", "echo-ok")
        self.assertEqual(self.remote_env(["echo-ok"]),
                         ["GIT_AUTHOR_NAME=Test", "GIT_COMMITTER_NAME=Test",
                          "GIT_AUTHOR_EMAIL=test@example.com", "GIT_COMMITTER_EMAIL=test@example.com"])

    def test_without_a_command_it_prints_the_usage(self):
        self.add_container(self.ws)
        self.assertFails(self.run_sandbox("exec"), "sandbox: usage: sandbox exec <command> [args...]")

    def test_without_a_running_container_it_says_the_sandbox_isnt_running(self):
        self.assertFails(self.run_sandbox("exec", "echo-ok"),
                         "this repo's sandbox isn't running; start it with 'sandbox' first")

    def test_a_stopped_container_doesnt_count(self):
        self.add_container(self.ws, status="stopped")
        self.assertFails(self.run_sandbox("exec", "echo-ok"), "isn't running")

    def test_another_repos_container_doesnt_count(self):
        other = self.make_repo("other")
        self.add_container(str(other.resolve()), cid="beef")
        self.assertFails(self.run_sandbox("exec", "echo-ok"), "isn't running")

    def test_several_running_containers_are_refused(self):
        self.add_container(self.ws, cid="c0ffee")
        self.add_container(self.ws, cid="beef")
        self.assertFails(self.run_sandbox("exec", "echo-ok"), "several containers are running")


class SubfolderTest(CommandTestCase):
    """The commands that open a shell or agent start in the container folder
    matching the host folder they're run from. The fake devcontainer runs the
    command in the workspace folder, which stands in for the container's."""

    def setUp(self):
        super().setUp()
        # zsh, claude and agy that say where they run.
        stubs = self.tmp / "stubs"
        for name in ("zsh", "claude", "agy"):
            write(stubs / name, '#!/bin/sh\necho "{} in $PWD"\n'.format(name), executable=True)
        self.env["PATH"] = "{}:{}".format(stubs, self.env["PATH"])

    def run_from(self, folder, *args):
        """Run the sandbox command from <folder>, a path under the repo
        (created) or reaching into it, with the fake running exec for real."""
        folder = self.repo / folder
        folder.mkdir(parents=True, exist_ok=True)
        return self.run_sandbox(*args, cwd=folder, env={"FAKE_EXEC_RUN": "1"})

    def assertExecRunsIn(self, folder, subfolder):
        """`sandbox exec pwd` run from <folder> prints the workspace folder
        plus <subfolder>."""
        self.add_container(self.ws)
        r = self.run_from(folder, "exec", "pwd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, self.ws + subfolder + "\n")

    def test_exec_runs_in_the_matching_subfolder(self):
        self.assertExecRunsIn("a/b", "/a/b")

    def test_exec_from_the_root_runs_in_the_workspace_folder_as_before(self):
        self.assertExecRunsIn(".", "")
        self.assertEqual(self.exec_commands(), [["pwd"]])

    def test_the_shell_and_agents_start_in_the_matching_subfolder(self):
        for args, name in [((), "zsh"), (("claude",), "claude"), (("agy",), "agy"), (("rebuild",), "zsh")]:
            with self.subTest(args=args):
                r = self.run_from("a/b", *args)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.splitlines()[-1], "{} in {}/a/b".format(name, self.ws))

    def test_a_subfolder_with_spaces_and_shell_characters_maps_correctly(self):
        self.assertExecRunsIn("a b/$x'\"`;*", "/a b/$x'\"`;*")

    def test_a_subfolder_named_like_an_option_maps_correctly(self):
        self.assertExecRunsIn("-P", "/-P")

    def test_a_folder_reached_through_a_symlink_maps_to_the_real_subfolder(self):
        (self.repo / "a" / "b").mkdir(parents=True)
        (self.tmp / "link").symlink_to(self.repo / "a")
        self.assertExecRunsIn(self.tmp / "link" / "b", "/a/b")

    def test_a_nested_repo_without_a_template_config_is_still_refused(self):
        inner = self.repo / "vendor" / "inner"
        inner.mkdir(parents=True)
        git("init", "-q", cwd=inner)
        r = self.run_from("vendor/inner", "exec", "pwd")
        self.assertFails(r, ["no .devcontainer/devcontainer.json in {}.".format(inner.resolve())])
        self.assertEqual(self.devcontainer_calls(), [])


class DownTest(CommandTestCase):
    """`sandbox down`: stop and remove this repo's containers."""

    def ps(self):
        return ["ps", "-q", "-a", "--filter",
                "label=devcontainer.local_folder={}".format(self.ws)]

    def test_removes_the_repos_container(self):
        self.add_container(self.ws)
        r = self.run_sandbox("down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls("podman"), [self.ps(), ["rm", "-f", "c0ffee"]])
        self.assertEqual((self.state / "containers").read_text(), "")

    def test_removes_a_stopped_container_too(self):
        self.add_container(self.ws, status="stopped")
        r = self.run_sandbox("down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(["rm", "-f", "c0ffee"], self.calls("podman"))

    def test_removes_every_container_of_the_repo(self):
        self.add_container(self.ws, cid="c0ffee")
        self.add_container(self.ws, cid="beef")
        r = self.run_sandbox("down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(["rm", "-f", "c0ffee", "beef"], self.calls("podman"))

    def test_succeeds_and_says_nothing_without_containers(self):
        r = self.run_sandbox("down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.calls("podman"), [self.ps()])

    def test_leaves_another_repos_container_alone(self):
        other = self.make_repo("other")
        self.add_container(str(other.resolve()), cid="beef")
        self.add_container(self.ws, cid="c0ffee")
        r = self.run_sandbox("down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls("podman")[-1], ["rm", "-f", "c0ffee"])
        self.assertEqual((self.state / "containers").read_text(), "beef {} running\n".format(other.resolve()))

    def test_uses_the_selected_engine(self):
        self.add_container(self.ws)
        r = self.run_sandbox("--engine", "docker", "down")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(["rm", "-f", "c0ffee"], self.calls("docker"))

    def test_doesnt_need_the_devcontainers_cli(self):
        self.add_container(self.ws)
        r = self.run_sandbox("down", env={"PATH": self.path_without("devcontainer")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(["rm", "-f", "c0ffee"], self.calls("podman"))

    def test_a_failing_ps_fails_and_is_named(self):
        self.assertFails(self.run_sandbox("down", env={"FAKE_PS_RC": "1"}), "podman ps failed.")


class ClaudeTest(CommandTestCase):
    """`sandbox claude`. Claude Code is the optional feature features/claude."""

    FIND = ["sh", "-c", "command -v claude"]
    MISSING = ("sandbox: claude isn't installed in the sandbox. Enable the claude feature: add "
               '"./features/claude": {} to "dependsOn" in .devcontainer/local/devcontainer-feature.json, '
               "then run 'sandbox rebuild'.")

    def test_refuses_with_a_hint_when_claude_isnt_in_the_sandbox(self):
        r = self.run_sandbox("claude", env={"FAKE_MISSING": "claude"})
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, self.MISSING + "\n")
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.exec_commands(), [CHECK, self.FIND])

    def test_starts_claude_after_the_check_passes(self):
        r = self.run_sandbox("claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK, self.FIND, ["claude"]])
        # Only claude's own output: up and the passing check stay quiet.
        self.assertEqual(r.stdout, "fake devcontainer: ran claude\n")

    def test_checks_an_existing_container_every_time(self):
        self.add_container(self.ws)
        self.run_sandbox("claude")
        self.run_sandbox("claude")
        self.assertEqual(self.exec_commands(), [CHECK, self.FIND, ["claude"], CHECK, self.FIND, ["claude"]])

    def test_passes_its_arguments_to_claude(self):
        r = self.run_sandbox("claude", "--resume", "two words", "-p")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands()[-1], ["claude", "--resume", "two words", "-p"])

    def test_passes_the_repos_git_identity(self):
        self.run_sandbox("claude")
        self.assertEqual(self.remote_env(["claude"]), [
            "GIT_AUTHOR_NAME=Test", "GIT_COMMITTER_NAME=Test",
            "GIT_AUTHOR_EMAIL=test@example.com", "GIT_COMMITTER_EMAIL=test@example.com",
        ])

    def test_refuses_when_the_in_sandbox_check_fails(self):
        r = self.run_sandbox("claude", env={"FAKE_CHECK_RC": "1", "FAKE_CHECK_OUTPUT": "FAIL  in-sandbox check"})
        self.assertFails(r, output_contains=["not starting claude"])
        self.assertIn("FAIL  in-sandbox check\nok    no published ports (host side)\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])
        self.assertEqual(r.stdout, "")

    def test_refuses_with_a_published_port(self):
        r = self.run_sandbox("claude", env={"FAKE_PORTS": "4387/tcp -> 0.0.0.0:4387"})
        self.assertFails(r, output_contains=["not starting claude"])
        self.assertIn("      published port: 4387/tcp -> 0.0.0.0:4387\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])

    def test_a_failed_up_stops_before_the_check(self):
        r = self.run_sandbox("claude", env={"FAKE_UP_RC": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.exec_commands(), [])


class AgyTest(CommandTestCase):
    """`sandbox agy`: like `sandbox claude`, for Antigravity."""

    AGY = ["agy", "--dangerously-skip-permissions"]
    FIND = ["sh", "-c", "command -v agy"]
    MISSING = ("sandbox: agy isn't installed in the sandbox. Enable the agy feature: add "
               '"./features/agy": {} to "dependsOn" in .devcontainer/local/devcontainer-feature.json, '
               "then run 'sandbox rebuild'.")

    def test_refuses_with_a_hint_when_agy_isnt_in_the_sandbox(self):
        r = self.run_sandbox("agy", env={"FAKE_MISSING": "agy"})
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, self.MISSING + "\n")
        self.assertEqual(r.stdout, "")
        self.assertEqual(self.exec_commands(), [CHECK, self.FIND])

    def test_starts_agy_unrestricted_after_the_check_passes(self):
        r = self.run_sandbox("agy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK, self.FIND, self.AGY])
        self.assertEqual(r.stdout, "fake devcontainer: ran agy --dangerously-skip-permissions\n")

    def test_checks_an_existing_container_every_time(self):
        self.add_container(self.ws)
        self.run_sandbox("agy")
        self.run_sandbox("agy")
        self.assertEqual(self.exec_commands(), [CHECK, self.FIND, self.AGY, CHECK, self.FIND, self.AGY])

    def test_passes_its_arguments_to_agy(self):
        r = self.run_sandbox("agy", "two words", "-p")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands()[-1], self.AGY + ["two words", "-p"])

    def test_passes_the_repos_git_identity(self):
        self.run_sandbox("agy")
        self.assertIn("GIT_AUTHOR_NAME=Test", self.remote_env(self.AGY))

    def test_refuses_when_the_in_sandbox_check_fails(self):
        r = self.run_sandbox("agy", env={"FAKE_CHECK_RC": "1", "FAKE_CHECK_OUTPUT": "FAIL  in-sandbox check"})
        self.assertFails(r, output_contains=["not starting agy"])
        self.assertIn("FAIL  in-sandbox check\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])

    def test_refuses_with_a_published_port(self):
        r = self.run_sandbox("agy", env={"FAKE_PORTS": "4387/tcp -> 0.0.0.0:4387"})
        self.assertFails(r, output_contains=["not starting agy"])
        self.assertIn("      published port: 4387/tcp -> 0.0.0.0:4387\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])


class AgentConfigHostPathsTest(CommandTestCase):
    """The bind mounts of mount-host-agent-config need their host folders
    before `devcontainer up`; without the feature the host isn't touched."""

    FEATURE = "features/mount-host-agent-config"
    FOLDERS = [".claude", ".gemini"]

    def setUp(self):
        super().setUp()
        self.enable("local", "./" + self.FEATURE)
        self.enable(self.FEATURE)

    def enable(self, feature, *depends_on):
        """Write the metadata of the local Feature <feature> (a folder in
        .devcontainer/) with the Features it depends on."""
        metadata = {"id": feature.split("/")[-1], "version": "1.0.0",
                    "dependsOn": {ref: {} for ref in depends_on}}
        write(self.repo / ".devcontainer" / feature / "devcontainer-feature.json", json.dumps(metadata))

    def assertHostFoldersExist(self):
        for folder in self.FOLDERS:
            with self.subTest(folder=folder):
                self.assertTrue((self.home / folder).is_dir())

    def test_without_the_feature_the_host_isnt_touched(self):
        self.enable("local", "./features/agy", "./features/claude", "ghcr.io/devcontainers/features/node:1")
        self.enable("features/agy")
        self.enable("features/claude")
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.home / ".gemini").exists())
        self.assertFalse((self.home / ".claude").exists())

    def test_the_feature_enabled_through_another_feature_counts(self):
        self.enable("local", "./features/stack")
        self.enable("features/stack", "./" + self.FEATURE)
        self.run_sandbox("verify")
        self.assertHostFoldersExist()

    def test_feature_metadata_that_isnt_strict_JSON_is_refused(self):
        write(self.repo / ".devcontainer" / "local" / "devcontainer-feature.json",
              '// a comment\n{"id": "local"}\n')
        r = self.run_sandbox("verify")
        self.assertRefused(r, ".devcontainer/local/devcontainer-feature.json: not valid JSON "
                              "(Feature metadata takes no comments or trailing commas): ")

    def test_feature_metadata_that_isnt_an_object_is_refused(self):
        write(self.repo / ".devcontainer" / "local" / "devcontainer-feature.json", "[]\n")
        self.assertRefused(self.run_sandbox("verify"),
                           ".devcontainer/local/devcontainer-feature.json: must be an object")

    def test_a_missing_enabled_feature_is_refused(self):
        self.enable("local", "./features/nope")
        self.assertRefused(self.run_sandbox("verify"),
                           ".devcontainer/features/nope/devcontainer-feature.json: no such file")

    def test_a_depends_on_that_isnt_an_object_is_refused(self):
        write(self.repo / ".devcontainer" / "local" / "devcontainer-feature.json",
              '{"id": "local", "dependsOn": ["./features/agy"]}\n')
        self.assertRefused(self.run_sandbox("verify"),
                           '.devcontainer/local/devcontainer-feature.json: "dependsOn" must be an object')

    def test_a_local_feature_outside_devcontainer_is_refused(self):
        self.enable("local", "../../elsewhere")
        self.assertRefused(self.run_sandbox("verify"), '.devcontainer/local/devcontainer-feature.json: '
                                                       'dependsOn "../../elsewhere" is outside .devcontainer/')

    def assertRefused(self, r, message):
        """Refused before `devcontainer up`, host untouched."""
        self.assertFails(r, "sandbox: " + message)
        self.assertEqual(self.devcontainer_calls(), [])
        self.assertFalse((self.home / ".gemini").exists())
        self.assertFalse((self.home / ".claude").exists())

    def test_up_creates_only_the_missing_host_folders(self):
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        for folder in self.FOLDERS:
            with self.subTest(folder=folder):
                self.assertEqual(list((self.home / folder).iterdir()), [])

    def test_existing_host_folders_are_left_alone(self):
        files = [self.home / folder / "CLAUDE.md" for folder in self.FOLDERS]
        for file in files:
            write(file, "mine\n")
        self.run_sandbox("verify")
        self.assertEqual([file.read_text() for file in files], ["mine\n"] * len(files))

    def test_a_symlinked_host_folder_is_kept(self):
        (self.home / "dotfiles" / "gemini").mkdir(parents=True)
        (self.home / ".gemini").symlink_to(self.home / "dotfiles" / "gemini")
        self.run_sandbox("verify")
        self.assertTrue((self.home / ".gemini").is_symlink())
        self.assertEqual(list((self.home / "dotfiles" / "gemini").iterdir()), [])


class FeatureWarningTest(CommandTestCase):
    """The warnings that local/ and the optional features it enables declare
    in their sandbox-check.json, shown each time a command connects."""

    def feature(self, folder, *depends_on, check=None):
        """The local Feature <folder> in .devcontainer/, with the Features it
        depends on and, unless None, its sandbox-check.json (an object or raw text)."""
        metadata = {"id": folder.split("/")[-1], "version": "1.0.0", "dependsOn": {ref: {} for ref in depends_on}}
        write(self.repo / ".devcontainer" / folder / "devcontainer-feature.json", json.dumps(metadata))
        if check is not None:
            write(self.repo / ".devcontainer" / folder / "sandbox-check.json",
                  check if isinstance(check, str) else json.dumps(check))

    def test_every_connecting_command_shows_an_enabled_features_warning_once(self):
        self.feature("local", "./features/github")
        self.feature("features/github", check={"credential_helpers": ["gh"], "warning": "Shares the gh login."})
        for args in CONNECTING:
            with self.subTest(args=args):
                r = self.run_sandbox(*args)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stderr.count("[WARNING]"), 1, r.stderr)
                self.assertIn("[WARNING] Shares the gh login.\n", r.stderr)

    def test_the_shipped_github_feature_warns(self):
        shutil.rmtree(str(self.repo / ".devcontainer"))
        shutil.copytree(str(ROOT / "template"), str(self.repo / ".devcontainer"))
        self.feature("local", "./features/github")
        r = self.run_sandbox("claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stderr, r"(?m)^\[WARNING\]")

    def test_locals_warning_is_shown_too_after_dockers(self):
        self.feature("local", "./features/a", check={"warning": "Local mounts ~/notes writable."})
        self.feature("features/a", check={"warning": "A shares a login."})
        r = self.run_sandbox("--engine", "docker", "verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([line for line in r.stderr.splitlines() if line.startswith("[WARNING]")], [
            "[WARNING] " + DOCKER_WARNING[len("[WARNING] "):],
            "[WARNING] Local mounts ~/notes writable.",
            "[WARNING] A shares a login."])

    def test_a_feature_that_isnt_enabled_doesnt_warn(self):
        self.feature("local")
        self.feature("features/github", check={"warning": "Shares the gh login."})
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("[WARNING]", r.stderr)

    def test_a_sandbox_check_json_without_a_warning_doesnt_warn(self):
        self.feature("local", check={"mounts": [{"target": "/x", "type": "volume"}]})
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("[WARNING]", r.stderr)

    def test_a_malformed_warning_is_refused_naming_the_file(self):
        for check, reason in [("{", "not valid JSON"), ("[]", "must be an object"),
                              ({"warning": 1}, '"warning" must be one line of text'),
                              ({"warning": "two\nlines"}, '"warning" must be one line of text')]:
            with self.subTest(check=check):
                self.feature("local", check=check)
                r = self.run_sandbox("verify")
                self.assertFails(r, output_contains=[".devcontainer/local/sandbox-check.json", reason])
                self.assertNotIn("[WARNING]", r.stderr)


DOCKER_WARNING = ("[WARNING] Docker engine: if the agent breaks out of the sandbox, it is root on the host "
                  "(rootful Docker has no user namespace). Prefer rootless Podman.")
# Every command that connects to the sandbox; rebuild and the shell wait for
# Enter only after a failed check.
CONNECTING = [(), ("rebuild",), ("verify",), ("claude",), ("agy",)]


class EngineTest(CommandTestCase):
    """The container engine: --engine, else SANDBOX_ENGINE, else podman.
    Docker is opt-in (ADR 0006)."""

    def assertUsesEngine(self, r, engine):
        self.engine = engine
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.up_flags)
        self.assertEqual(self.exec_commands(), [CHECK])
        other = "docker" if engine == "podman" else "podman"
        self.assertEqual(self.calls(other), [])
        self.assertIn(["port", "c0ffee"], self.calls(engine))

    def test_podman_is_the_default_when_both_are_installed(self):
        self.assertUsesEngine(self.run_sandbox("verify"), "podman")

    def test_podman_builds_without_buildkit(self):
        # Its RUN --mount steps commit /tmp as 755 (buildah#6503).
        self.run_sandbox("rebuild", input="\n")
        up = self.devcontainer_calls()[0]
        self.assertEqual(up[up.index("--buildkit") + 1], "never")

    def test_the_build_never_reads_stdin(self):
        # Without BuildKit, podman asks on a terminal which registry the CLI's
        # short image name dev_container_feature_content_temp comes from.
        r = self.run_sandbox("rebuild", input="typed\n")
        self.assertNotIn("up read stdin", r.stderr)

    def test_docker_keeps_buildkit(self):
        self.engine = "docker"
        self.run_sandbox("--engine", "docker", "rebuild", input="\n")
        self.assertNotIn("--buildkit", self.devcontainer_calls()[0])

    def test_without_podman_docker_isnt_chosen_silently(self):
        r = self.run_sandbox("verify", env={"PATH": self.path_without("podman")})
        self.assertFails(r, output_contains=["podman isn't installed", "--engine docker", "SANDBOX_ENGINE=docker"])
        self.assertEqual(self.devcontainer_calls(), [])
        self.assertEqual(self.calls("docker"), [])

    def test_without_podman_docker_runs_when_chosen(self):
        path = self.path_without("podman")
        for args, env in [(["--engine", "docker"], {}), ([], {"SANDBOX_ENGINE": "docker"})]:
            with self.subTest(args=args, env=env):
                self.log.write_text("")
                self.remove_containers()
                env = dict(env, PATH=path)
                self.assertUsesEngine(self.run_sandbox(*args, "verify", env=env), "docker")

    def test_SANDBOX_ENGINE_picks_the_engine(self):
        self.assertUsesEngine(self.run_sandbox("verify", env={"SANDBOX_ENGINE": "docker"}), "docker")

    def test_the_engine_option_picks_the_engine(self):
        for args in [["--engine", "docker"], ["--engine=docker"]]:
            with self.subTest(args=args):
                self.log.write_text("")
                self.remove_containers()
                self.assertUsesEngine(self.run_sandbox(*args, "verify"), "docker")

    def test_the_engine_option_wins_over_SANDBOX_ENGINE(self):
        r = self.run_sandbox("--engine", "podman", "verify", env={"SANDBOX_ENGINE": "docker"})
        self.assertUsesEngine(r, "podman")

    def test_agy_runs_under_docker_too(self):
        self.engine = "docker"
        r = self.run_sandbox("--engine", "docker", "agy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK, AgyTest.FIND, AgyTest.AGY])

    def test_every_connecting_command_warns_about_docker_once(self):
        for args in CONNECTING:
            with self.subTest(args=args):
                r = self.run_sandbox("--engine", "docker", *args)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stderr.count("[WARNING]"), 1, r.stderr)
                self.assertIn(DOCKER_WARNING + "\n", r.stderr)

    def test_the_warning_is_yellow_on_a_terminal(self):
        stderr = self.stderr_on_a_terminal("--engine", "docker", "verify")
        self.assertIn("\033[33m" + DOCKER_WARNING + "\033[0m\n", stderr)

    def test_NO_COLOR_keeps_the_warning_plain_on_a_terminal(self):
        stderr = self.stderr_on_a_terminal("--engine", "docker", "verify", env={"NO_COLOR": "1"})
        self.assertIn(DOCKER_WARNING + "\n", stderr)
        self.assertNotIn("\033[", stderr)

    def test_podman_gets_no_warning(self):
        for args in CONNECTING:
            with self.subTest(args=args):
                r = self.run_sandbox(*args)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("[WARNING]", r.stderr)

    def test_an_unsupported_engine_is_refused(self):
        for args, env in [(["--engine", "bogus"], {}), (["--engine=bogus"], {}), ([], {"SANDBOX_ENGINE": "bogus"})]:
            with self.subTest(args=args, env=env):
                r = self.run_sandbox(*args, "verify", env=env)
                self.assertFails(r, output_contains=["unsupported engine 'bogus'", "'podman' or 'docker'"])
        self.assertEqual(self.devcontainer_calls(), [])

    def test_the_engine_option_needs_an_argument(self):
        r = self.run_sandbox("--engine")
        self.assertFails(r, output_contains=["--engine requires an argument"])

    def test_an_engine_that_isnt_installed_is_refused(self):
        r = self.run_sandbox("--engine", "docker", "verify", env={"PATH": self.path_without("docker")})
        self.assertFails(r, output_contains=["docker isn't installed"])
        self.assertEqual(self.devcontainer_calls(), [])

    def test_no_engine_at_all_is_refused(self):
        r = self.run_sandbox("verify", env={"PATH": self.path_without("podman", "docker")})
        self.assertFails(r, output_contains=["podman isn't installed", "--engine docker", "SANDBOX_ENGINE=docker"])
        self.assertEqual(self.devcontainer_calls(), [])


if __name__ == "__main__":
    unittest.main()
