# Features widen the sandbox check only through data

Core keeps only the sandbox machinery; Claude, gh, glab and the axi tools are
optional features, so the sandbox check can't hardcode their mounts and
credential helpers anymore. An enabled feature or `local/` widens what the
check allows only through its `sandbox-check.json` (mounts, credential
helpers). Feature-specific assertions go in an optional `check.py`, which the
check runs as a separate process: it can add failures but can't patch or skip a
core check.

Rejected: data only (every new kind of assertion needs a core schema change)
and scripts only (a script that can widen an allowlist can also suppress a
failure).

The axi features write their Claude hooks to
`/etc/claude-code/managed-settings.d/` at build time, not to the user settings:
`~/.claude` is a volume shared by all sandboxes, so a hook written there would
run in sandboxes that don't have the tool.

A mount in `sandbox-check.json` may declare `"overrides": true` to replace
another feature's declaration at the same target, as `mount-host-agent-config`
does with the login volumes of `claude` and `agy`. The devcontainers CLI keeps
only the last mount per target (verified in CLI 0.91.0), so the overriding
Feature must install after the other (`installsAfter`). Without the key, two
declarations of a target still fail, and so do two overrides of one target.
Rejected: letting the later feature in install order win (the check would have
to reimplement the CLI's install order) and having `claude` and `agy` drop
their declaration when the override is enabled (hidden coupling).
