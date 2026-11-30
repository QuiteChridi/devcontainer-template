#!/bin/bash
# Runs as root when the sandbox image is built. The SessionStart hook goes into
# a managed-settings drop-in of this container, not into ~/.claude: that is a
# volume shared by all sandboxes, which may not have lavish-axi.
set -e
npm install -g lavish-axi
mkdir -p /etc/claude-code/managed-settings.d
cat > /etc/claude-code/managed-settings.d/lavish-axi.json <<'JSON'
{"hooks": {"SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": "lavish-axi", "timeout": 10}]}]}}
JSON
