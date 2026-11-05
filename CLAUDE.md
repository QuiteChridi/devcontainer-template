# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

A devcontainer template that sandboxes Claude Code so it can only see the repo it runs in, not the rest of the host. It targets **rootless Podman**, launched with the **devcontainers CLI**. There is no application code or build, and the only test is `bash tests/check-config.sh` (runs anywhere, also in CI); the "product" is the template config in `.devcontainer/`, plus the host-side sandbox command `bin/sandbox` and the development `justfile` at the repo root. See `README.md` for the full rationale and known gaps, and `GLOSSARY.md` for the terms used here (host, sandbox, template config, launcher, sandbox command, config draft, sandbox check).

## Where commands run (important)

Commands split between host and sandbox, and running one in the wrong place either fails or tests nothing:

- **Inside the sandbox:** `bash .devcontainer/check-sandbox.sh` is the sandbox check. It verifies a user namespace (container root isn't host root), a workspace owned by and writable for `vscode`, no host `~/.ssh`, no git include/sshCommand/askpass settings in any scope, only the expected host mounts, no forwarded SSH agent/askpass/IDE IPC/tracker tokens, no git credential helper other than exactly `gh`/`glab`, a read-only `.devcontainer`, `CLAUDE_CONFIG_DIR` set and writable, and the tracker logins in named volumes. It exits non-zero if any check fails. The sandbox command runs it automatically whenever it creates a container, and the developer can rerun it from the host with `sandbox verify`.
- **On the host only:**
  - The sandbox command `sandbox` (source `bin/sandbox`, installed by `just install` as a **copy** in `~/.local/bin`; never make it a symlink). `sandbox` starts the sandbox and opens zsh, `sandbox claude [args]` starts it, runs the sandbox check every time and runs `claude` in it (refuses if the check fails), `sandbox rebuild` recreates it and opens zsh, `sandbox verify` starts it and runs the sandbox check, `sandbox check-config <dir>` runs the merge checks (works anywhere, no container or CLI needed), `sandbox update` merges `.devcontainer/` from the template repo's GitHub `main` into the repo it's run in (three-way, based on the template version in `.devcontainer/.template-version`; refuses a dirty `.devcontainer/` and the template repo itself, and a result that fails the merge checks). Whenever it creates a container, it runs the sandbox check before opening the shell. It passes the host's git `user.name`/`user.email` for the repo into the zsh or claude it opens (only that one; other ways in don't get it) as `GIT_AUTHOR_*`/`GIT_COMMITTER_*` (warns if unset). It always passes `--docker-path podman`, and refuses to run inside a container or without the `devcontainer` CLI. It is not part of the template config.
  - The development tasks in the root `justfile`: `install`, `draft`, `merge-draft`. Its `_host` recipe refuses to run inside a container (`/run/.containerenv` or `/.dockerenv`). It exists only in this repo; repos that copy `.devcontainer/` don't get it.

## How the isolation fits together

- `devcontainer.json` has no `runArgs`. The devcontainers CLI adds `--userns=keep-id` under Podman, and repeating it makes startup fail. Don't add it back.
- The only extra mounts are the `claude-config` named volume at `~/.claude` (shared by all devcontainers that use this template, with `CLAUDE_CONFIG_DIR` pointing there), the `gh-config` and `glab-config` named volumes at `~/.config/gh` and `~/.config/glab-cli` (tracker CLI logins, also shared; never widen them to all of `~/.config`, git reads its config from there), and a **read-only** bind mount of `.devcontainer/` over itself. That mount is the only write protection for the template config; there is no SELinux layer any more.
- `post_create.sh` chowns the root-owned volumes to `vscode` and installs `just`, `gh`, `gh-axi`, `glab`, `neovim` and `uv`, and adds the `gh-axi` SessionStart hook to the shared `claude-config` volume, so every sandbox needs `gh-axi`. It uses `sudo`, which is why `--cap-drop=ALL`/`no-new-privileges` hasn't been added yet (see README "Not done").
- The CLI doesn't forward credentials. Other launchers (VS Code) do unless the host's settings turn it off; the sandbox check catches leaks. Commits are made inside the sandbox and pushed from the host by default; whether the tracker token may push is the sandbox owner's choice, not a sandbox guarantee, so the sandbox check doesn't test it.

## Changing `.devcontainer/`

You can't write `.devcontainer/` from the sandbox, by design. Don't try to work around the read-only mount. Propose changes through the config draft:

1. The developer runs `just draft` on the host, which copies `.devcontainer/` to `.devcontainer-draft/` (gitignored).
2. You edit `.devcontainer-draft/`. If it doesn't exist, ask the developer to run `just draft`; don't create it yourself.
3. The developer reviews and applies it with `just merge-draft` (in Meld if installed, else `git diff`; `MERGE_DRAFT_DIFFTOOL=git|meld` forces one), then `sandbox rebuild`.

The merge refuses drafts containing `initializeCommand`, `\u` escapes, or symlinks, so don't use them. These merge checks live only in `check_config` in `bin/sandbox`; `merge-draft` runs the installed copy, `sandbox update` and CI (`.github/workflows/merge-checks.yml`) run them too. Change them test-first in `tests/check-config.sh`. Changes to `bin/sandbox` reach the host only after the developer reviews them with `just install`. The root `justfile` runs on the host as soon as the developer calls `just`, so flag any change you make to it. When you add a sandbox guarantee, add a matching `check` line to `check-sandbox.sh`.

## Agent skills

### Issue tracker

Issues live in GitHub Issues for QuiteChridi/devcontainer-template, via `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
