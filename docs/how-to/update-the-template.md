# Update the template config

Bring the sandbox command and a repo's `.devcontainer/` up to date with a release of the template repo: a tag `vX.Y.Z` that ships both under one version. Repos update only from releases, never from a branch. `sandbox update` doesn't merge ([ADR 0003](../adr/0003-per-repo-config-is-a-local-feature.md)):

- Core and `features/` (everything but `local/`) belong to the template: they're written as the template config has them, and edits there are overwritten. Only the `"name"` in `devcontainer.json` is kept; a new repo gets its folder name.
- `.devcontainer/local/` belongs to your repo: update creates it from the template config's `local/` when it's missing and never reads or changes it afterwards. Your changes go there: [Change the template config](change-the-config.md).

## Steps

1. Commit or stash any changes in `.devcontainer/`. `sandbox update` refuses to run otherwise.
2. On the host, in the repo, run:

       sandbox update

   It installs the highest release; `sandbox update --version vX.Y.Z` installs that one. If the release is newer than your sandbox command, it replaces the command first, then the new command writes `.devcontainer/`. It shows no diff and asks nothing; it refuses, writing nothing, if the result fails the merge checks. Run again at the same release, it writes nothing.
3. Read `git diff .devcontainer`; it runs on your host.
4. Commit, then run `sandbox rebuild` to use the new config.

To undo an update before committing:

    git checkout .devcontainer && git clean -fd .devcontainer

`.devcontainer/.template-version` records what was installed (the template version): the template repo's URL, the release and its commit. `sandbox --version` prints the sandbox command's release.

## From a template repo checkout

`sandbox update --from <checkout>` installs the sandbox command and template config of a local template repo checkout instead, as its working tree has them, uncommitted changes included. The template version then records the checkout's path, its commit and whether it had uncommitted changes, and `sandbox --version` prints `unreleased` until the next update from a release replaces the command. Use it to try a change to the template ([Change the template config](change-the-config.md#in-this-template-repo)); read `git diff` in the checkout first, since both run on your host.

What `sandbox update` does exactly: `sandbox help --full`.
