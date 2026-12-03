# Agent sandbox devcontainer

A devcontainer template that sandboxes AI agents (**Claude Code** and **Antigravity `agy`**). The repo in which the sandbox is launched is mounted into the container, so the agent can only see the repo (plus the explicitly mounted agent configuration), not the rest of your machine.

The repo has two parts: the template config in `template/`, which `sandbox update` installs into your repo's `.devcontainer/` to launch the sandbox, and `bin/sandbox` (the sandbox command), which is installed on your machine and wraps the devcontainers CLI.

## Scope
**Agents:** 
- Claude Code
- Antigravity

**Container engines:**
- rootless Podman (default and recommended)
- Docker (usually rootful, so not recommended; opt-in with `--engine docker` or `SANDBOX_ENGINE=docker`)

**Supported usage:** only through the sandbox command, which runs the sandbox check every time. Other tools that read `.devcontainer/` (such as VS Code) may forward your SSH agent or git config into the container; the security guarantees only apply to the sandbox command.

## Getting started (host)
Prerequisites:
- [devcontainers CLI](https://github.com/devcontainers/cli): `npm install -g @devcontainers/cli`
- Python 3.9 or newer

1. Install the sandbox command once, from a [release](https://github.com/QuiteChridi/devcontainer-template/tags) (replace `vX.Y.Z`), to a folder on your `PATH`:

       mkdir -p ~/.local/bin && curl -fsSL -o ~/.local/bin/sandbox https://raw.githubusercontent.com/QuiteChridi/devcontainer-template/vX.Y.Z/bin/sandbox && chmod 755 ~/.local/bin/sandbox

   From then on, `sandbox update` updates it.
2. So that typing `claude` or `agy` on the host never starts it there by accident, add this to your `~/.zshrc` or `~/.bashrc`:

       claude() { sandbox claude "$@"; }
       agy() { sandbox agy "$@"; }

3. In your repo, run `sandbox update`. It installs the latest release of the sandbox command and the template config into `.devcontainer/`, without asking; review it with `git diff` before you commit.
4. A fresh sandbox has no agent or tool. Enable the ones you need, such as `claude`, in `.devcontainer/local/devcontainer-feature.json` ([optional features](docs/how-to/change-the-config.md#enable-an-optional-feature)). Commit.
5. Run `sandbox claude` (or `sandbox agy`). The first run builds the container, runs the sandbox check, and starts the agent only if the check passes.

Commit inside the sandbox, push from the host. One repo per sandbox.

## Documentation
- Command reference: `sandbox help --full` prints what each `sandbox` command does, `sandbox help` the short version.
- How-to guides:
  - [Update the template config](docs/how-to/update-the-template.md)
  - [Change the template config](docs/how-to/change-the-config.md)
  - [Choose the container engine](docs/how-to/choose-an-engine.md)
  - [Reach a server in the sandbox](docs/how-to/forward-a-port.md)
- [How the isolation works](docs/explanation/isolation.md), including the known gaps.
- [GLOSSARY.md](GLOSSARY.md): the terms used in these docs.
- [CONTRIBUTING.md](CONTRIBUTING.md): working on this template repo, running the tests.
- [docs/adr/](docs/adr/): design decisions.
