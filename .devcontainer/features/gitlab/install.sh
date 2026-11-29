#!/bin/bash
# Runs as root when the sandbox image is built.
set -e
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y glab
