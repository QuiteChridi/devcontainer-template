# Choose the container engine

By default the sandbox command uses `podman` if it's installed, else `docker`. Prefer rootless Podman: see [How the isolation works](../explanation/isolation.md) for what Docker gives up.

For one command, pass `--engine` before the command:

    sandbox --engine docker claude

For all commands, set it in your shell profile:

    export SANDBOX_ENGINE=docker

`--engine` wins over `SANDBOX_ENGINE`.

Each engine has its own named volumes, where the optional features keep their config. After switching, log in again.
