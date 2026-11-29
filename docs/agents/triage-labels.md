# Triage Labels

The skills speak in terms of five canonical triage roles and two categories; this file maps those names
to our label strings. It is the only place the two spellings differ, so the skills stay updatable from
upstream without a fork.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `state::needs-triage`     | Maintainer needs to evaluate this issue  |
| — (no upstream equivalent) | `state::needs-discussion` | Parked until a human discussion decides it (shared repos only) |
| `needs-info`               | `state::needs-info`       | Waiting on reporter for more information |
| `ready-for-agent`          | `state::ready-for-agent`  | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `state::ready-for-human`  | Requires human implementation            |
| `wontfix`                  | `state::wontfix`          | Will not be actioned                     |
| `bug`                      | `kind::bug`               | Something is broken                      |
| `enhancement`              | `kind::enhancement`       | New feature or improvement               |
| `wayfinder:map`            | `wayfinder::map`          | A map: the plan for an effort            |
| `wayfinder:<type>`         | `wayfinder::<type>`       | A decision ticket of that type           |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label
string from this table.

## Rules that follow from the mapping

- An issue carries at most one `state::`, one `kind::` and one `wayfinder::`; a `wayfinder::` ticket
  carries no `state::` label, ever.
- Apply state labels one at a time — the server's behaviour is in `docs/agents/issue-tracker.md`.
- `wont do` is retired into `state::wontfix`, which keeps the colour `#dc143c`. While both exist, use
  whichever is there — never both.
- `state::needs-discussion` parks an item until a human decides it (shared repos only); the way out is
  back to `state::needs-triage`.
- Labels are created per project, detect-then-create (`docs/agents/issue-tracker.md`).

## Labels the club adds (not Matt's)

These have no counterpart in his skill text; they are ours, and they are documented here so every
skill that names a label can point at one file.

| Label | Surface | Meaning |
| --- | --- | --- |
| `breaking-change` | issue or MR | Informational: the work breaks many parallel branches or reworks whole repositories, so it belongs in one quick fell swoop while nothing else important is in flight. |
| `taken` | MR | Shared-account lease with a server-timestamped claim note (merkur only). |
| `agent::working` / `review` / `blocked` / `done` / `testing` | MR | Pipeline state of an agent's merge request. |

`breaking-change` and `taken` are unscoped on purpose: neither is a workflow step, so they sit *beside*
a `state::` label instead of stripping it.

Edit the "Label in our tracker" column only if this repo deliberately uses a different vocabulary;
the role names on the left are how the skills talk, and a repo outside the club may keep Matt's
original unscoped names — the skills follow this file.
