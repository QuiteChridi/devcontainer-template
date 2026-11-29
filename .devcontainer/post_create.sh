#!/bin/bash
set -e #Script fails on first failing command and returns error

# What the sandbox itself needs: python3 for the sandbox check, socat for
# 'sandbox forward'. Everything else is an optional feature in features/.
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3 socat
