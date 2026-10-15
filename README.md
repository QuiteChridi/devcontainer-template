# Agent sandbox devcontainer

Goal: Claude Code can only see **this repo**, not the rest of your machine.
Rootless Podman only (untested with Docker).

## Setup (host)
The recommended launcher is the [devcontainers CLI](https://github.com/devcontainers/cli):

    npm install -g @devcontainers/cli

The host recipes live in `.devcontainer/justfile`, inside the locked template
config, so the sandbox can't rewrite code that runs on your host. There is
deliberately no `justfile` at the repo root. Add an alias to your host shell:

    alias sandbox='just --justfile "$(git rev-parse --show-toplevel)/.devcontainer/justfile"'

It works from anywhere inside the repo. The terms used here (host, sandbox,
template config, launcher, config draft, sandbox check) are defined in
`CONTEXT.md`.

## Daily use (host)
    sandbox up        # create or start the sandbox (always with Podman)
    sandbox shell     # zsh in the running sandbox; doesn't start it
    sandbox rebuild   # recreate the container, e.g. after a config change

Inside the sandbox, run `bash .devcontainer/check-sandbox.sh` after every
rebuild, then start `claude`. Commit inside the sandbox, push from the host.
One repo per sandbox.

The recipes always pass `--docker-path podman`. A plain `devcontainer up` uses
whatever `docker` is on the host, which may be a rootful engine where root in
the sandbox is root on the host. The sandbox check fails in that case.

## Changing the template config
`.devcontainer/` is read-only inside the sandbox. To change it, work through a
config draft:

1. `sandbox draft` (host) copies `.devcontainer/` to `.devcontainer-draft/`
   (gitignored). It refuses if a draft already exists.
2. The agent edits `.devcontainer-draft/` inside the sandbox.
3. `sandbox merge-draft` (host) shows the full diff and asks for `y`. On `y` it
   replaces `.devcontainer/` with the draft, deletions included, and deletes the
   draft. Then run `sandbox rebuild`.

The merge refuses a draft that contains `initializeCommand` (the launcher would
run it on the host), `\u` escapes that could spell it, or symlinks. Changes to
`justfile` are allowed, but they run on your host, so read them carefully.

## What gives the isolation
- The launcher runs Podman with `--userns=keep-id`, so `vscode` in the sandbox is
  your host user and root in the sandbox isn't root on the host. The template
  config has no `runArgs`; repeating that flag makes Podman refuse to start.
- Only the workspace folder is mounted from the host (devcontainer default).
- `~/.claude` is a named volume `claude-config`, shared by all your devcontainers
  (one login). Claude can read other projects' transcripts stored there; use
  `${devcontainerId}` in the volume name for per-project isolation. The volume
  is per engine: moving from Docker to Podman starts with an empty one, so
  you log in to Claude again.
- `.devcontainer/` is bind-mounted read-only, so Claude can't loosen its own
  container config. This mount is the only protection, so the sandbox check
  verifies it.

## Other launchers
VS Code (Dev Containers extension) works, but forwards credentials by default
and `devcontainer.json` can't stop it. In the VS Code user settings, disable
`dev.containers.copyGitConfig`, SSH agent forwarding and git credential helper
forwarding. The sandbox check tells you if something leaked.

## Not done (possible later additions)
- `.git` hooks and config (`core.hooksPath`, `core.fsmonitor`,
  `core.sshCommand`, `includeIf`, ...) are writable by the sandbox and run on
  the host when you push or run git there.
- Network firewall (allowlist) — Claude can still send repo content out.
- `post_create.sh` cleanup of forwarded credentials plus a fail-loud check.
- `--cap-drop=ALL --security-opt=no-new-privileges` (needs `sudo` removed from
  `post_create.sh`, i.e. a Dockerfile).
- Bypass-permissions mode is not preconfigured; opt in per session with
  `claude --dangerously-skip-permissions`.
- Publish as a devcontainer template
