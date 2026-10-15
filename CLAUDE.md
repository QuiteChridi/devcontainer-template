# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

A devcontainer template that sandboxes Claude Code so it can only see the repo it runs in, not the rest of the host. It targets **rootless Podman**, launched with the **devcontainers CLI**. There is no application code, build, or test suite; the "product" is the template config in `.devcontainer/`, including its host-side `justfile`. See `README.md` for the full rationale and known gaps, and `CONTEXT.md` for the terms used here (host, sandbox, template config, launcher, config draft, sandbox check).

## Where commands run (important)

Commands split between host and sandbox, and running one in the wrong place either fails or tests nothing:

- **Inside the sandbox:** `bash .devcontainer/check-sandbox.sh` is the sandbox check. It verifies a user namespace (container root isn't host root), a workspace owned by and writable for `vscode`, no host `~/.ssh`/`~/.gitconfig` settings, only the expected host mounts, no forwarded SSH agent/askpass/IDE IPC, no git credential helper, a read-only `.devcontainer`, and `CLAUDE_CONFIG_DIR` set and writable. It exits non-zero if any check fails. Run it after every rebuild.
- **On the host only:** the recipes in `.devcontainer/justfile`, run through the alias `sandbox` (`just --justfile "$(git rev-parse --show-toplevel)/.devcontainer/justfile"`): `up`, `shell`, `rebuild`, `draft`, `merge-draft`. They always pass `--docker-path podman` to the CLI. The `_host` recipe refuses to run inside a container (`/run/.containerenv` or `/.dockerenv`), and `_cli` refuses if `devcontainer` isn't installed. There is deliberately no root `justfile`; don't add one or a symlink to it.

## How the isolation fits together

- `devcontainer.json` has no `runArgs`. The devcontainers CLI adds `--userns=keep-id` under Podman, and repeating it makes startup fail. Don't add it back.
- The only extra mounts are the `claude-config` named volume at `~/.claude` (shared by all devcontainers that use this template, with `CLAUDE_CONFIG_DIR` pointing there) and a **read-only** bind mount of `.devcontainer/` over itself. That mount is the only write protection for the template config; there is no SELinux layer any more.
- `post_create.sh` chowns the root-owned volume to `vscode` and installs `just` and `uv`. It uses `sudo`, which is why `--cap-drop=ALL`/`no-new-privileges` hasn't been added yet (see README "Not done").
- The CLI doesn't forward credentials. Other launchers (VS Code) do unless the host's settings turn it off; the sandbox check catches leaks. Commits are made inside the sandbox and pushed from the host.

## Changing `.devcontainer/`

You can't write `.devcontainer/` from the sandbox, by design. Don't try to work around the read-only mount. Propose changes through the config draft:

1. The developer runs `sandbox draft` on the host, which copies `.devcontainer/` to `.devcontainer-draft/` (gitignored).
2. You edit `.devcontainer-draft/`. If it doesn't exist, ask the developer to run `sandbox draft`; don't create it yourself.
3. The developer reviews and applies it with `sandbox merge-draft`, then `sandbox rebuild`.

The merge refuses drafts containing `initializeCommand`, `\u` escapes, or symlinks, so don't use them. When you add a sandbox guarantee, add a matching `check` line to `check-sandbox.sh`.
