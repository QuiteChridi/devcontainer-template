#!/bin/bash
set -e #Script fails on first failing command and returns error

#Creates shared volumes for config 
sudo chown vscode:vscode /home/vscode/.claude
sudo chown vscode:vscode /home/vscode/.config /home/vscode/.config/gh /home/vscode/.config/glab-cli

#Install needed Packages
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y just gh glab neovim socat
curl -LsSf https://astral.sh/uv/install.sh | sh
npm install -g gh-axi lavish-axi

#Writes the SessionStart hooks to the shared claude-config volume, so all sandboxes need gh-axi and lavish-axi
gh-axi setup hooks
lavish-axi setup hooks
