# How the isolation works

The sandbox confines an agent to the one repo it runs in. This page explains what gives that guarantee, how it is checked, and where it falls short.

## What gives the isolation
- Under Podman, the launcher passes `--userns=keep-id`, so `vscode` in the sandbox is your host user and root in the sandbox isn't root on the host. The template config has no `runArgs`; repeating that flag makes Podman refuse to start. Under Docker, `containerUser` and `remoteUser` keep commands running as the non-root `vscode` user.
- The sandbox publishes no ports. A server in it is reachable from the host only through a forward the developer starts. 
- Only selected folders are mounted from the host.
- `.devcontainer/` is mounted read-only, so the agent can't loosen its own config.

### Mounted directories
The core mounts only the host repo at `/workspaces/<repo>`, writable except `.devcontainer/` (read-only; the sandbox check verifies it). An enabled optional feature or `local/` may add mounts, such as a named volume for a tool's login (per engine and shared by all its sandboxes) or binds from the host. The `description` in each feature's `devcontainer-feature.json` says what it mounts and what that exposes.

## Dangerous settings
A dangerous setting weakens the isolation. None is on by default, and the sandbox command warns about each one in effect every time it connects (see `sandbox help --full`).
- The Docker engine, only on request ([ADR 0006](../adr/0006-docker-is-opt-in.md)).
- An optional feature or `local/` whose `sandbox-check.json` declares a `"warning"`. Its `devcontainer-feature.json` description says what it weakens.

## The sandbox check
The sandbox check verifies that these guarantees hold in the running sandbox. Its in-sandbox part is `.devcontainer/check-sandbox.py`; its host-side part, run by the sandbox command, fails if the container has any published port.

It fails on any host mount but the repo and `.devcontainer/`, unless a `sandbox-check.json` in `local/` or an enabled feature declares it, and on any git credential helper that such a file doesn't allow. That file can allow any mount, so review it like the mount itself; the read-only `.devcontainer/` keeps the agent from writing one. A `check.py` in `local/` or an enabled feature adds checks of its own; it runs as a separate process, so it can only add failures.

The sandbox command runs it whenever it creates a container, and every time before `sandbox claude` or `sandbox agy` starts an agent, refusing to start the agent if it fails. `sandbox verify` runs it on demand.

Under Podman, it strictly requires a user namespace (`uid_map`) and `vscode` ownership of the workspace. Under Docker (on Linux or Windows/WSL2, where `dockerd` typically runs rootful without user namespaces), it prints `info  Using docker does not enforce namespace check` if no user namespace is active, and still verifies that the container runs as the non-root `vscode` user and that the workspace is writable.

## The merge checks
The template config runs partly on the host: the launcher reads it there. So before a new template config is accepted, the merge checks reject anything that could run something on the host or change after review:
- `initializeCommand` (the launcher runs it on the host)
- `\u` escapes that could spell it
- anything but regular files and directories, such as symlinks

`sandbox update` runs them on the result (`local/` included) before writing anything; `sandbox check-config <dir>` runs them on any folder.
## Known gaps
These may be addressed in the future.
- Under rootful Docker without a user namespace, root in the sandbox is root on the host.`vscode` can become root in the container with `sudo`. If the agent manages to escape the container it will be root on the host. It is also able to create root-owned scripts in shared directories (while scripts created via rootless podman will always be user owned). Prefer rootless Podman.
- `.git` hooks and config (`core.hooksPath`, `core.fsmonitor`, `core.sshCommand`, `includeIf`, ...) are writable by the sandbox and run on the host when you push or run git there.
- A feature's named volume is shared and writable, so one sandbox can change config (settings, hooks, aliases) that the others use.
- No network firewall (allowlist): the agent can still send repo content out.
- Launchers other than the sandbox command (such as VS Code) may forward your SSH agent or git config into the container and don't run the sandbox check.
