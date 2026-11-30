#!/usr/bin/env python3
# The claude feature's own part of the sandbox check: all Claude state,
# including the login file, stays in the claude-config volume.
import os

ok = os.environ.get("CLAUDE_CONFIG_DIR", "") == os.path.expanduser("~/.claude")
print(("ok    " if ok else "FAIL  ") + "CLAUDE_CONFIG_DIR is ~/.claude (features/claude)")
