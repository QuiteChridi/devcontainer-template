# Agent sandbox devcontainer

A devcontainer template that confines a coding agent to the one repo it runs in, so it can't see the rest of the host.

## Language

**Host**:
The developer's machine that runs rootless Podman and owns the real filesystem and credentials.
_Avoid_: local, outside

**Sandbox**:
The container the agent runs in, together with the guarantees about what it can see and change.
_Avoid_: devcontainer (that's the config format), workspace, VM

**Template config**:
The spec-compliant devcontainer definition in `.devcontainer/`. It works with any launcher and says nothing specific to one.
_Avoid_: devcontainer setup

**Launcher**:
The host-side tool that turns the template config into a running sandbox and opens a shell in it. The template recommends exactly one launcher but doesn't depend on it.
_Avoid_: provider, runner, IDE

**Sandbox command**:
The host-installed `sandbox` script that drives the launcher with this template's safe defaults (always Podman) for whatever repo you're in. It isn't part of the template config; its source is `bin/sandbox` in the template repo, installed as a copy.
_Avoid_: launcher, alias, wrapper

**Locked**:
The template config's permanent state: the sandbox can read it but never modify it. There is no unlocked state; the template config is only changed from the host.
_Avoid_: read-only mode, protected, unlocked

**Config draft**:
A copy of the template config inside the workspace, where the sandbox may propose changes. It has no effect until a human reviews it on the host and merges it into the template config.
_Avoid_: staging, working copy, src config

**Template version**:
The template commit a repo's copy of the template config was last updated to, recorded by `sandbox update` in `.devcontainer/.template-version`. It is the base of the next update's three-way merge.
_Avoid_: lock file, pin

**Tracker**:
Where a repo's tickets live: GitHub Issues, GitLab Issues, or markdown files in the repo itself. Each repo picks one. The agent reads and edits tickets there with whatever rights the sandbox owner's token grants.
_Avoid_: issue system, backlog

**Sandbox check**:
The verification that the sandbox's guarantees hold. Its in-sandbox part (`.devcontainer/check-sandbox.sh`) is the launcher-agnostic way to tell whether anything leaked; its host-side part, run by the sandbox command, checks what can't be seen from inside, such as published ports.
_Avoid_: test, health check

**Forward**:
A developer-started connection from the host's `127.0.0.1` to one port inside the sandbox (`sandbox forward`), existing only while the developer runs it. The agent can't open one.
_Avoid_: port mapping, published port, tunnel

**Merge checks**:
The checks that refuse a template config which could run something on the host or change after review: anything but regular files and directories, `initializeCommand`, `\u` escapes. `sandbox check-config` runs them for `just merge-draft`, `sandbox update` and CI.
_Avoid_: sandbox check (that checks a running sandbox), safety checks, draft checks
