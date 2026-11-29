#!/bin/bash
# This repo's build-time setup: runs as root when the sandbox image is built,
# after the optional features in dependsOn. Install repo-specific packages here.
set -e
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y just neovim
