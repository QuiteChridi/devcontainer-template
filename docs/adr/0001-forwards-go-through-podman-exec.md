# Forwards go through podman exec, not published ports

A forward is a host-side `socat` on `127.0.0.1` that runs
`podman exec -i <container> socat - TCP:127.0.0.1:<port>` per connection, and
the sandbox publishes no ports (the sandbox check fails if it has any). This
way only the developer can expose a sandbox server, only to the host's
loopback, on any port without a rebuild, and independently of the container's
network, which egress control will likely change. `appPort` was rejected
because its ports are fixed at container creation, collide across sandboxes and
depend on pasta's loopback forwarding; `podman exec` starts in under 0.3 s, so
a connection per exec is fast enough.
