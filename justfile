[doc("Tag this commit on main, once its pipeline passed, as the release vX.Y.Z, and push the tag")]
release version:
    @bin/dev release "{{version}}"

[doc("Run the merge-checks CI job on the working tree, in the job's image")]
check:
    @bin/dev check
