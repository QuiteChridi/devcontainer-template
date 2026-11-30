# Development tasks for this template repo. Run on the HOST.
# This file and bin/dev, where the tasks live, are writable from the sandbox;
# read changes to them before running them.

# Tag this commit on main, once its pipeline passed, as the release vX.Y.Z, and push the tag
release version:
    @bin/dev release "{{version}}"
