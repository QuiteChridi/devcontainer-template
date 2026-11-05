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
template config, launcher, sandbox command, config draft, sandbox check,
forward) are defined in `GLOSSARY.md`.

To use the template in another repo, run `sandbox update` there. Nothing else
is needed in that repo; change its copy by hand on the host.

`sandbox update` clones this repo's `main` from GitHub with your host git and
merges its `.devcontainer/` into the repo you're in. It records the template
commit it applied in `.devcontainer/.template-version` (the template version)
and uses that as the base of a three-way merge the next time, so your local
changes survive. It never changes the `"name"` in `devcontainer.json`; a new
repo gets its folder name. Without a template version (a repo that copied the template by
hand) or when that commit is gone from the template repo, it offers a full
replace instead, which deletes local-only files. It refuses to run while
`.devcontainer/` has uncommitted changes, shows the full diff and asks before
writing anything. Conflicts are left as conflict markers; fix them and commit,
or undo the update with `git checkout .devcontainer && git clean -fd .devcontainer`.
Before it shows the diff, it runs the merge checks (see "Changing the template
config") on the result and refuses if they fail. Still read the diff: whatever
is on `main` ends up running on your host.

## Daily use (host)
    sandbox           # create or start the sandbox, then open zsh in it
    sandbox rebuild   # recreate the container, then open zsh in it
    sandbox verify    # start the sandbox and run the sandbox check
    sandbox update    # merge the template config from GitHub main into this repo
    sandbox claude    # start the sandbox, run the sandbox check, then claude in it
    sandbox forward 4387   # reach port 4387 in the sandbox on the host, until Ctrl-C

They work from anywhere inside a repo that has the template config.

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
port.
If the check fails, it says so and waits for Enter; don't start `claude` until
it passes. `sandbox verify` runs the check again at any time. Commit inside the sandbox, push from the host
(see "Git and trackers"). One repo per sandbox.

The sandbox command always passes `--docker-path podman`. A plain
`devcontainer up` uses whatever `docker` is on the host, which may be a rootful
engine where root in the sandbox is root on the host. The sandbox check fails
in that case. To use another engine, call the devcontainers CLI yourself and
rely on the sandbox check.

## Forwards and lavish-axi
Nothing in the sandbox is reachable from the host, except through a forward
you start yourself:

    sandbox forward <port> [host-port]

While it runs (Ctrl-C stops it), `127.0.0.1:<host-port>` on the host connects
to `<port>` inside the sandbox; the host port defaults to the same number. It
listens on `127.0.0.1` only, needs `socat` on the host, and starts and changes
nothing in the sandbox. Each connection goes through `podman exec`, so the
sandbox publishes no ports (the sandbox check fails if it does). The agent
can't open a forward. A forward started before `sandbox rebuild` fails on the
next connection; start it again. If the host port is taken, for example by
another sandbox's forward, pass another one (`sandbox forward 4387 4388`) and
change the port in the link. Why it works this way:
`docs/adr/0001-forwards-go-through-podman-exec.md`.

**Reviewing pages with [lavish-axi](https://github.com/kunchenguid/lavish-axi).**
Every sandbox has `lavish-axi`, with its usage data turned off
(`LAVISH_AXI_TELEMETRY=0`) and without trying to open a browser
(`LAVISH_AXI_NO_OPEN=1`). When the agent opens a page with it, it prints a
link on port 4387. Run this in a second host terminal and open the link:

    sandbox forward 4387

Your notes on the page reach the agent through `lavish-axi poll`.

**What a forward lets through.** While a forward runs, the server behind it is
reachable from every process on your host, and it has no authentication. For
lavish that means reading any file in the page's folder (dotfiles included)
and posting feedback to the agent, since its page keys are derived from the
file path. The pages are the agent's: their scripts run in your host browser
and can start downloads, open pop-ups that leave lavish's sandboxed frame, and
send blind requests to services on localhost or your LAN. `lavish-axi share`
publishes a page on the internet; it isn't blocked (the agent has `sudo` and
internet access anyway).

## Git and trackers
**Commits.** The sandbox command reads `user.name` and `user.email` from git on
the host, in the repo you're in (so repo-local and `includeIf` identities count),
and passes them as `GIT_AUTHOR_*`/`GIT_COMMITTER_*` into the zsh it opens (and
whatever runs in it, such as `claude`). Nothing else from your gitconfig gets in.
If either is unset it warns, and commits fail. Other ways into the container
(VS Code, `podman exec`, a plain `devcontainer exec`) don't get the identity. Commits
aren't signed: a signing key in the sandbox would let the agent sign as you. If
a repo needs signed commits, re-sign them on the host before pushing:
`git rebase --exec 'git commit --amend --no-edit -S' origin/main`.

**Trackers.** Tickets (for example for the mattpocock skills, set up per repo
with `/setup-matt-pocock-skills`) can live in GitHub Issues, GitLab Issues or
markdown files in the repo. `gh` and `glab` are installed; their logins live in
the named volumes `gh-config` and `glab-config`, shared by all your sandboxes,
so you log in once, inside any sandbox:

    gh auth login --with-token < token.txt     # GitHub
    glab auth login --stdin < token.txt        # GitLab (add --hostname for self-hosted)

Markdown tickets need no login.

**`gh-axi`** wraps `gh` with shorter output for agents and uses its login.
`post_create.sh` installs it and runs `gh-axi setup hooks`, which adds a
SessionStart hook to the Claude settings in the shared `claude-config` volume.

**Breaking change:** that hook reaches every sandbox as soon as one sandbox has
it, and it fails at session start in a sandbox without `gh-axi`. The same goes
for the hook `lavish-axi setup hooks` adds (see "Forwards and lavish-axi"):
it fails in a sandbox without `lavish-axi`. Run `sandbox update` and then
`sandbox rebuild` in every repo that uses this template.

**Pushing** is up to you: the sandbox checks that no credential comes from the
host, not what your token may do. The recommended default is a token that can
edit tickets but can't push, so you review and push from the host:

- GitHub: a *fine-grained* personal access token (Settings → Developer settings
  → Fine-grained tokens) for all or selected repos, with *Issues: read and write*
  and *Contents: read-only* (`gh issue` commands look up the default branch;
  read-only can't push), nothing else (*Metadata: read* is added automatically). Don't use
  `gh auth login`'s browser flow or a classic token: both can push.
- GitLab: a *group* access token (group → Settings → Access tokens), or a
  *project* access token for projects outside a group, with role *Reporter* and
  scope `api`. Reporters can manage issues but can't push. A *personal* access
  token with `api` can push through the API to every project you're a
  Developer on.

To push from inside after all, use a token that may push and run
`gh auth setup-git`; the sandbox check accepts credential helpers that are
exactly `gh` or `glab`, and nothing else.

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

If Meld is installed and a display is available, the review opens in Meld and
asks for `y` after you close it. Edits you make on the draft side are merged on
`y` and lost otherwise; edits on the template config side are always discarded.
Otherwise the review is a coloured `git diff --no-index`, so a pager such as
`delta` in your global git config applies. Git ignores the repo's `.git/config`,
which the sandbox can write. `MERGE_DRAFT_DIFFTOOL=git` or `=meld` forces one of
the two; no other tool is supported.

The merge refuses a draft that contains `initializeCommand` (the launcher would
run it on the host), `\u` escapes that could spell it, or symlinks. With Meld it
checks again after Meld closes. These merge checks live in
`sandbox check-config <dir>`. `just merge-draft` runs them from the installed
sandbox command, because the sandbox can change `bin/sandbox`; run
`just install` after changing them. `sandbox update` runs them on what it pulls,
and the `Merge checks` GitHub workflow runs them and `tests/check-config.sh` on
every push and pull request to `main`.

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
- The `gh-config` and `glab-config` volumes are shared and writable, so one
  sandbox can change `gh`/`glab` config (aliases, hosts) that the others use,
  like `claude-config` already allows for Claude settings and hooks.
- Network firewall (allowlist) - Claude can still send repo content out.
  Revisit forwards when adding one: they run `socat` inside the sandbox to
  reach its loopback, which egress control must keep working.
- The `Merge checks` workflow isn't a required status check on `main`, and
  anyone who can push can change it, so it catches mistakes but not a
  malicious push. `sandbox update` runs the merge checks itself either way.
- `post_create.sh` cleanup of forwarded credentials plus a fail-loud check.
- `--cap-drop=ALL --security-opt=no-new-privileges` (needs `sudo` removed from
  `post_create.sh`, i.e. a Dockerfile).
- Bypass-permissions mode is not preconfigured; opt in per session with
  `claude --dangerously-skip-permissions`.
- Publish as a devcontainer template/
