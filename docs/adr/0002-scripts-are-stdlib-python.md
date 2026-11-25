# Scripts are single-file, standard-library Python

The sandbox command, the sandbox check and the development tasks are Python,
one file each, standard library only; `post_create.sh` stays shell. The host
must run exactly the source the developer reviewed, and bash made that review
slow and error-prone. Compiled languages and third-party packages were rejected
because the host would then run code built or fetched from more than that file.

Only the sandbox command runs on other people's hosts, so only it supports
Python 3.9; on an older Python it simply fails. Everything else runs in the
sandbox or in this repo and uses current Python. CI runs the sandbox command on
3.9 (`SANDBOX_PYTHON`).
