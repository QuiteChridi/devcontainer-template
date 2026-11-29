# Update the template config

Bring a repo's `.devcontainer/` up to date with the template repo's `main`. `sandbox update` doesn't merge ([ADR 0003](../adr/0003-per-repo-config-is-a-local-feature.md)):

- Core and `features/` (everything but `local/`) belong to the template: they're written as the template has them. Only the `"name"` in `devcontainer.json` is kept; a new repo gets its folder name.
- `.devcontainer/local/` belongs to your repo: update creates it from the template's `skeleton/local/` (which stays in the template repo) when it's missing and never reads or changes it afterwards, even when the skeleton changes. Your changes go there: [Change the template config](change-the-config.md).

## Steps

1. Commit or stash any changes in `.devcontainer/`. `sandbox update` refuses to run otherwise.
2. On the host, in the repo, run:

       sandbox update

3. If it refuses because files outside `local/` differ from the template version (changed, added, deleted or another mode), move those changes to `local/`, commit, and run it again.
4. Read the diff it shows. Whatever is on `main` ends up running on your host, so read it even though the merge checks passed.
5. Confirm.
6. Commit, then run `sandbox rebuild` to use the new config.

To undo an update before committing:

    git checkout .devcontainer && git clean -fd .devcontainer

## Without a template version

`sandbox update` records the template commit it applied in `.devcontainer/.template-version` (the template version) and compares core and `features/` against it to find your edits. Without a template version (a repo that copied the template by hand), or when that commit is gone from the template repo, it can't tell your edits apart and offers a full replace of core and `features/`, which deletes local-only files there.

## From the old layout

A repo on the old layout (a template version but no `local/`) gets core, `features/` and `local/` from the skeleton. After writing, update prints what to do by hand:

- It names the parts of the old core that are optional features now, with the `dependsOn` entries that enable them in `local/devcontainer-feature.json`. Without them, `sandbox claude` and `sandbox agy` refuse and the tools aren't installed.
- It prints your edits to the old template version as a diff. Port them into `local/` by hand.

Then commit and run `sandbox rebuild`.

What `sandbox update` does exactly: `sandbox help --full`.
