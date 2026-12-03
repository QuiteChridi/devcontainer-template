# Choose the container engine

By default the sandbox command uses `podman`; without Podman it refuses. Docker is opt-in ([ADR 0006](../adr/0006-docker-is-opt-in.md)): prefer rootless Podman, see [How the isolation works](../explanation/isolation.md) for what Docker gives up.

For one command, pass `--engine` before the command:

    sandbox --engine docker claude

For all commands, set it in your shell profile:

    export SANDBOX_ENGINE=docker

`--engine` wins over `SANDBOX_ENGINE`.

Each engine has its own named volumes, where the optional features keep their config. After switching, log in again.
