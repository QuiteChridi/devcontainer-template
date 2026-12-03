---
status: accepted
---

# Docker is opt-in

Rootful Docker has no user namespace, so if the agent breaks out of the sandbox it is root on the host.
That makes the Docker engine a dangerous setting: like every other one, it must never be on by default.
The sandbox command used to fall back to Docker silently when Podman wasn't installed. Now it uses
Docker only when asked for with `--engine docker` or `SANDBOX_ENGINE=docker`; without Podman and without
that choice it refuses, naming both ways to opt in. Once chosen, it warns about Docker each time it
connects, like it does for every dangerous setting in effect.

This breaks Docker-only hosts that relied on the fallback: they set `SANDBOX_ENGINE=docker` once.

Rejected: keeping the silent fallback (a developer without Podman never learns what they gave up), and
a fallback with a warning (the warning comes after the choice was made for them, and is easy to read
past once it shows on every connect).

The Docker warning shows whether Docker is rootless or not: detecting rootless Docker is out of scope,
and rootless Podman stays the recommendation.
