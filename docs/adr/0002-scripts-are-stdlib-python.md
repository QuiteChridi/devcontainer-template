# Scripts are single-file, standard-library Python

The sandbox command, the sandbox check, their tests and the `justfile` recipe
bodies are Python 3.9+, one file each, standard library only; `post_create.sh`
stays shell. The host must run exactly the source the developer reviewed, and
bash made that review slow and error-prone. Compiled languages (C/C++, Go,
Rust) were rejected because the host would then run a binary built from source
the sandbox can write, so review would have to cover the whole build;
third-party packages are excluded for the same reason.
