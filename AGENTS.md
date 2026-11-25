# AGENTS.md

This file provides guidance to coding agents (Claude Code, Antigravity, etc.) when working with code in this repository.

## What this repo is

A devcontainer template that sandboxes coding agents (Claude Code and Antigravity `agy`) so they can only see the repo they run in, not the rest of the host. It targets **rootless Podman** (preferred) and **Docker** (supported fallback/override, including Linux and Windows/WSL2 Docker), launched with the **devcontainers CLI**. There is no application code or build; the tests are `bash tests/check-config.sh`, `bash tests/forward-and-port-check.sh` and `bash tests/update-guard.sh` (run anywhere, also in the sandbox and CI); the "product" is the template config in `.devcontainer/`, plus the host-side sandbox command `bin/sandbox` and the development `justfile` at the repo root. See `README.md` for the full rationale and known gaps, and `GLOSSARY.md` for the terms used here (host, sandbox, template config, launcher, sandbox command, config draft, sandbox check, forward).

## Where commands run (important)

Commands split between host and sandbox, and running one in the wrong place either fails or tests nothing:

- **Inside the sandbox:** `bash .devcontainer/check-sandbox.sh` is the sandbox check. It verifies:
  - Under **Podman**: a user namespace (container root isn't host root) and a workspace owned by and writable for `vscode`.
  - Under **Docker** (`/.dockerenv`): either a user namespace or, when none is active, prints `info  Using docker does not enforce namespace check` while still requiring running as non-root `vscode` (`id -un == vscode`, `id -u != 0`) with a writable workspace.
  - Common checks: no host `~/.ssh`, no git include/sshCommand/askpass settings in any scope, only the expected host/container mounts, no forwarded SSH agent/askpass/IDE IPC/tracker tokens, no git credential helper other than exactly `gh`/`glab`, a read-only `.devcontainer`, `CLAUDE_CONFIG_DIR` set and writable, `~/.gemini` named volume writable, read-only Antigravity mounts (`~/.gemini/GEMINI.md`, `~/.gemini/config/skills`), and the tracker logins in named volumes. It exits non-zero if any check fails. It is the sandbox check's in-sandbox part; the host-side part is below.
- **On the host only:**
  - The sandbox command `sandbox` (source `bin/sandbox`, installed by `just install` as a **copy** in `~/.local/bin`; never make it a symlink).
  - **Engine selection:** prefers `podman` if installed, falls back to `docker` when `podman` isn't available, and accepts `--engine podman|docker` (before the subcommand) or `SANDBOX_ENGINE=podman|docker`.
  - **Subcommands:** `sandbox` starts the sandbox and opens zsh; `sandbox up` starts the sandbox and runs the sandbox check without opening a shell; `sandbox exec <cmd...>` runs `<cmd...>` inside the running sandbox (skips re-running the sandbox check, since `sandbox up` verified it); `sandbox down` stops and removes this repo's container(s) via `<engine> rm -f`; `sandbox claude [args]` starts it, runs the sandbox check every time, and runs `claude` in it (refuses if the check fails); `sandbox agy [args]` starts it, runs the sandbox check every time, and runs `agy --dangerously-skip-permissions` in it (refuses if the check fails); `sandbox rebuild` recreates it and opens zsh; `sandbox verify` starts it and runs the sandbox check; `sandbox check-config <dir>` runs the merge checks (works anywhere, no container or CLI needed); `sandbox update` merges `.devcontainer/` from the template repo's GitHub `main` into the repo it's run in (three-way, based on the template version in `.devcontainer/.template-version`; refuses a dirty `.devcontainer/` and the template repo itself, and a result that fails the merge checks); `sandbox forward <port> [host-port]` makes a sandbox port reachable on the host's `127.0.0.1` until Ctrl-C (host `socat` per connection running `<engine> exec ... socat`; needs no devcontainers CLI, runs no sandbox check; why: `docs/adr/0001-forwards-go-through-podman-exec.md`).
  - Before calling `devcontainer up` (`sandbox`, `up`, `rebuild`, `verify`, `claude`, `agy`), `sandbox` ensures `~/.gemini/config/skills` and `~/.gemini/GEMINI.md` exist on the host so bind mounts never fail on a fresh host.
  - It runs the sandbox check (the in-sandbox part, then its host-side part `check_no_published_ports`: the container publishes no ports) whenever it creates a container, on `sandbox up`, before every `sandbox claude` or `sandbox agy`, and in `sandbox verify`. It passes the host's git `user.name`/`user.email` for the repo into the shell, exec or agent it opens (only that one; other ways in don't get it) as `GIT_AUTHOR_*`/`GIT_COMMITTER_*` (warns if unset). It passes `--docker-path <engine>`, and refuses to run inside a container (`SANDBOX_TEST=1` skips that guard, for tests only) or without the `devcontainer` CLI. It is not part of the template config.
  - The development tasks in the root `justfile`: `install`, `draft`, `merge-draft`. Its `_host` recipe refuses to run inside a container (`/run/.containerenv` or `/.dockerenv`). It exists only in this repo; repos that copy `.devcontainer/` don't get it.

