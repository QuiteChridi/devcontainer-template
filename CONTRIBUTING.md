# Contributing

Working on this template repo itself is a bit complicated as the agent inside the devcontainer cannot edit its own .devcontainer folder.
Thus, development tasks run on the host through `just`; see the header of `bin/dev`. To change `.devcontainer/` with an agent's help, use the config draft: [Change the template config](docs/how-to/change-the-config.md#in-this-template-repo-with-the-agents-help).

## Tests
From the repo root, on the host or in the sandbox:

    python3 -m unittest discover -s tests

They need `git`, `just` and `socat`, and no container or devcontainers CLI:
they run the sandbox command as a subprocess with fake `podman`, `docker` and
`devcontainer` (`tests/fakes/`) first on `PATH`, and the development tasks
through `just` in a temporary copy of the `justfile` and `bin/`
(`SANDBOX_TEST=1` lets both run inside a container).

The tests of the sandbox check (`tests/test_check_sandbox.py`) run only inside
this repo's sandbox and are skipped elsewhere; its mount checks also have unit
tests on sample `mountinfo` text (`tests/test_check_sandbox_units.py`) that run
anywhere. Run as root, the tests of unreadable files are skipped.

The `merge-checks` CI job runs the sandbox command with Python 3.9  and everything else on current Python.
