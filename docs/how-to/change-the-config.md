# Change the template config

`.devcontainer/` is mounted read-only in the sandbox, so the agent can't change it. Changes are made on the host.

## In your repo

Change your repo's sandbox only in `.devcontainer/local/`, a local devcontainer Feature that core always enables. Everything else in `.devcontainer/` belongs to the template: `sandbox update` overwrites it.

1. On the host, edit `.devcontainer/local/`. Before changing mounts, read [How the isolation works](../explanation/isolation.md).
   - `local/devcontainer-feature.json` (strict JSON: no comments, no trailing commas): optional features under `dependsOn` (paths relative to `.devcontainer/`), env vars (`containerEnv`), mounts and lifecycle hooks. Read-only bind mounts must use the string form (`type=bind,source=...,target=...,readonly`); the object form silently drops `"readonly": true`.
   - `local/sandbox-check.json`: declare each mount you add, or the sandbox check fails, and the CLIs whose git credential helper you allow ([format](../../template/local/README.md)).
   - `local/check.py` (optional): your own checks, run as part of the sandbox check.
   - `local/install.sh`: runs as root when the image is built; install packages here.
   - `local/README.md`: the same guidance, with examples.
2. Optionally, run `sandbox check-config .devcontainer` to run the merge checks.
3. Run `sandbox rebuild`. It recreates the container and runs the sandbox check.
4. Commit.

A Feature can't change the image, the user or `runArgs`, so this part of the isolation stays core's.

### Enable an optional feature

A fresh `local/` enables none of the optional features in `.devcontainer/features/`; the `description` in each one's `devcontainer-feature.json` says what it adds and what risks it might induce. `sandbox feature-list` shows which features are available and whether they are turned on. You can use `sandbox feature-enable <feature>` and `sandbox feature-disable <feature>` to enable/disable them.

You can also edit "dependsOn" in `local/devcontainer-feature.json` yourself like this:

    "dependsOn": {
        "./features/<feature>": {},
        "./features/<otherFeature>": {}
    }