## How the isolation fits together

- `devcontainer.json` has no `runArgs`. The devcontainers CLI adds `--userns=keep-id` under Podman, and repeating it makes startup fail. Don't add it back.
- Extra mounts in `devcontainer.json`:
  - `claude-config` named volume at `~/.claude` (shared by all devcontainers on the same engine, with `CLAUDE_CONFIG_DIR` pointing there).
  - `gemini-config` named volume at `~/.gemini` (shared by all devcontainers on the same engine; holds Antigravity credentials and sessions).
  - **Read-only** bind mounts from the host for `${localEnv:HOME}/.gemini/GEMINI.md` -> `~/.gemini/GEMINI.md` and `${localEnv:HOME}/.gemini/config/skills` -> `~/.gemini/config/skills`.
  - `gh-config` and `glab-config` named volumes at `~/.config/gh` and `~/.config/glab-cli` (tracker CLI logins, also shared; never widen them to all of `~/.config`, git reads its config from there).
  - A **read-only** bind mount of `.devcontainer/` over itself. That mount is the only write protection for the template config; there is no SELinux layer any more.
- `post_create.sh` chowns the root-owned volume directories (`~/.claude`, `~/.gemini`, `~/.gemini/config`, `~/.config`, `~/.config/gh`, `~/.config/glab-cli` — without `-R` on `~/.gemini` because of the read-only submounts inside it) to `vscode`, installs `just`, `gh`, `glab`, `neovim`, `socat`, `uv`, `gh-axi`, `lavish-axi`, and the Antigravity CLI (`agy`), and adds the `gh-axi` and `lavish-axi` SessionStart hooks to the shared `claude-config` volume. It uses `sudo`, which is why `--cap-drop=ALL`/`no-new-privileges` hasn't been added yet (see `README.md` "Known gaps").
- The CLI doesn't forward credentials. Other launchers (VS Code) do unless the host's settings turn it off; the sandbox check catches leaks. Commits are made inside the sandbox and pushed from the host by default; whether the tracker token may push is the sandbox owner's choice, not a sandbox guarantee, so the sandbox check doesn't test it.

## Changing `.devcontainer/`

You can't write `.devcontainer/` from the sandbox, by design. Don't try to work around the read-only mount. Propose changes through the config draft:

1. The developer runs `just draft` on the host, which copies `.devcontainer/` to `.devcontainer-draft/` (gitignored).
2. You edit `.devcontainer-draft/`. If it doesn't exist, ask the developer to run `just draft`; don't create it yourself.
3. The developer reviews and applies it with `just merge-draft` (in Meld if installed, else `git diff`; `MERGE_DRAFT_DIFFTOOL=git|meld` forces one), then `sandbox rebuild`.

`just draft` refuses if a draft exists. `just merge-draft` replaces `.devcontainer/` with the draft, deletions included, then deletes the draft. In Meld, edits on the draft side are merged on `y` and lost otherwise; edits on the template config side are always discarded; the merge checks run again after Meld closes. The `git` mode is a coloured `git diff --no-index` that ignores the repo's `.git/config` (the sandbox can write it), so a pager like `delta` from the global config applies.

The merge refuses drafts containing `initializeCommand`, `\u` escapes, or symlinks, so don't use them. These merge checks live only in `check_config` in `bin/sandbox`; `merge-draft` runs the installed copy, `sandbox update` and CI (the `merge-checks` job in `.gitlab-ci.yml`, which also runs the tests; the GitHub mirror of `main` doesn't wait for it, so it catches mistakes, not a malicious push) run them too. Change them test-first in `tests/check-config.sh`. Changes to `bin/sandbox` reach the host only after the developer reviews them with `just install`. The root `justfile` runs on the host as soon as the developer calls `just`, so flag any change you make to it. When you add a sandbox guarantee, add a matching `check` line to `check-sandbox.sh`, or, for a guarantee about the container's outside (seen only from the host), to the host-side part in `bin/sandbox`.

## Agent skills

### Issue tracker

Issues live in GitLab Issues for schmidiandchridi-group/devcontainer-template, via `glab`. See `.agents/docs/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `.agents/docs/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `.agents/docs/domain.md`.
