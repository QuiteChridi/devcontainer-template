# Agent sandbox devcontainer

A devcontainer template that sandboxes AI Agents (**Claude Code** and **Antigravity `agy`**). The repo in which the sandbox is launched is mounted into the container, so the Agent can only see the repo (plus the explicitly mounted agent configuration), not the rest of your machine.
 
The repo consists of two parts of functionality: the `.devcontainer` folder, which is copied inside your repo to launch the devcontainer, and the script located at `bin/sandbox`, which is installed on your machine and provides a wrapper around the devcontainers CLI tools for ease of use.

The sandbox commands support **rootless Podman** (preferred) and **Docker** (fallback or explicit selection, including Linux and Windows/WSL2 Docker).

## Quick start (host)
    npm install -g @devcontainers/cli     # the launcher
    just install                          # run in a clone of this repo
    cd your-repo
    sandbox update                        # add the template config to your repo
    sandbox claude                        # start the sandbox, check it, run claude
    sandbox agy                           # start the sandbox, check it, run agy (unrestricted in sandbox)

Details for each step are below. The terms used here (host, sandbox, template
config, launcher, sandbox command, sandbox check, forward) are defined in
`GLOSSARY.md`.

## Setup (host)
The recommended launcher is the [devcontainers CLI](https://github.com/devcontainers/cli):

    npm install -g @devcontainers/cli

Then install the sandbox command from a clone of this repo (needs
[`just`](https://github.com/casey/just), and `python3` 3.9 or newer on the host:
the sandbox command and the development tasks are Python scripts):

    just install    # shows the diff, then copies bin/sandbox to ~/.local/bin

It's a copy, not a symlink: the installed command runs on your host for every
repo, so it must not change when a repo's files change. Rerun `just install` to
update it; it shows the diff first. To use the template in another repo, run `sandbox update` there. Nothing else
is needed in that repo; change its copy by hand on the host.

The development tasks (`just install`, `just draft`, `just merge-draft`) live
in `bin/dev`; each `justfile` recipe only calls it. Both run on your host
straight from the clone, which the sandbox can write, so read changes to them
before running `just`.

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
    sandbox exec <cmd...>  # run a command in the running sandbox (no check: sandbox up verified it)
    sandbox down      # stop and remove this repo's sandbox container(s)
    sandbox rebuild   # recreate the container, then open zsh in it
    sandbox verify    # start the sandbox and run the sandbox check
    sandbox update    # merge the template config from the template repo's main into this repo
    sandbox claude    # start the sandbox, run the sandbox check, then claude in it
    sandbox agy       # start the sandbox, run the sandbox check, then agy (--dangerously-skip-permissions)
    sandbox forward <port> [host-port]   # forward <port> in the sandbox on the host
    sandbox check-config <dir>   # run the merge checks on a folder

They work from anywhere inside a repo that has the template config. Pass `--engine podman|docker` before the subcommand (or set `SANDBOX_ENGINE=podman|docker`) to pick the container engine explicitly; otherwise `sandbox` uses `podman` if installed and falls back to `docker`.

`sandbox up` and `sandbox verify` do the same work — create or start the sandbox, run the sandbox check, exit non-zero if it fails — and differ only in name: `up` for a suite's "make it ready" step, `verify` for the check. Together with `sandbox exec` and `sandbox down` they drive the sandbox without a terminal.

A forward finds its container once, so restart it after `sandbox rebuild`. Two
sandboxes serving the same port need different host ports
(`sandbox forward 4387 4388`).

`sandbox claude` and `sandbox agy` pass their arguments on to `claude` / `agy` (with `--dangerously-skip-permissions` for `agy`) and run the sandbox check every time, refusing to start the agent if it fails. So that typing `claude` or `agy` on the host never starts it there by accident, add this to your host's `~/.zshrc` or `~/.bashrc`:

    claude() { sandbox claude "$@"; }
    agy() { sandbox agy "$@"; }

`command claude` / `command agy` still reach the host binaries if you need them. The functions only live in your host shell; inside the sandbox `claude` and `agy` are the real ones.

Whenever `sandbox` or `sandbox rebuild` creates a container, it runs the sandbox check before opening the shell: `python3 .devcontainer/check-sandbox.py` inside, then a host-side part that fails if the container has any published port. If the check fails, it says so and waits for Enter; don't start an agent until it passes. `sandbox verify` runs the check again at any time. A repo whose template config predates the Python sandbox check (no `.devcontainer/check-sandbox.py`) is refused with a hint to run `sandbox update`.

Before it starts the sandbox, `sandbox` creates `~/.gemini/GEMINI.md` (empty) and `~/.gemini/config/skills/` on the host if they're missing, so the Antigravity bind mounts don't fail on a host that never ran Antigravity.

Commit inside the sandbox, push from the host (see "Git and trackers"). One repo per sandbox.

When `podman` is used, `sandbox` expects rootless Podman and `check-sandbox.py` strictly enforces a user namespace (`uid_map`) and `vscode` workspace ownership. When `docker` is used (on Linux or Windows/WSL2, where `dockerd` typically runs rootful without user namespaces), `check-sandbox.py` prints `info  Using docker does not enforce namespace check` if no user namespace is active, while still verifying that the container runs as the non-root `vscode` user and that the workspace is writable.

## What gives the isolation
- Under Podman, the launcher passes `--userns=keep-id`, so `vscode` in the sandbox is your host user and root in the sandbox isn't root on the host. The template config has no `runArgs`; repeating that flag makes Podman refuse to start. Under Docker, `containerUser` and `remoteUser` keep commands running as the non-root `vscode` user.
- Only the workspace folder is mounted from the host (devcontainer default), plus the explicit read-only Antigravity files below.
- `~/.claude` is a named volume `claude-config`, shared by all your devcontainers on that engine (one login). Claude can read other projects' transcripts stored there; use `${devcontainerId}` in the volume name for per-project isolation. The volume is per engine: moving between Docker and Podman starts with an empty one, so you log in again.
- `~/.gemini` is a named volume `gemini-config`, also shared by all your devcontainers on that engine for Antigravity credentials and sessions (log in once per engine). On top of it, `~/.gemini/GEMINI.md` and `~/.gemini/config/skills/` are bind-mounted **read-only** from your host. `sandbox agy` launches `agy --dangerously-skip-permissions` so Antigravity runs unrestricted inside the sandbox.
- `~/.config/gh` and `~/.config/glab-cli` are named volumes `gh-config` and `glab-config`, also shared by all your devcontainers. Only these two, not all of `~/.config`: git reads `~/.config/git/config`, so a shared `~/.config` would let one sandbox change git's behaviour in all others.
- `.devcontainer/` is bind-mounted read-only, so the agent can't loosen its own container config. This mount is the only protection, so the sandbox check verifies it. To change the config, edit it by hand on the host (or via `just draft` / `just merge-draft`) and run `sandbox rebuild`.

## Other launchers
VS Code (Dev Containers extension) works, but forwards credentials by default
and `devcontainer.json` can't stop it. In the VS Code user settings, disable
`dev.containers.copyGitConfig`, SSH agent forwarding and git credential helper
forwarding. The sandbox check tells you if something leaked.

## Tests
From the repo root, on the host or in the sandbox:

    python3 -m unittest discover -s tests

They need `git`, `just` and `socat`, and no container or devcontainers CLI:
they run the sandbox command as a subprocess with fake `podman`, `docker` and
`devcontainer` (`tests/fakes/`) first on `PATH`, and the development tasks
through `just` in a temporary copy of the `justfile` and `bin/`
(`SANDBOX_TEST=1` lets both run inside a container). The tests of the sandbox check
(`tests/test_check_sandbox.py`) run only inside this repo's sandbox and are
skipped elsewhere; its mount checks also have unit tests on sample `mountinfo`
text (`tests/test_check_sandbox_units.py`) that run anywhere. Run as root, the tests of unreadable files are skipped. The
`merge-checks` CI job runs the sandbox command with Python 3.9, the oldest
Python it supports, and everything else on current Python (ADR 0002).

## Known gaps (may be adressed in the future)
- Under rootful Docker without a user namespace, root in the sandbox is root
  on the host, and `vscode` can become root with `sudo` (`post_create.sh`
  needs it). The sandbox check only reports this as `info`. Prefer rootless
  Podman.
- `.git` hooks and config (`core.hooksPath`, `core.fsmonitor`,
  `core.sshCommand`, `includeIf`, ...) are writable by the sandbox and run on
  the host when you push or run git there.
- The `gh-config` and `glab-config` volumes are shared and writable, so one
  sandbox can change `gh`/`glab` config (aliases, hosts) that the others use,
  like `claude-config` already allows for Claude settings and hooks.
  - No network firewall (allowlist): Claude can still send repo content out.
