"""The sandbox command's guards and the subcommands that start the sandbox:
`sandbox`, `rebuild`, `verify`, `claude` and `agy`, plus `help`, unknown
commands and the choice of container engine."""

import unittest

from support import SANDBOX, SandboxTestCase, git, in_container, write

CHECK = ["python3", ".devcontainer/check-sandbox.py"]
CHECK_FAILED = "sandbox: THE SANDBOX CHECK FAILED. Don't start an agent until it passes."
NO_IDENTITY = ("sandbox: git user.name or user.email isn't set on the host; "
               "commits in the sandbox will fail.")


class CommandTestCase(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.ws = str(self.repo.resolve())
        self.engine = "podman"

    @property
    def flags(self):
        return ["--docker-path", self.engine, "--workspace-folder", self.ws]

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
                self.assertFails(r, "sandbox: run this on the host, not inside a container.")
        self.assertEqual(self.calls("devcontainer") + self.calls("podman"), [])

    def test_refuses_outside_a_git_repo(self):
        outside = self.tmp / "plain"
        outside.mkdir()
        self.assertFails(self.run_sandbox(cwd=outside), "sandbox: not inside a git repo.")

    def test_refuses_without_the_devcontainers_cli(self):
        path = self.path_without("devcontainer")
        for args in [(), ("verify",), ("claude",), ("rebuild",), ("update",)]:
            with self.subTest(args=args):
                r = self.run_sandbox(*args, env={"PATH": path})
                self.assertFails(r, "sandbox: the devcontainers CLI isn't installed. "
                                    "Install it with: npm install -g @devcontainers/cli")

    def test_refuses_without_a_template_config(self):
        bare = self.make_repo("bare", config=None)
        for args in [(), ("verify",), ("claude",), ("rebuild",)]:
            with self.subTest(args=args):
                r = self.run_sandbox(*args, cwd=bare)
                self.assertFails(r, "sandbox: no .devcontainer/devcontainer.json in {}.".format(bare.resolve()))
        self.assertEqual(self.calls("devcontainer"), [])

    def test_a_template_config_without_the_python_check_gets_the_update_hint(self):
        # Template configs from before the rename have only check-sandbox.sh.
        old = self.make_repo("old")
        (old / ".devcontainer" / "check-sandbox.py").rename(old / ".devcontainer" / "check-sandbox.sh")
        for args in [(), ("verify",), ("claude",), ("rebuild",)]:
            with self.subTest(args=args):
                r = self.run_sandbox(*args, cwd=old)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr, "sandbox: this template config has no .devcontainer/check-sandbox.py; "
                                           "it predates the Python sandbox check. Run 'sandbox update'.\n")
        self.assertEqual(self.calls("devcontainer"), [])

    def test_works_from_a_subdirectory_of_the_repo(self):
        sub = self.repo / "src" / "deep"
        sub.mkdir(parents=True)
        r = self.run_sandbox("verify", cwd=sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.flags)

    def test_an_unknown_command_is_refused_with_the_usage(self):
        r = self.run_sandbox("frobnicate")
        self.assertFails(r, "sandbox: unknown command 'frobnicate'. Usage: sandbox [--engine podman|docker] "
                            "[up|exec <cmd...>|down|rebuild|verify|update|check-config <dir>|claude [args]|"
                            "agy [args]|forward <port> [host-port]]")

    def test_help_prints_the_header_comment(self):
        header = []
        for line in SANDBOX.read_text().splitlines()[1:]:
            if not line.startswith("#"):
                break
            header.append(line[2:] if line.startswith("# ") else line[1:])
        for flag in ["help", "-h", "--help"]:
            with self.subTest(flag=flag):
                r = self.run_sandbox(flag)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout, "\n".join(header) + "\n")
        self.assertTrue(header[0].startswith("Sandbox command:"))
        self.assertIn("  sandbox forward <port> [host-port]  make <port> in the running sandbox", header)


class ShellTest(CommandTestCase):
    """`sandbox` with no arguments: start the sandbox, then open zsh."""

    def test_a_new_container_gets_the_sandbox_check_then_zsh(self):
        r = self.run_sandbox()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.flags)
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
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.flags)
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
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.flags + ["--remove-existing-container"])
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
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.flags)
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
                      "      this repo's sandbox isn't running; start it with 'sandbox' first\n", r.stdout)

    def test_several_running_containers_fail_the_check(self):
        self.add_container(self.ws, cid="c0ffee")
        self.add_container(self.ws, cid="beef")
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 1)
        self.assertIn("      several containers are running for {}: c0ffee beef \n".format(self.ws), r.stdout)


