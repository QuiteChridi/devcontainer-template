# Forwards go through podman exec, not published ports

A forward is the sandbox command listening on the host's `127.0.0.1` and
running `podman exec -i <container> socat - TCP:127.0.0.1:<port>` per
connection, with the accepted connection as that exec's stdin and stdout, and
the sandbox publishes no ports (the sandbox check fails if it has any). This
way only the developer can expose a sandbox server, only to the host's
loopback, on any port without a rebuild, and independently of the container's
network, which egress control will likely change. `appPort` was rejected
because its ports are fixed at container creation, collide across sandboxes and
depend on pasta's loopback forwarding; `podman exec` starts in under 0.3 s, so
a connection per exec is fast enough.

socat runs only in the container, so the host needs no socat. The sandbox
command copies no bytes itself: the engine moves them, half-close included, so
it has no relay loop to get wrong.
