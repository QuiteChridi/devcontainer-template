#!/bin/bash
# This repo's build-time setup: runs as root when the sandbox image is built,
# after the optional features in dependsOn. Install repo-specific packages here.
set -e
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y just neovim

UV_PYTHON_INSTALL_DIR=/opt/uv-python UV_PYTHON_BIN_DIR=/usr/local/bin uv python install 3.9.25
