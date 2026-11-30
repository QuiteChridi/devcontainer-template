# Coding standards

Rules for review. All are judgement calls.

## Docs

- One source of truth: each fact lives in one doc, and every other doc links to it. Flag a fact the diff writes a second time.
- Docs follow Diátaxis: each page is one type (tutorial, how-to, reference, explanation) and lives in its folder under `docs/`. Flag a page that mixes types, e.g. formats or steps in an explanation page; they go in a how-to, a reference, or the README next to the config they describe.
- A doc change points to an existing source before it adds text.
- A `GLOSSARY.md` entry says what a term is, not what it does: flag behaviour, rules and decisions in it ([docs/agents/domain.md](docs/agents/domain.md)).
- Flag every sentence the reader could lose without missing anything they need.

## Features

- An `install.sh` that pipes an installer (`curl ... | sh`) uses `set -eo pipefail` and ends by running what it installed (`uv --version`), so a broken install fails the image build.
- Features are only documented in their `devcontainer-feature.json` description. The description must state every sandbox guarrantee the feature weakens. 