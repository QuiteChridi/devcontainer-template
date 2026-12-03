# Contributing

The product lives in `template/` (the template config) and `bin/sandbox` (the sandbox command). This repo's own `.devcontainer/` is an installed config like any other repo's, read-only in the sandbox, so an agent edits `template/` and `bin/sandbox` directly. To try a change, read `git diff`, then on the host:

    sandbox update --from .
    sandbox rebuild

`sandbox update --from <checkout>` installs that checkout's sandbox command and template config without a diff or a prompt, and both run on your host, so `git diff` is the review ([ADR 0005](docs/adr/0005-the-template-repo-installs-its-own-template-config.md)).

## Releases

Other repos install only releases: tags `vX.Y.Z` on GitLab, mirrored to GitHub, where `sandbox update` fetches them over HTTPS. To release a commit on `main` whose pipeline passed, check it out with a clean working tree and run on the host:

    just release X.Y.Z

It refuses a dirty tree, a commit that isn't on `main` of `origin`, a pipeline that hasn't passed (asked through `glab`) and a version that isn't above the last release; then it pushes an annotated tag.

What GitLab enforces, and what it doesn't:

- `main` is protected: no force push; Maintainers may merge and push directly (for small fixes), so a commit can reach `main` without a passing pipeline. The release is the gate, not `main`.
- A merge request can't be merged unless its pipeline passed.
- Only Maintainers may create `v*` tags.

## Tests
From the repo root, on the host or in the sandbox:

    python3 -m unittest discover -s tests

They need `git`, `just` and `socat`, and no container or devcontainers CLI:
they run the sandbox command as a subprocess with fake `podman`, `docker` and
`devcontainer` (`tests/fakes/`) first on `PATH`, and the release task through
`just` in a temporary clone with a fake `glab` (`SANDBOX_TEST=1` lets both run
inside a container).

To run the `merge-checks` CI job on your working tree, in the job's image, run
on the host (needs podman or docker):

    just check

The tests of the sandbox check (`tests/test_check_sandbox.py`) run only inside
this repo's sandbox and are skipped elsewhere. They run the installed
`.devcontainer/check-sandbox.py` against the running sandbox, so a change to
`template/` reaches them only after `sandbox update --from .` and
`sandbox rebuild`. Its mount checks also have unit
tests on sample `mountinfo` text (`tests/test_check_sandbox_units.py`) that run
anywhere. Run as root, the tests of unreadable files are skipped.

The tests run the sandbox command with `SANDBOX_PYTHON` when it is set, and
everything else on current Python. The `merge-checks` CI job and this repo's
sandbox set it to Python 3.9.25, the oldest Python the sandbox command supports
(ADR 0002).
