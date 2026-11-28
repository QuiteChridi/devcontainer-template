# Update the template config

Bring a repo's `.devcontainer/` up to date with the template repo's `main`, keeping your local changes.

1. Commit or stash any changes in `.devcontainer/`. `sandbox update` refuses to run otherwise.
2. On the host, in the repo, run:

       sandbox update

3. Read the diff it shows. Whatever is on `main` ends up running on your host, so read it even though the merge checks passed.
4. Confirm. If there are conflicts, they are left as conflict markers in `.devcontainer/`: fix them.
5. Commit, then run `sandbox rebuild` to use the new config.

To undo an update before committing:

    git checkout .devcontainer && git clean -fd .devcontainer

What `sandbox update` does exactly: `sandbox help --full`.
