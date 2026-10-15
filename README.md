# Agent sandbox devcontainer

Goal: Claude Code can only see **this repo**, not the rest of your machine.
Rootless Podman only (untested with Docker).

## How to use
Copy `.devcontainer/` into a repo, reopen in container, run
`bash .devcontainer/check-sandbox.sh` once. One repo per container.
## What gives the isolation
- Only the workspace folder is mounted from the host (devcontainer default).
- `~/.claude` is a named volume `claude-config`, shared by all your devcontainers
  (one login). Claude can read other projects' transcripts stored there; use
  `${devcontainerId}` in the volume name for per-project isolation.
- `.devcontainer/` is mounted read-only, so Claude can't loosen its own container
  config. Edit it from the host, and review `git diff .devcontainer` before rebuilding.

## You must do (host side, VS Code user settings)
VS Code forwards credentials by default; `devcontainer.json` can't override this.
Disable: `dev.containers.copyGitConfig`, the SSH agent forwarding, and the git
credential helper forwarding. Commit inside the container, push from the host.
`check-sandbox.sh` tells you if something leaked.

## Not done (possible later additions)
- Network firewall (allowlist) — Claude can still send repo content out.
- `post_create.sh` cleanup of forwarded credentials plus a fail-loud check.
- `--cap-drop=ALL --security-opt=no-new-privileges` (needs `sudo` removed from
  `post_create.sh`, i.e. a Dockerfile).
- Bypass-permissions mode is not preconfigured; opt in per session with
  `claude --dangerously-skip-permissions`.
- Publish as a devcontainer template

