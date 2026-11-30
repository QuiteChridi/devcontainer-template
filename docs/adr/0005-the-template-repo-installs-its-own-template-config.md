---
status: accepted
---

# The template repo installs its own template config

The template repo used to develop the template config in the same `.devcontainer/` its own sandbox ran
from. That folder is read-only in the sandbox, so every change went through a config draft that a human
copied in and merged on the host, and `sandbox update` needed special cases for the template repo
(a `skeleton/local/` beside its own `local/`, and refusing to run there at all). Now the template config
lives in `template/` as plain, editable files, and the template repo's `.devcontainer/` is an installed
config like any other repo's: the developer applies a change with `sandbox update --from <checkout>` on the host,
which installs that checkout's sandbox command and template config exactly as an update from a release
does. Neither path shows a diff or asks: a release is reviewed software, and for `--from` the review is
the developer reading `git diff` of the checkout before running it. That review is the isolation
guarantee for the template repo, since the agent can write `bin/sandbox` and `template/` and the next
`--from` runs them on the host. The merge checks still run on every update.

The template config and the sandbox command ship together as one release with one version, and
`sandbox update` updates the command before the installed config, so a command is never older than the
config it writes.

Rejected: a permanent, directly editable `.devcontainer-draft/` (still two copies of the product in one
repo, and the name no longer fits), and a separate verb that updates only the sandbox command (two steps
that must run in the right order).

Update overwrites core and `features/` and keeps only `local/` and the repo's `"name"`; it no longer
refuses edits to core. It still needs a clean `.devcontainer/`, so an overwritten edit is committed and
shows in `git diff` before the result is committed.
