# Development tasks for this template repo. Run on the HOST.
# This file and bin/dev, where the tasks live, are writable from the sandbox;
# read changes to them before running them.
# They are not part of the template config, so repos that copy .devcontainer/ don't get them.

# Copy the sandbox command to ~/.local/bin after showing what changes
install:
    @bin/dev install

# Copy the template config into the config draft, where the sandbox may edit it
draft:
    @bin/dev draft

# Review the config draft and, on confirmation, make it the template config
merge-draft:
    @bin/dev merge-draft
