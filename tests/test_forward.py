"""`sandbox forward <port> [host-port]`: a sandbox port on the host's 127.0.0.1.

The fake podman runs `podman exec` locally, so a server started here stands
in for one in the sandbox. socat "in" the sandbox is the fake one
(tests/fakes/sandbox/socat), and not on the host's PATH: a forward doesn't
need it there.
"""

import os
import random
import signal
import socket
import socketserver
import subprocess
import threading
import time
import unittest

from support import SandboxTestCase, sandbox_command

NOT_A_PORT = "isn't a port"


def _ephemeral_low():
    try:
        with open("/proc/sys/net/ipv4/ip_local_port_range") as f:
            return int(f.read().split()[0])
    except OSError:
        return 32768


def free_port(low=10000, high=None):
    """A port nothing listens on, below the ephemeral range: connections the
    tests make leave their own ephemeral ports in TIME-WAIT."""
    high = high or _ephemeral_low()
    while True:
        p = random.randrange(low, high)
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()


def listening(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


def wait_listening(port, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if listening(port):
            return True
        time.sleep(0.1)
    return False


def listen_addresses(port):
    """The local addresses of the sockets listening on <port>, from /proc/net."""
    found = []
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as f:
                rows = f.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            fields = row.split()
            addr, hexport = fields[1].split(":")
            if fields[3] == "0A" and int(hexport, 16) == port:
                found.append((table, addr))
    return found


def children(pid):
    with open("/proc/{0}/task/{0}/children".format(pid)) as f:
        return [int(p) for p in f.read().split()]


def running(pid):
    """Whether <pid> exists and isn't a zombie."""
    try:
        with open("/proc/{}/stat".format(pid)) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


class _Reply(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.sendall(self.server.reply)


class _Echo(socketserver.BaseRequestHandler):
    def handle(self):
        while True:
            data = self.request.recv(4096)
            if not data:
                return
            self.request.sendall(data)


class _ReplyAfterEof(socketserver.BaseRequestHandler):
    """Reads the whole request, then replies: needs the client's half-close."""
    def handle(self):
        request = b""
        while True:
            data = self.request.recv(4096)
            if not data:
                break
            request += data
        self.request.sendall(self.server.reply + request)


class _Stream(socketserver.BaseRequestHandler):
    """Sends "first", and "second" only once the test sets server.go."""
    def handle(self):
        self.request.sendall(b"first\n")
        self.server.go.wait(5)
        self.request.sendall(b"second\n")


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class ForwardTest(SandboxTestCase):

    def setUp(self):
        super().setUp()
        self.repo = self.make_repo()
        self.ws = str(self.repo.resolve())
        self.add_container(self.ws)
        self.env["PATH"] = self.path_without("devcontainer", "socat")
        self.out = self.tmp / "forward.out"

    def serve(self, reply=None, port=0):
        """A server "in the sandbox", on <port> or any free one, that sends
        <reply>, or echoes without one; returns its port."""
        return self.start_server(_Echo if reply is None else _Reply, reply, port).server_address[1]

    def start_server(self, handler, reply=None, port=0):
        server = _Server(("127.0.0.1", port), handler)
        server.reply = reply
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def start_forward(self, *args):
        env = dict(self.env)
        f = open(str(self.out), "w")
        self.addCleanup(f.close)
        # A leading --engine option goes before the subcommand.
        engine = list(args[:2]) if args[:1] == ("--engine",) else []
        args = args[len(engine):]
        proc = subprocess.Popen(sandbox_command() + engine + ["forward", *map(str, args)], cwd=str(self.repo),
                                env=env, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True)

        def stop():
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            proc.wait(5)
        self.addCleanup(stop)
        return proc

    def output(self):
        return self.out.read_text()

    def read_all(self, port):
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            chunks = []
            while True:
                data = s.recv(4096)
                if not data:
                    return b"".join(chunks)
                chunks.append(data)

    def wait_output(self, text, seconds=5):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if text in self.output():
                return True
            time.sleep(0.1)
        return False

    def test_a_forward_answers_on_the_host_port(self):
        server = self.serve(b"hello\n")
        host = free_port()
        self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        self.assertEqual(self.read_all(host), b"hello\n")
        self.assertIn("127.0.0.1:{} -> sandbox:{}".format(host, server), self.output())

    def test_a_forward_listens_on_127_0_0_1_only(self):
        host = free_port()
        self.start_forward(free_port(), host)
        self.assertTrue(wait_listening(host), self.output())
        self.assertEqual(listen_addresses(host), [("/proc/net/tcp", "0100007F")])

    def test_the_host_port_defaults_to_the_sandbox_port(self):
        # Nothing listens on <port> here, so the forward can take the same host port.
        port = free_port()
        self.start_forward(port)
        self.assertTrue(wait_listening(port), self.output())
        self.assertIn("127.0.0.1:{0} -> sandbox:{0}".format(port), self.output())

    def test_leading_zeros_are_dropped(self):
        # Five digits at most, zeros included.
        port = free_port(1024, 10000)
        self.start_forward("0{}".format(port), "0{}".format(port))
        self.assertTrue(wait_listening(port), self.output())
        self.assertIn("127.0.0.1:{0} -> sandbox:{0}".format(port), self.output())

    def test_a_long_lived_connection_passes_data_both_ways(self):
        server = self.serve()
        host = free_port()
        self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        with socket.create_connection(("127.0.0.1", host), timeout=5) as s:
            s.sendall(b"ping\n")
            self.assertEqual(s.recv(100), b"ping\n")
            time.sleep(1)
            s.sendall(b"pong\n")
            self.assertEqual(s.recv(100), b"pong\n")

    def test_each_connection_goes_through_podman_exec(self):
        server = self.serve(b"hi\n")
        host = free_port()
        self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        self.assertEqual(self.read_all(host), b"hi\n")
        self.assertEqual(self.read_all(host), b"hi\n")
        # wait_listening's probe connections count too.
        execs = [c for c in self.calls("podman") if c[0] == "exec"]
        self.assertGreaterEqual(len(execs), 2)
        for call in execs:
            self.assertEqual(call, ["exec", "-i", "c0ffee", "socat", "-", "TCP:127.0.0.1:{}".format(server)])

    def test_a_forward_to_a_rebuilt_sandbox_reports_it_on_the_next_connection(self):
        server = self.serve(b"hello\n")
        host = free_port()
        self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        self.remove_containers()
        self.assertEqual(self.read_all(host), b"")
        self.assertTrue(self.wait_output("couldn't reach the sandbox container"), self.output())
        self.assertIn("sandbox forward {}".format(server), self.output())

    def test_a_forward_to_a_port_nothing_listens_on_says_so(self):
        port = free_port()
        host = free_port()
        self.start_forward(port, host)
        self.assertTrue(wait_listening(host), self.output())
        self.assertEqual(self.read_all(host), b"")
        self.assertTrue(self.wait_output("connection to port {} in the sandbox failed".format(port)), self.output())

    def test_concurrent_connections_each_get_their_own_reply(self):
        server = self.serve()
        host = free_port()
        self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        conns = [socket.create_connection(("127.0.0.1", host), timeout=5) for _ in range(5)]
        try:
            for i, c in enumerate(conns):
                c.sendall("conn {}\n".format(i).encode())
            for i, c in enumerate(conns):
                self.assertEqual(c.recv(100), "conn {}\n".format(i).encode())
        finally:
            for c in conns:
                c.close()

    def test_a_half_close_passes_through(self):
        reply = b"x" * 200000
        server = self.start_server(_ReplyAfterEof, reply).server_address[1]
        host = free_port()
        self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        with socket.create_connection(("127.0.0.1", host), timeout=5) as s:
            s.sendall(b"request")
            s.shutdown(socket.SHUT_WR)
            chunks = []
            while True:
                data = s.recv(65536)
                if not data:
                    break
                chunks.append(data)
        self.assertEqual(b"".join(chunks), reply + b"request")

    def test_a_stream_arrives_chunk_by_chunk(self):
        server = self.start_server(_Stream)
        server.go = threading.Event()
        host = free_port()
        self.start_forward(server.server_address[1], host)
        self.assertTrue(wait_listening(host), self.output())
        with socket.create_connection(("127.0.0.1", host), timeout=5) as s:
            self.assertEqual(s.recv(100), b"first\n")
            server.go.set()
            self.assertEqual(s.recv(100), b"second\n")

    def test_a_forward_keeps_accepting_after_failed_connections(self):
        port = free_port()
        host = free_port()
        self.start_forward(port, host)
        self.assertTrue(wait_listening(host), self.output())
        self.remove_containers()
        self.assertEqual(self.read_all(host), b"")
        self.assertTrue(self.wait_output("couldn't reach the sandbox container"), self.output())
        self.add_container(self.ws)
        self.assertEqual(self.read_all(host), b"")
        self.assertTrue(self.wait_output("connection to port {} in the sandbox failed".format(port)), self.output())
        self.serve(b"back\n", port=port)
        self.assertEqual(self.read_all(host), b"back\n")

    def test_ctrl_c_ends_open_connections_and_exits(self):
        server = self.serve()
        host = free_port()
        proc = self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        with socket.create_connection(("127.0.0.1", host), timeout=5) as s:
            s.sendall(b"ping\n")
            self.assertEqual(s.recv(100), b"ping\n")
            relays = children(proc.pid)
            self.assertTrue(relays)
            # Only the sandbox command, not its process group as a terminal would.
            os.kill(proc.pid, signal.SIGINT)
            self.assertEqual(proc.wait(3), 130)
            self.assertEqual(s.recv(100), b"")
        self.assertFalse(listening(host))
        for pid in relays:
            self.assertFalse(running(pid), pid)

    def test_ctrl_c_on_a_terminal_reports_no_failed_connections(self):
        # A terminal sends SIGINT to the whole process group, relays included.
        server = self.serve()
        host = free_port()
        proc = self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        conns = [socket.create_connection(("127.0.0.1", host), timeout=5) for _ in range(5)]
        try:
            for c in conns:
                c.sendall(b"ping\n")
                self.assertEqual(c.recv(100), b"ping\n")
            os.killpg(proc.pid, signal.SIGINT)
            self.assertEqual(proc.wait(3), 130)
        finally:
            for c in conns:
                c.close()
        self.assertNotIn("sandbox: ", self.output())

    def refuse(self, args, output_contains, env=None):
        r = self.sandbox("forward", *map(str, args), cwd=self.repo, env=env, timeout=5)
        self.assertFails(r, output_contains)
        return r

    def test_ports_that_arent_ports_are_refused(self):
        for args, bad in [(["abc"], "abc"), (["0"], "0"), (["65536"], "65536"), (["-1"], "-1"),
                          (["123456"], "123456"), (["080800"], "080800"),([""], ""), (["4387", "4387x"], "4387x"),
                          (["4387", "0"], "0")]:
            with self.subTest(args=args):
                self.refuse(args, ["'{}' {}".format(bad, NOT_A_PORT)])
        self.assertEqual(self.calls("podman"), [])

    def test_the_highest_and_lowest_ports_are_accepted_as_ports(self):
        # Neither may be bound here, so only check they aren't refused as ports.
        for p in ["1", "65535"]:
            with self.subTest(port=p):
                self.remove_containers()
                r = self.sandbox("forward", p, cwd=self.repo, timeout=5)
                self.assertNotIn(NOT_A_PORT, r.stderr)
                self.assertIn("isn't running", r.stderr)

    def test_without_a_port_or_with_too_many_it_shows_the_usage(self):
        for args in [[], ["1", "2", "3"]]:
            with self.subTest(args=args):
                self.refuse(args, ["usage: sandbox forward"])

    def test_a_host_port_in_use_is_refused(self):
        busy = self.serve(b"")
        port = free_port()
        r = self.refuse([port, busy], ["127.0.0.1:{} is already in use".format(busy),
                                       "sandbox forward {} <host-port>".format(port)])
        self.assertNotIn("Forwarding", r.stdout)
        self.assertEqual(len(listen_addresses(busy)), 1)

    def test_a_sandbox_that_isnt_running_is_refused(self):
        self.remove_containers()
        self.add_container(self.ws, status="stopped")
        self.refuse([4387], ["sandbox isn't running"])

    def test_several_containers_for_the_repo_are_refused(self):
        self.add_container(self.ws, cid="beef")
        self.refuse([4387], ["several containers are running for {}: c0ffee beef".format(self.ws)])

    def test_a_failing_podman_ps_is_refused(self):
        self.refuse([4387], ["podman ps failed"], env={"FAKE_PS_RC": "1"})

    def test_a_host_without_podman_is_refused_naming_the_docker_opt_in(self):
        path = self.path_without("devcontainer", "podman")
        self.refuse([4387], ["podman isn't installed", "--engine docker", "SANDBOX_ENGINE=docker"],
                    env={"PATH": path})
        self.assertEqual(self.calls("podman") + self.calls("docker"), [])

    def test_a_docker_forward_goes_through_docker_exec(self):
        server = self.serve(b"hi\n")
        host = free_port()
        self.start_forward("--engine", "docker", server, host)
        self.assertTrue(wait_listening(host), self.output())
        self.assertEqual(self.read_all(host), b"hi\n")
        self.assertEqual(self.calls("podman"), [])
        self.assertIn(["exec", "-i", "c0ffee", "socat", "-", "TCP:127.0.0.1:{}".format(server)],
                      self.calls("docker"))

    def test_a_docker_forward_warns_about_docker_once_before_forwarding(self):
        server = self.serve(b"hi\n")
        host = free_port()
        self.start_forward("--engine", "docker", server, host)
        self.assertTrue(wait_listening(host), self.output())
        warning, forwarding = self.output().splitlines()[:2]
        self.assertRegex(warning, r"^\[WARNING\] Docker engine: ")
        self.assertTrue(forwarding.startswith("Forwarding "), forwarding)
        self.assertEqual(self.output().count("[WARNING]"), 1)

    def test_a_podman_forward_gets_no_warning(self):
        server = self.serve(b"hi\n")
        host = free_port()
        self.start_forward(server, host)
        self.assertTrue(wait_listening(host), self.output())
        self.assertNotIn("[WARNING]", self.output())

    def test_a_docker_forward_to_a_rebuilt_sandbox_reports_it_on_the_next_connection(self):
        server = self.serve(b"hello\n")
        host = free_port()
        self.start_forward("--engine", "docker", server, host)
        self.assertTrue(wait_listening(host), self.output())
        self.remove_containers()
        self.assertEqual(self.read_all(host), b"")
        self.assertTrue(self.wait_output("couldn't reach the sandbox container"), self.output())


if __name__ == "__main__":
    unittest.main()
