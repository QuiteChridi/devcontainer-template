# local/: this repo's sandbox changes

This folder holds this repo's sandbox changes (per-repo overrides): a local devcontainer Feature that the template's `devcontainer.json` always enables. `sandbox update` created it from the template config's `local/` and never changes it again; everything else in `.devcontainer/` belongs to the template and is overwritten on update. `.devcontainer/` is read-only in the sandbox: change this folder on the host.

`devcontainer-feature.json` is strict JSON: no comments, no trailing commas.

## Enable an optional feature

List it in `dependsOn`, with a path relative to `.devcontainer/`:

```json
"dependsOn": {
    "./features/uv-python": {}
}
```

## Packages

Install repo-specific packages in `install.sh`. It runs as root when the sandbox image is built, after the optional features in `dependsOn`.

## Env vars, mounts and lifecycle hooks

These go into `devcontainer-feature.json` too (Feature metadata), e.g.:

```json
"containerEnv": {"MY_VAR": "value"},
"postCreateCommand": "echo hello"
```

Read-only bind mounts MUST use the string form:

```json
"mounts": [
    "type=bind,source=${localEnv:HOME}/some/file,target=/home/vscode/some/file,readonly"
]
```

The object form silently drops `"readonly": true`, so the bind is writable.

Declare every mount you add in `sandbox-check.json` next to `devcontainer-feature.json`, or the sandbox check fails:

```json
{"mounts": [{"target": "/home/vscode/some/file", "type": "bind", "readonly": true}]}
```

A mount that replaces an optional feature's mount at the same target (the devcontainers CLI keeps only the last one per target) declares `"overrides": true`; the replaced declaration then no longer counts:

```json
{"mounts": [{"target": "/home/vscode/.claude", "type": "bind", "overrides": true}]}
```

For the replacement to win, the Feature must install after the one it replaces: `"installsAfter": ["./features/claude"]` in `devcontainer-feature.json`.

It also lists the CLIs whose git credential helper (`!<cli> auth git-credential`) you allow; the sandbox check fails on any other helper:

```json
"credential_helpers": ["gh"]
```

If something here weakens the sandbox's isolation, such as a writable bind of a host folder or a shared login, say so with a `"warning"`: one line naming what is exposed, under which condition, and the safer alternative. The sandbox command prints it as a `[WARNING]` line each time it connects:

```json
"warning": "~/notes is mounted writable: the agent can change it. Mount it readonly if it only reads."
```

## Your own checks

An optional `check.py` next to `devcontainer-feature.json` runs as part of the sandbox check, as a separate `python3` process. Print one line per check, `ok    <what>` or `FAIL  <what>`; a `FAIL` line or a non-zero exit fails the sandbox check.
