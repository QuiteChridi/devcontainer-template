# Replace DevPod with the devcontainers CLI as the launcher

Status: ready-for-agent

## Problem Statement

I start my agent sandboxes with DevPod (`devpod up . --provider podman --ide none`, then `devpod ssh`, then `claude`). DevPod has been unmaintained for over a year ([loft-sh/devpod#1992](https://github.com/loft-sh/devpod/issues/1992)), so the sandbox's security depends on a tool nobody fixes. Trying the devcontainers CLI instead turned up more problems:

- With `--userns=keep-id` in the template config, the sandbox won't start. The CLI already adds that flag when it runs Podman, and Podman rejects it twice.
- A plain `devcontainer up --workspace-folder .` quietly uses whatever `docker` is on the host. On my machine that's a rootful Docker engine. The sandbox then has no user namespace (root inside is root on the host), and nothing warns me.
- The lock/unlock workflow doesn't do what it says. `just unlock` only relabels the template config with SELinux. The read-only bind mount still blocks writes, so `just status` reports "read-write" for a directory the sandbox can't write.
- The host-side `justfile` sits in the workspace, where the sandbox can rewrite it. Its recipes run on the host, so whatever the sandbox writes there runs as me.
- There's no safe way for the agent to propose changes to the template config.

The README, CLAUDE.md and the sandbox check still describe VS Code, DevPod or the SELinux layer, not how I actually work.

## Solution

- **Launcher:** the devcontainers CLI becomes the recommended **launcher**, always run with Podman.
- **Host recipes:** host-only `just` recipes wrap the CLI: `up`, `shell`, `rebuild`, plus `draft` and `merge-draft` for proposing changes. The `justfile` moves into the **locked** template config, so the sandbox can't rewrite it, and I run it through a host alias.
- **Read-only protection:** the read-only bind mount is now the only thing keeping the template config read-only. The SELinux lock/unlock/status machinery is removed.
- **Changing the template config:** the agent edits a **config draft**. I review it and merge it from the host. The merge refuses a draft that adds a command the launcher would run on the host.
- **Template config:** stays spec-compliant and launcher-agnostic. It has no `runArgs`, because the CLI supplies the uid mapping.
- **Sandbox check:** two new checks, the sandbox runs in a user namespace, and the workspace is owned by and writable for `vscode`. The existing leak checks stay, reworded to describe what leaks rather than which tool leaks it.

## User Stories

1. As the developer, I want one recipe that creates or starts my sandbox, so that I don't have to remember devcontainers CLI flags.
2. As the developer, I want one recipe that opens a zsh shell in the running sandbox, so that I can start `claude` the way I did after `devpod ssh`.
3. As the developer, I want the shell recipe not to start the sandbox implicitly, so that starting and entering stay separate, explicit steps.
4. As the developer, I want a recipe that rebuilds the sandbox from scratch, so that changes to the template config take effect.
5. As the developer, I want every launcher recipe to use Podman explicitly, so that a Docker engine on the host is never picked by accident.
6. As the developer, I want every recipe to refuse with an install hint when the devcontainers CLI isn't installed, so that a missing prerequisite doesn't show up as an obscure error.
7. As the developer, I want every recipe to refuse to run inside a container, so that I can't run host recipes in the wrong place.
8. As the developer, I want the `justfile` to live inside the locked template config, so that the sandbox can't change code that later runs on my host.
9. As the developer, I want a documented host shell alias for running that `justfile`, so that moving it out of the repo root costs me no extra typing.
10. As the developer, I want no `justfile` or symlink at the repo root, so that nothing writable by the sandbox can stand in for the real recipes.
11. As the developer, I want the recipes to find the workspace relative to the `justfile`'s own location, so that they work from any directory.
12. As the agent, I want a config draft I can edit, so that I can propose changes to the template config without being able to apply them.
13. As the developer, I want a recipe that creates the config draft as an exact copy of the current template config, so that the agent starts from what is really deployed.
14. As the developer, I want draft creation to refuse when a draft already exists, so that proposed work is never silently overwritten.
15. As the developer, I want the config draft to be gitignored, so that it's never committed or copied along with the template.
16. As the developer, I want a merge recipe that shows me the full diff between the draft and the template config, deletions included, so that I review every change before it takes effect.
17. As the developer, I want the merge to need an explicit confirmation, so that nothing reaches the template config without my approval.
18. As the developer, I want the merge to refuse any draft that contains `initializeCommand`, so that a proposed change can never make the launcher run a command on my host.
19. As the developer, I want the merge to mirror the draft exactly, deletions and renames included, so that the template config doesn't gather orphaned files nobody reviewed.
20. As the developer, I want the draft deleted after a successful merge, so that a stale draft never drifts from the template config.
21. As the developer, I want the merge to tell me to rebuild rather than rebuild automatically, so that I choose when the sandbox restarts.
22. As the developer, I want proposed `justfile` changes to show up in the merge diff like any other file, so that I can accept them knowing they will run on my host.
23. As the developer, I want the template config to need no `--userns=keep-id`, so that the devcontainers CLI can start the sandbox under Podman.
24. As a future maintainer, I want a comment in the template config explaining why there are no `runArgs`, so that nobody adds `--userns=keep-id` back and breaks startup.
25. As the developer, I want the sandbox check to fail when the sandbox has no user namespace, so that a rootful sandbox (where root inside is root on the host) is never silently accepted.
26. As the developer, I want the sandbox check to fail when the workspace isn't owned by and writable for `vscode`, so that a broken uid mapping shows up straight away instead of as permission errors later.
27. As the developer, I want the sandbox check to keep verifying that the template config is read-only, so that losing the read-only mount, now the only protection, is caught.
28. As the developer, I want the sandbox check to keep detecting forwarded SSH-agent sockets and forwarded credential env vars, whatever the launcher, so that a leak is caught no matter which tool caused it.
29. As a future maintainer, I want the leak-check comments to name what leaks (SSH agent, askpass, IDE IPC) rather than which tool leaks it, so that they stay accurate as launchers change.
30. As a new user of the template, I want the README to name the devcontainers CLI as the recommended launcher and say how to install it, so that I can get started without DevPod or VS Code.
31. As a new user of the template, I want the README to show the host workflow (alias, up, shell, run the sandbox check) and the draft-and-merge workflow, so that I know the safe way to work and to change the sandbox.
32. As a VS Code user, I want a short "other launchers" note in the README, so that I know VS Code works but forwards credentials unless I change its settings, and that the sandbox check will tell me.
33. As the developer moving from Docker to Podman, I want the README to warn that the `claude-config` volume isn't shared between engines, so that a fresh Claude login doesn't surprise me.
34. As the developer, I want the README's "Not done" list to name `.git` hooks and config as a way for the sandbox to run code on the host, so that I know the remaining gap until it gets its own spec.
35. As the developer, I want the README to keep saying "rootless Podman only", so that the template's supported setup stays explicit even though the sandbox check doesn't test for Podman.
36. As an agent working in this repo, I want CLAUDE.md to describe the new recipes, the config draft and the alias, and to drop the stale `--userns=keep-id` and SELinux claims, so that my picture of the repo matches the code.
37. As an agent working in this repo, I want CLAUDE.md to tell me to propose template config changes through the config draft, so that I never try to get around the read-only mount.

## Implementation Decisions

- **Launcher choice:** the devcontainers CLI (`@devcontainers/cli`) is the only recommended launcher. It's a host prerequisite installed globally with npm, not run through npx and not containerised. The skevetter/devpod fork and the VS Code extension weren't chosen as the recommended launcher.
- **Where the `justfile` lives:** inside the template config, so it's covered by the read-only mount. There's no root `justfile` and no symlink. The README documents a host alias that runs `just` with that `justfile`. Recipes resolve the workspace from the `justfile`'s directory.
- **Recipes:** all host-only (existing container-detection guard), and all check that the CLI is on `PATH`, printing the npm install command if it isn't.
  - `up`: the CLI's `up` for the workspace folder, with Podman as the container engine.
  - `shell`: the CLI's `exec` with zsh. It doesn't start the sandbox.
  - `rebuild`: `up` that removes the existing container first.
  - `draft`: copies the template config into the config draft. Refuses if a draft exists.
  - `merge-draft`:
    - refuses if there's no draft;
    - refuses if any file in the draft contains `initializeCommand`;
    - otherwise shows a recursive diff (additions, changes, deletions) and asks for an explicit `y`;
    - on `y`, mirrors the draft into the template config, deletions included, deletes the draft, and prints that a rebuild is needed;
    - any other answer changes nothing.
- **Removed:** the `status`, `lock` and `unlock` recipes and all SELinux relabelling. The read-only bind mount is the only protection. It's applied by the launcher on the host, and undoing it from inside would need capabilities the sandbox doesn't have. The trade-off is less defence in depth: if a merge ever removes the mount from the template config, nothing else protects it. The merge diff review and the sandbox check's read-only check stand guard instead.
- **Config draft:** lives in `.devcontainer-draft/` at the workspace root, which is listed in `.gitignore`. It's created on demand and exists only between `draft` and `merge-draft`.
- **Template config:** no `runArgs`, so no `--userns=keep-id`. The CLI adds keep-id under Podman, and specifying it again makes startup fail ([vscode-remote-release#10954](https://github.com/microsoft/vscode-remote-release/issues/10954)). This is explained in a comment. The read-only bind mount of the template config stays.
- **Sandbox check, new checks:**
  - *User namespace:* the process's uid map isn't the identity mapping, so container root isn't host root.
  - *Workspace ownership:* the workspace root is owned by `vscode` and writable by it.
- **Sandbox check, not added:** no "running under Podman" check. Rootful Podman would pass it and is still unsafe. Rootless Docker would fail it but is safe. The user-namespace and ownership checks cover the actual guarantees.
- **Sandbox check, existing checks:** kept, including the SSH-agent socket pattern that only DevPod creates in practice and the template-config read-only check. Comments are reworded to describe the leaked thing, not the launcher.
- **Docs:**
  - **README:** the devcontainers CLI and its install command, the host alias, the host workflow, the draft-and-merge workflow, and an "other launchers" paragraph (VS Code credential forwarding, with the sandbox check as the safety net). It warns that the volume isn't shared between engines and adds `.git` hooks/config to "Not done". The SELinux layer description is removed.
  - **CLAUDE.md:** matches, and tells agents to propose template config changes through the config draft.
  - Both use the glossary in GLOSSARY.md.
- **Where edits happen:** everything under the template config (the moved `justfile`, the template config comment, the sandbox check changes) has to be made on the host, the first time by hand, since the draft-and-merge workflow doesn't exist yet. The README, CLAUDE.md and `.gitignore` can be edited from inside the sandbox. The old root `justfile` is deleted from the host.

## Testing Decisions

- **One seam:** the end-to-end host workflow, with the sandbox check as the assertion for sandbox properties and recipe exit status and output for host behaviour. The repo has no other test harness. No new test seams are added.
- **What makes a good test here:** it watches the outcome a user sees (the sandbox starts or a recipe refuses, the sandbox check prints `ok` or `FAIL` and exits accordingly, the template config's contents after a merge). It doesn't inspect recipe internals or CLI arguments.
- **Cases (manual, on the host via the alias):**
  1. *Happy path:* `rebuild`, then `shell`, then the sandbox check. It exits 0 with every line `ok`, including the two new lines and the read-only check.
  2. *Wrong engine:* plain `devcontainer up --workspace-folder .` (the CLI's default `docker`, here rootful Docker), then the sandbox check. It exits non-zero with `FAIL` on the user-namespace line.
  3. *Missing CLI:* with `devcontainer` not on `PATH`, `up` refuses and prints the install hint.
  4. *Inside the sandbox:* any recipe run in the sandbox refuses with the "run this on the host" message.
  5. *Draft exists:* running `draft` twice. The second run refuses and the existing draft is unchanged.
  6. *Host command in draft:* a draft whose config contains `initializeCommand`. `merge-draft` refuses and the template config is unchanged.
  7. *Deletion mirrored:* delete a file in the draft, then `merge-draft` and confirm. The diff shows the deletion, the file is gone from the template config, and the draft is removed.
  8. *Declined merge:* `merge-draft` answered with anything other than `y`. The template config and the draft are both unchanged.
  9. *Draft writable, template config not:* from inside the sandbox, writing into the config draft succeeds, and the sandbox check still reports the template config read-only.
- **Prior art:** the existing sandbox check (`check "description" <command>` lines, non-zero exit on any failure) and the existing host-only guard in the `justfile`.

## Out of Scope

- `.git` hooks and config (`core.hooksPath`, `core.fsmonitor`, `core.sshCommand`, `includeIf`, …) as a way to run code on the host when pushing. This gets its own spec; this one only lists it under "Not done".
- Refusing `justfile` changes in a merge. They're allowed and left to the diff review.
- Refusing to start a sandbox whose template config contains `initializeCommand`. Only the merge refuses it.
- Supporting or testing DevPod, the skevetter/devpod fork, or Docker as launchers or engines.
- Uninstalling or stopping the Docker engine on the host.
- Cleaning up old DevPod workspaces or volumes on the host.
- Moving Claude state from the Docker `claude-config` volume to the Podman one.
- Pinning the devcontainers CLI version.
- The other items under "Not done" in the README (network allowlist, `--cap-drop=ALL`/`no-new-privileges`, removing `sudo` from post-create, publishing as a devcontainer template).

## Further Notes

- **This session as an example:** the session in which this spec was written was started with plain `devcontainer up` under rootful Docker (`/.dockerenv` present, identity uid map). It's the real-world example of test case 2. SELinux on that host is enforcing for both Podman and Docker (the sandbox ran as `container_t`), so the removed SELinux layer did work there. It was removed because it was redundant with the read-only mount and its unlock state was misleading.
- **Glossary:** the terms (Host, Sandbox, Template config, Launcher, Locked, Config draft, Sandbox check) are defined in GLOSSARY.md.
- **No ADR:** switching launchers is cheap to reverse, and the surprising choices (no `runArgs`, the `justfile` inside the template config) are explained next to the code.
