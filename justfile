# Run on the HOST. Controls whether the dev container, and so any agent running
# in it, may modify .devcontainer/. Enforcement is SELinux on the host, so
# nothing inside the container can undo it.

dir := justfile_directory() / ".devcontainer"

# Show whether the container may modify .devcontainer/
status: _host
    #!/usr/bin/env bash
    set -euo pipefail
    label="$(ls -dZ "{{dir}}" | cut -d' ' -f1)"
    case "$(cut -d: -f3 <<<"$label")" in
      container_ro_file_t) echo ".devcontainer is locked (container: read-only)" ;;
      container_file_t)    echo ".devcontainer is unlocked (container: read-write)" ;;
      *)                   echo "Unknown state for .devcontainer: $label" ;;
    esac

# Container can read .devcontainer/ but not write it (default state)
lock: _host && status
    @chcon -R -t container_ro_file_t -l s0 "{{dir}}"

# Container can read and write .devcontainer/
unlock: _host && status
    @chcon -R -t container_file_t -l s0 "{{dir}}"

[private]
_host:
    @if [ -f /run/.containerenv ] || [ -f /.dockerenv ]; then echo "Run this on the host, not inside the container." >&2; exit 1; fi
