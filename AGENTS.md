# AGENTS.md

A devcontainer template that sandboxes coding agents (Claude Code, Antigravity `agy`) to the repo they run in (rootless Podman preferred, Docker supported; devcontainers CLI). The product is the template config in `.devcontainer/` and the host-side sandbox command `bin/sandbox`; `bin/dev` (called by the `justfile`) holds this repo's development tasks.

Documentation: see README "Documentation".

## Where commands run

You run in the sandbox. `sandbox`, `just` and `bin/dev` run on the host only; ask the developer to run them. In the sandbox:

- Sandbox check: `python3 .devcontainer/check-sandbox.py`
- Tests: `python3 -m unittest discover -s tests` (`CONTRIBUTING.md`)

## Rules

- `.devcontainer/` is read-only here by design; change it only through the config draft: the developer runs `just draft`, you edit `.devcontainer-draft/` (ask for it if missing), the developer applies it with `just merge-draft` and `sandbox rebuild`.
- Before changing mounts or `runArgs`, read `docs/explanation/isolation.md`.
- `bin/sandbox` must run on Python 3.9 (ADR 0002).
- The `justfile` and `bin/dev` run on the host at the next `just`: flag every change to them.
- Change the merge checks (`check_config` in `bin/sandbox`) test-first in `tests/test_check_config.py`.
- A new sandbox guarantee gets a `check` line in `check-sandbox.py` (one an optional feature brings goes in its `check.py`, ADR 0004), or, if only the host can see it, in `Sandbox.check_no_published_ports` in `bin/sandbox`.

## Agent skills

### Issue tracker

Issues live in GitLab Issues for schmidiandchridi-group/devcontainer-template, via `glab`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `state::` and `kind::` on issues, `wayfinder::` on decision tickets, `agent::` and the `taken` lease on MRs. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
