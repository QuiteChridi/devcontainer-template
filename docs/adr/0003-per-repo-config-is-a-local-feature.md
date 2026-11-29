# Per-repo config is a local Feature; core is template-owned

Repos changed the template config in place, so `sandbox update` had to
three-way merge, and the merges kept conflicting. Now core and the optional
features in `.devcontainer/features/` belong to the template, and
`sandbox update` overwrites them. A repo's changes live in
`.devcontainer/local/`, a local devcontainer Feature that core always lists; it
enables optional features through `dependsOn`. This is spec-native and inside
`.devcontainer/`, so any launcher works, and the read-only mount, the config
draft and the merge checks cover it too.

Rejected: a committed `devcontainer.json` generated from core plus overrides
(needs a regeneration step, can drift) and merging at launch with
`--override-config` (only the sandbox command would see the result).

A Feature can't set the image, the users or `runArgs`, so per-repo config can't
weaken those parts of the isolation. Read-only mounts in a Feature must use the
string form (`...,readonly`): a host probe (2026-11-28, Podman, devcontainers
CLI 0.90.0) showed the object form ignores `"readonly": true`.
