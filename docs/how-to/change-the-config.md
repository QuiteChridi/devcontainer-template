# Change the template config

`.devcontainer/` is mounted read-only in the sandbox, so the agent can't change it. Changes are made on the host.

## In your repo

1. On the host, edit `.devcontainer/`. Before changing mounts or `runArgs`, read [How the isolation works](../explanation/isolation.md).
2. Optionally, run `sandbox check-config .devcontainer` to run the merge checks.
3. Run `sandbox rebuild`. It recreates the container and runs the sandbox check.
4. Commit.

Your changes survive later `sandbox update` runs.

## In this template repo (with the agent's help)

The agent edits a config draft, and you review and merge it on the host:

1. On the host: `just draft`. This copies `.devcontainer/` to `.devcontainer-draft/`, which the sandbox can write.
2. Let the agent edit `.devcontainer-draft/`.
3. On the host: `just merge-draft`. It runs the merge checks, shows the diff and asks before replacing `.devcontainer/`.
4. Run `sandbox rebuild`.
