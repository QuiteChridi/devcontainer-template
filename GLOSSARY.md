# Agent sandbox devcontainer

A devcontainer template that confines a coding agent to the one repo it runs in, so it can't see the rest of the host.

## Language

**Host**:
The developer's machine that runs rootless Podman or Docker (Linux or Windows/WSL2) and owns the real filesystem and credentials.
_Avoid_: local, outside

**Sandbox**:
The container the agent runs in, together with the guarantees about what it can see and change.
_Avoid_: devcontainer (that's the config format), workspace, VM

**Template config**:
The product: the launcher-agnostic devcontainer definition that the template repo ships.
_Avoid_: devcontainer setup, config draft

**Installed config**:
A repo's copy of the template config, the one its sandbox runs.
_Avoid_: template config (that's the product), devcontainer setup

**Release**:
A tagged version of the template repo, shipping the template config and the sandbox command under one version.
_Avoid_: main, snapshot

**Launcher**:
The host-side tool that turns the template config into a running sandbox and opens a shell in it. The template recommends exactly one launcher but doesn't depend on it.
_Avoid_: provider, runner, IDE

**Sandbox command**:
The host-installed script that drives the launcher with the template's safe defaults, for whatever repo you're in. It isn't part of the template config.
_Avoid_: launcher, alias, wrapper

**Core**:
The template-owned part of the template config, which every update overwrites.
_Avoid_: base config, master

**Optional feature**:
A template-owned devcontainer Feature that stays off until a repo turns it on in its per-repo overrides.
_Avoid_: plugin, add-on, extension

**Enabled feature**:
An optional feature that is on, either turned on in the per-repo overrides or required by another enabled feature.
_Avoid_: active, installed

**Dangerous setting**:
A choice that weakens the sandbox's isolation, such as the Docker engine or an optional feature that shares credentials with the sandbox.
_Avoid_: unsafe option, risky feature

**Per-repo overrides**:
The repo-owned part of the installed config, which the template never changes: optional features, packages, env vars, mounts and hooks.
_Avoid_: local config, customizations, overlay

**Template version**:
The release, or local checkout and commit, that a repo's installed config was last updated to.
_Avoid_: lock file, pin

**Sandbox check**:
The verification that the sandbox's guarantees hold, from inside the sandbox and, for what only the host can see, from the host.
_Avoid_: test, health check

**Forward**:
A developer-started connection from the host's loopback address to one port inside the sandbox, existing only while the developer runs it. The agent can't open one.
_Avoid_: port mapping, published port, tunnel

**Merge checks**:
The checks that refuse a template config which could run something on the host or change after review.
_Avoid_: sandbox check (that checks a running sandbox), safety checks, draft checks
