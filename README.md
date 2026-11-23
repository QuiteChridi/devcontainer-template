# Agent sandbox devcontainer

A devcontainer template that sandboxes AI Agents (currently only Claude Code). The repo in which the sandbox is launched is mounted into the container, so the Agent can only see the repo, not the rest of your machine.
 
The repo consists of two parts of functionality: the .devcontainer folder, which is copied inside your repo to launch the devcontainer and the scripts located under bin/sandbox which are installed on your machine and provide a wrapper arround the devcontainers cli tools for ease of use. These are fully optional

The sandbox commands use rootless Podman as a container engine. 

## Quick start (host)
    npm install -g @devcontainers/cli     # the launcher
    just install                          # run in a clone of this repo
    cd your-repo
    sandbox update                        # add the template config to your repo
    sandbox claude                        # start the sandbox, check it, run claude

Details for each step are below. The terms used here (host, sandbox, template
config, launcher, sandbox command, sandbox check, forward) are defined in
`GLOSSARY.md`.

## Setup (host)
The recommended launcher is the [devcontainers CLI](https://github.com/devcontainers/cli):

    npm install -g @devcontainers/cli

Then install the sandbox command from a clone of this repo (needs
[`just`](https://github.com/casey/just)):

    just install    # shows the diff, then copies bin/sandbox to ~/.local/bin

It's a copy, not a symlink: the installed command runs on your host for every
repo, so it must not change when a repo's files change. Rerun `just install` to
update it; it shows the diff first. To use the template in another repo, run `sandbox update` there. Nothing else
is needed in that repo; change its copy by hand on the host.

`sandbox update` clones the template repo's `main` with your host git and
merges its `.devcontainer/` into the repo you're in. It records the template
commit it applied in `.devcontainer/.template-version` (the template version)
and uses that as the base of a three-way merge the next time, so your local
changes survive. It never changes the `"name"` in `devcontainer.json`; a new
repo gets its folder name. Without a template version (a repo that copied the
template by hand) or when that commit is gone from the template repo, it offers
a full replace instead, which deletes local-only files. It refuses to run while
`.devcontainer/` has uncommitted changes, shows the full diff and asks before
writing anything. Conflicts are left as conflict markers; fix them and commit,
or undo the update with `git checkout .devcontainer && git clean -fd .devcontainer`.

Before it shows the diff, `sandbox update` runs the merge checks on the result
and refuses if they fail. They reject a `.devcontainer/` that contains
`initializeCommand` (the launcher would run it on the host), `\u` escapes that
could spell it, or symlinks. Still read the diff: whatever is on `main` ends up
running on your host. To run the merge checks on any folder yourself, use
`sandbox check-config <dir>`; it needs no container.

## Daily use (host)
    sandbox           # create or start the sandbox, then open zsh in it
    sandbox up        # create or start the sandbox and run the sandbox check
    sandbox exec <cmd...>  # run a command in the running sandbox
    sandbox down      # stop and remove this repo's sandbox container(s)
    sandbox rebuild   # recreate the container, then open zsh in it
    sandbox verify    # start the sandbox and run the sandbox check
    sandbox update    # merge the template config from the template repo's main into this repo
    sandbox claude    # start the sandbox, run the sandbox check, then claude in it
    sandbox forward <port> [host-port]   # forward <port> in the sandbox on the host
    sandbox check-config <dir>   # run the merge checks on a folder

They work from anywhere inside a repo that has the template config.

A forward finds its container once, so restart it after `sandbox rebuild`. Two
sandboxes serving the same port need different host ports
(`sandbox forward 4387 4388`).

`sandbox claude` passes its arguments on to `claude` and runs the sandbox
check every time, refusing to start `claude` if it fails. So that typing
`claude` on the host never starts it there by accident, add this to your host's
`~/.zshrc` or `~/.bashrc`:

    claude() { sandbox claude "$@"; }

`command claude` still reaches the host's `claude` if you need it. The function
only lives in your host shell; inside the sandbox `claude` is the real one.

Whenever `sandbox` or `sandbox rebuild` creates a container, it runs the
sandbox check before opening the shell: `bash .devcontainer/check-sandbox.sh`
inside, then a host-side part that fails if the container has any published
port. If the check fails, it says so and waits for Enter; don't start `claude`
until it passes. `sandbox verify` runs the check again at any time.

Commit inside the sandbox, push from the host (see "Git and trackers"). One
repo per sandbox.

The sandbox command always passes `--docker-path podman`. A plain
`devcontainer up` uses whatever `docker` is on the host, which may be a rootful
engine where root in the sandbox is root on the host. The sandbox check fails
in that case. To use another engine, call the devcontainers CLI yourself and
rely on the sandbox check.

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
- `~/.config/gh` and `~/.config/glab-cli` are named volumes `gh-config` and
  `glab-config`, also shared by all your devcontainers. Only these two, not all
  of `~/.config`: git reads `~/.config/git/config`, so a shared `~/.config`
  would let one sandbox change git's behaviour in all others.
- `.devcontainer/` is bind-mounted read-only, so Claude can't loosen its own
  container config. This mount is the only protection, so the sandbox check
  verifies it. To change the config, edit it by hand on the host and run
  `sandbox rebuild`.

## Other launchers
VS Code (Dev Containers extension) works, but forwards credentials by default
and `devcontainer.json` can't stop it. In the VS Code user settings, disable
`dev.containers.copyGitConfig`, SSH agent forwarding and git credential helper
forwarding. The sandbox check tells you if something leaked.

## Known gaps (may be adressed in the future)
- `.git` hooks and config (`core.hooksPath`, `core.fsmonitor`,
  `core.sshCommand`, `includeIf`, ...) are writable by the sandbox and run on
  the host when you push or run git there.
- The `gh-config` and `glab-config` volumes are shared and writable, so one
  sandbox can change `gh`/`glab` config (aliases, hosts) that the others use,
  like `claude-config` already allows for Claude settings and hooks.
  - No network firewall (allowlist): Claude can still send repo content out.
