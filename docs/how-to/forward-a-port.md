# Reach a server in the sandbox

The sandbox publishes no ports. To open a server running in the sandbox (a dev server, a docs preview) from the host, start a forward on the host.

1. Install `socat` on the host (for example `sudo dnf install socat`).
2. Start the server in the sandbox, listening on `127.0.0.1` or `0.0.0.0`.
3. On the host, in the repo:

       sandbox forward 8000

   The server is now at `http://127.0.0.1:8000` on the host, until you press Ctrl-C.

If port 8000 is taken on the host, give another host port:

    sandbox forward 8000 9000

Only you can start a forward; the agent can't. Why it works this way: [ADR 0001](../adr/0001-forwards-go-through-podman-exec.md).
