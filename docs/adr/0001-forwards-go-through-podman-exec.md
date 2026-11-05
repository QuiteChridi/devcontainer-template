# Forwards go through podman exec, not published ports

Servers the agent starts in the sandbox (lavish-axi's review server, a dev
server, a docs preview) are reachable from the host only through a forward:
`sandbox forward <port> [host-port]`, run by the developer on the host. It is a
host-side `socat` listening on `127.0.0.1:<host-port>` that runs
`podman exec -i <container> socat - TCP:127.0.0.1:<port>` for each connection.
The sandbox publishes no ports, the host-side part of the sandbox check fails
if it has any, and the container's network isn't involved.

## Why

- Only the developer opens a forward, from the host, and only while it runs.
  The agent (or a prompt injection) can't expose a sandbox service.
- Any port, at any time, without a rebuild. The host port defaults to the
  sandbox port, so links printed in the sandbox work on the host unchanged.
- Always `127.0.0.1` on the host, so unauthenticated sandbox servers never
  reach the LAN.
- Independent of the container's network, which future egress control will
  likely change.
- `podman exec` starts in under 0.3 s on the developer's host, so a connection
  per exec is fast enough. socat passes the bytes through unchanged, so
  long-lived connections (websockets, server-sent events) work like any other.

## Considered options

- **`appPort` in the template config.** Ports are fixed at container creation
  (changes need a rebuild), host ports collide across sandboxes so ports differ
  inside and out and printed links break, the devcontainers CLI ignores
  `forwardPorts`, and it relies on pasta forwarding host loopback to the
  container's loopback, which an internal network for egress control would
  likely break.
- **A browser inside the sandbox, shown over VNC or Xpra.** Better isolation
  (only pixels reach the host), but a bigger image and a clumsier experience;
  not needed under the accepted threat model.
- **Sharing the host's X11 or Wayland socket.** Breaks the sandbox.
- **The agent requesting forwards** (for example through a file in the
  workspace). Only the developer opens forwards.
- **A long-lived multiplexing tunnel.** Not needed at the measured exec
  startup time.

## Consequences

- A forward looks its container up once; after `sandbox rebuild` it fails on
  the next connection and must be restarted.
- Two sandboxes that serve the same port need different host ports
  (`sandbox forward 4387 4388`), and the developer edits the port in the link.
- The host needs `socat`, and so does the sandbox.
- What a forward lets through is recorded in the README ("Forwards and
  lavish-axi").