class UpTest(CommandTestCase):
    """`sandbox up`: create or start the sandbox and check it, no shell."""

    def test_starts_the_sandbox_and_runs_the_check_without_a_shell(self):
        r = self.run_sandbox("up")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls(),
                         [["up"] + self.flags, ["exec"] + self.flags + CHECK])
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

    def test_starts_claude_after_the_check_passes(self):
        r = self.run_sandbox("claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK, ["claude"]])
        # Only claude's own output: up and the passing check stay quiet.
        self.assertEqual(r.stdout, "fake devcontainer: ran claude\n")

    def test_checks_an_existing_container_every_time(self):
        self.add_container(self.ws)
        self.run_sandbox("claude")
        self.run_sandbox("claude")
        self.assertEqual(self.exec_commands(), [CHECK, ["claude"], CHECK, ["claude"]])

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
        self.assertFails(r, "sandbox: the sandbox check failed; not starting claude.")
        self.assertIn("FAIL  in-sandbox check\nok    no published ports (host side)\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])
        self.assertEqual(r.stdout, "")

    def test_refuses_with_a_published_port(self):
        r = self.run_sandbox("claude", env={"FAKE_PORTS": "4387/tcp -> 0.0.0.0:4387"})
        self.assertFails(r, "sandbox: the sandbox check failed; not starting claude.")
        self.assertIn("      published port: 4387/tcp -> 0.0.0.0:4387\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])

    def test_a_failed_up_stops_before_the_check(self):
        r = self.run_sandbox("claude", env={"FAKE_UP_RC": "1"})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.exec_commands(), [])


class AgyTest(CommandTestCase):
    """`sandbox agy`: like `sandbox claude`, for Antigravity."""

    AGY = ["agy", "--dangerously-skip-permissions"]

    def test_starts_agy_unrestricted_after_the_check_passes(self):
        r = self.run_sandbox("agy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK, self.AGY])
        self.assertEqual(r.stdout, "fake devcontainer: ran agy --dangerously-skip-permissions\n")

    def test_checks_an_existing_container_every_time(self):
        self.add_container(self.ws)
        self.run_sandbox("agy")
        self.run_sandbox("agy")
        self.assertEqual(self.exec_commands(), [CHECK, self.AGY, CHECK, self.AGY])

    def test_passes_its_arguments_to_agy(self):
        r = self.run_sandbox("agy", "two words", "-p")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.exec_commands()[-1], self.AGY + ["two words", "-p"])

    def test_passes_the_repos_git_identity(self):
        self.run_sandbox("agy")
        self.assertIn("GIT_AUTHOR_NAME=Test", self.remote_env(self.AGY))

    def test_refuses_when_the_in_sandbox_check_fails(self):
        r = self.run_sandbox("agy", env={"FAKE_CHECK_RC": "1", "FAKE_CHECK_OUTPUT": "FAIL  in-sandbox check"})
        self.assertFails(r, "sandbox: the sandbox check failed; not starting agy.")
        self.assertIn("FAIL  in-sandbox check\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])

    def test_refuses_with_a_published_port(self):
        r = self.run_sandbox("agy", env={"FAKE_PORTS": "4387/tcp -> 0.0.0.0:4387"})
        self.assertFails(r, "sandbox: the sandbox check failed; not starting agy.")
        self.assertIn("      published port: 4387/tcp -> 0.0.0.0:4387\n", r.stderr)
        self.assertEqual(self.exec_commands(), [CHECK])


class GeminiHostPathsTest(CommandTestCase):
    """The Antigravity bind mounts need their host files before `devcontainer up`."""

    def test_up_creates_the_missing_host_files(self):
        r = self.run_sandbox("verify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.home / ".gemini" / "config" / "skills").is_dir())
        self.assertEqual((self.home / ".gemini" / "GEMINI.md").read_text(), "")

    def test_existing_host_files_are_left_alone(self):
        write(self.home / ".gemini" / "GEMINI.md", "my rules\n")
        write(self.home / ".gemini" / "config" / "skills" / "a.md", "a skill\n")
        self.run_sandbox("verify")
        self.assertEqual((self.home / ".gemini" / "GEMINI.md").read_text(), "my rules\n")
        self.assertEqual((self.home / ".gemini" / "config" / "skills" / "a.md").read_text(), "a skill\n")

    def test_a_symlinked_GEMINI_md_is_kept(self):
        (self.home / ".gemini").mkdir()
        (self.home / ".gemini" / "GEMINI.md").symlink_to(self.home / "elsewhere.md")
        self.run_sandbox("verify")
        self.assertTrue((self.home / ".gemini" / "GEMINI.md").is_symlink())
        self.assertFalse((self.home / "elsewhere.md").exists())


class EngineTest(CommandTestCase):
    """The container engine: --engine, else SANDBOX_ENGINE, else podman if
    installed, else docker."""

    def assertUsesEngine(self, r, engine):
        self.engine = engine
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.devcontainer_calls()[0], ["up"] + self.flags)
        self.assertEqual(self.exec_commands(), [CHECK])
        other = "docker" if engine == "podman" else "podman"
        self.assertEqual(self.calls(other), [])
        self.assertIn(["port", "c0ffee"], self.calls(engine))

    def test_podman_is_the_default_when_both_are_installed(self):
        self.assertUsesEngine(self.run_sandbox("verify"), "podman")

    def test_docker_is_the_fallback_without_podman(self):
        r = self.run_sandbox("verify", env={"PATH": self.path_without("podman")})
        self.assertUsesEngine(r, "docker")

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
        self.assertEqual(self.exec_commands(), [CHECK, ["agy", "--dangerously-skip-permissions"]])

    def test_an_unsupported_engine_is_refused(self):
        for args, env in [(["--engine", "bogus"], {}), (["--engine=bogus"], {}), ([], {"SANDBOX_ENGINE": "bogus"})]:
            with self.subTest(args=args, env=env):
                r = self.run_sandbox(*args, "verify", env=env)
                self.assertFails(r, "sandbox: unsupported engine 'bogus'; use 'podman' or 'docker'.")
        self.assertEqual(self.devcontainer_calls(), [])

    def test_the_engine_option_needs_an_argument(self):
        r = self.run_sandbox("--engine")
        self.assertFails(r, "sandbox: --engine requires an argument: podman or docker.")

    def test_an_engine_that_isnt_installed_is_refused(self):
        r = self.run_sandbox("--engine", "docker", "verify", env={"PATH": self.path_without("docker")})
        self.assertFails(r, "sandbox: docker isn't installed.")
        self.assertEqual(self.devcontainer_calls(), [])

    def test_no_engine_at_all_is_refused(self):
        r = self.run_sandbox("verify", env={"PATH": self.path_without("podman", "docker")})
        self.assertFails(r, "sandbox: neither podman nor docker is installed.")
        self.assertEqual(self.devcontainer_calls(), [])


if __name__ == "__main__":
    unittest.main()
