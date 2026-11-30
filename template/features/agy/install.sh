#!/bin/bash
# Runs as root when the sandbox image is built. agy goes to the remote user's
# ~/.local/bin, because it updates itself there; /usr/local/bin/agy links to
# it, so it's on everyone's PATH.
set -e
su - "$_REMOTE_USER" -c 'curl -fsSL https://antigravity.google/cli/install.sh | bash'
test -x "$_REMOTE_USER_HOME/.local/bin/agy"
ln -sf "$_REMOTE_USER_HOME/.local/bin/agy" /usr/local/bin/agy
