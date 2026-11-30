#!/bin/bash
# Runs as root when the sandbox image is built. The SessionStart hook goes into
# a managed-settings drop-in of this container, not into ~/.claude: that is a
# volume shared by all sandboxes, which may not have gh-axi.
set -e
npm install -g gh-axi
mkdir -p /etc/claude-code/managed-settings.d
cat > /etc/claude-code/managed-settings.d/github-axi.json <<'JSON'
{"hooks": {"SessionStart": [{"matcher": "", "hooks": [{"type": "command", "command": "gh-axi", "timeout": 10}]}]}}
JSON
