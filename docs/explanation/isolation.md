# How the isolation works

The sandbox confines an agent to the one repo it runs in. This page explains what gives that guarantee, how it is checked, and where it falls short.

## What gives the isolation
- Under Podman, the launcher passes `--userns=keep-id`, so `vscode` in the sandbox is your host user and root in the sandbox isn't root on the host. The template config has no `runArgs`; repeating that flag makes Podman refuse to start. Under Docker, `containerUser` and `remoteUser` keep commands running as the non-root `vscode` user.
- The sandbox publishes no ports. A server in it is reachable from the host only through a forward the developer starts. 
- Only selected folders are mounted from the host.
- 
### Mounted directories
- The host-repo is mounted under `/workspaces/<repo>` and is fully writeable from the container, except for `.devcontainer/`, which is mounted read-only
- Named volume managed by the container engine, which are shared by all sandboxes and store states for different apps. Currently . 
-  `claude-config`, `gemini-config`,`gh-config` and `glab-config`
-  `~/.gemini/GEMINI.md` and `~/.gemini/config/skills/` are bind-mounted **read-only** from your host.

## The sandbox check
The sandbox check verifies that these guarantees hold in the running sandbox. Its in-sandbox part is `.devcontainer/check-sandbox.py`; its host-side part, run by the sandbox command, fails if the container has any published port.

The sandbox command runs it whenever it creates a container, and every time before `sandbox claude` or `sandbox agy` starts an agent, refusing to start the agent if it fails. `sandbox verify` runs it on demand.

Under Podman, it strictly requires a user namespace (`uid_map`) and `vscode` ownership of the workspace. Under Docker (on Linux or Windows/WSL2, where `dockerd` typically runs rootful without user namespaces), it prints `info  Using docker does not enforce namespace check` if no user namespace is active, and still verifies that the container runs as the non-root `vscode` user and that the workspace is writable.

## The merge checks
The template config runs partly on the host: the launcher reads it there. So before a new template config is accepted, the merge checks reject anything that could run something on the host or change after review:
- `initializeCommand` (the launcher runs it on the host)
- `\u` escapes that could spell it
- anything but regular files and directories, such as symlinks

`sandbox update` and `just merge-draft` run them before showing the diff; `sandbox check-config <dir>` runs them on any folder. They don't replace reading the diff.

## Known gaps
These may be addressed in the future.
- Under rootful Docker without a user namespace, root in the sandbox is root on the host.`vscode` can become root in the container with `sudo`. If the agent manages to escape the container it will be root on the host. It is also able to create root-owned scripts in shared directories (while scripts created via rootless podman will always be user owned). Prefer rootless Podman.
- `.git` hooks and config (`core.hooksPath`, `core.fsmonitor`, `core.sshCommand`, `includeIf`, ...) are writable by the sandbox and run on the host when you push or run git there.
- The `gh-config` and `glab-config` volumes are shared and writable, so one sandbox can change `gh`/`glab` config (aliases, hosts) that the others use, like `claude-config` already allows for Claude settings and hooks.
- No network firewall (allowlist): the agent can still send repo content out.
- Launchers other than the sandbox command (such as VS Code) may forward your SSH agent or git config into the container and don't run the sandbox check.
