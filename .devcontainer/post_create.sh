#!/bin/bash
set -e #Script fails on first failing command and returns error

#Creates shared volume for claude config 
sudo chown vscode:vscode /home/vscode/.claude

#Install needed Packages
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y just
curl -LsSf https://astral.sh/uv/install.sh | sh
