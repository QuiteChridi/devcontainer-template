# Agent sandbox devcontainer

Goal: Claude Code can only see **this repo**, not the rest of your machine.
Rootless Podman only (untested with Docker).

## Setup (host)
The recommended launcher is the [devcontainers CLI](https://github.com/devcontainers/cli):

    npm install -g @devcontainers/cli

Then install the sandbox command from this repo (needs
[`just`](https://github.com/casey/just)):

    just install    # shows the diff, then copies bin/sandbox to ~/.local/bin

It's a copy, not a symlink: `bin/sandbox` is writable from this repo's sandbox,
and the installed copy runs on your host for every repo. Rerun `just install`
to update it; it shows the diff first. The terms used here (host, sandbox,
template config, launcher, sandbox command, config draft, sandbox check) are
defined in `CONTEXT.md`.

To use the template in another repo, copy `.devcontainer/` into it. Nothing
else is needed there; change that copy by hand on the host.

## Daily use (host)
    sandbox           # create or start the sandbox, then open zsh in it
    sandbox rebuild   # recreate the container, then open zsh in it
    sandbox verify    # run the sandbox check in the sandbox

Both work from anywhere inside a repo that has the template config.

Whenever `sandbox` or `sandbox rebuild` creates a container, it runs the
sandbox check (`bash .devcontainer/check-sandbox.sh`) before opening the shell.
If the check fails, it says so and waits for Enter; don't start `claude` until
it passes. `sandbox verify` runs the check again at any time. Commit inside the sandbox, push from the host.
One repo per sandbox.

The sandbox command always passes `--docker-path podman`. A plain
`devcontainer up` uses whatever `docker` is on the host, which may be a rootful
engine where root in the sandbox is root on the host. The sandbox check fails
in that case. To use another engine, call the devcontainers CLI yourself and
rely on the sandbox check.

## Changing the template config (this repo)
`.devcontainer/` is read-only inside the sandbox. In this repo, change it
through a config draft, using the development tasks in the root `justfile`
(which the sandbox can edit, so read changes to it before running it):

1. `just draft` (host) copies `.devcontainer/` to `.devcontainer-draft/`
   (gitignored). It refuses if a draft already exists.
2. The agent edits `.devcontainer-draft/` inside the sandbox.
3. `just merge-draft` (host) shows the full diff and asks for `y`. On `y` it
   replaces `.devcontainer/` with the draft, deletions included, and deletes the
   draft. Then run `sandbox rebuild`.

The merge refuses a draft that contains `initializeCommand` (the launcher would
run it on the host), `\u` escapes that could spell it, or symlinks.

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
- Publish as a devcontainer template/
