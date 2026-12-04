# Issue tracker: GitLab

Issues and specs for this repo live as GitLab issues. Use the [`glab`](https://gitlab.com/gitlab-org/cli) CLI for all operations.

## Conventions

- **Create an issue**: `glab issue create --title "..." --description-file <file> --label state::needs-triage` (`--description-file -` reads stdin; `--no-editor` keeps it non-interactive). The label rides in this call, never in a follow-up write: an issue an agent opens on its own initiative is untriaged by definition, and a skill that publishes it already triaged passes its own label instead — `state::ready-for-agent` from `/to-spec` and `/to-tickets`, `wayfinder::map` on a map, `wayfinder::<type>` with no state on a decision ticket. `--milestone` also sets at creation.
- **Read an issue**: `glab issue view <n> --comments`; `-F json` gives a machine-readable body.
- **List issues**: `glab issue list -O json` — the long form `--output json` is unambiguous (`glab mr list` spells the same flag `-F json`, `glab label list` only accepts `--output`).
- **Comment on an issue**: `glab issue note <n> --message "..."` — GitLab calls comments "notes".
- **Apply / remove labels**: `glab issue update <n> --label "..."` / `--unlabel "..."`.
- **Assign**: `glab issue update <n> --assignee @me`; `--unassign` clears the field.
- **Milestone**: `glab issue update <n> --milestone "<title>"` — the flag takes the milestone **title**. A numeric id is accepted without an error and changes nothing.
- **Close**: `glab issue close <n>`. It takes no closing comment: post the explanation as a note first, then close.
- **Merge requests**: `glab mr create|view|note|update`, with `--draft`, `--reviewer`, `--assignee @me`, `--description-file`. GitLab calls pull requests "merge requests".
- **Raw API**, whenever no subcommand exists: `glab api <path>` with the same REST path and query, e.g. `glab api "projects/:id/issues?state=opened"` (`:id` resolves to the current project). `-X` sets the method, `-f key=value` adds a string field, `-F key=value` an inferred-type one. On `issue view` / `mr view` the same `-F json` means *output format* instead — read the subcommand's `--help` before reusing a flag.

## The two surfaces

**MRs as a request surface: no.** _(Permanent. `/triage` reads this flag and it is the mechanical reason triage never enters MR land; do not set it to `yes`.)_

- **Issues are human land.** The `state::`, `kind::` and `wayfinder::` labels and the triage state machine live here and nowhere else.
- **MRs are agent land.** Their labels are `agent::` plus the interim `taken` lease; everything else is comments and assignees. Matt's tracker vocabulary never appears on an MR, and no pipeline keys off an issue label.
- One handoff, one direction: an issue reaches `state::ready-for-agent`, an agent takes it, and the MR it opens closes that issue. Nothing flows back but the closing link.

## Labels

Scoped families (`key::value`). The mapping to the canonical role names Matt's skills speak lives in
`docs/agents/triage-labels.md`; that file is the one place the two spellings differ.

| Family | Values | Surface |
| --- | --- | --- |
| `state::` | `needs-triage`, `needs-discussion`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix` | issue |
| `kind::` | `bug`, `enhancement` | issue |
| `wayfinder::` | `map`, `research`, `prototype`, `grilling`, `task` | issue |
| `agent::` | `working`, `review`, `blocked`, `done`, `testing` | MR |
| `breaking-change` | unscoped, informational | issue or MR |
| `taken` | unscoped MR lease, merkur only | MR |

- An issue carries at most one `state::`, one `kind::` and one `wayfinder::`; an MR carries `agent::`
  and `taken`. No `agent::` on an issue; no `state::`, `kind::` or `wayfinder::` on an MR.
- **`breaking-change` and `taken` are deliberately unscoped**, because neither is a workflow step:
  `taken` is an MR lease and `breaking-change` is informational. An unscoped label never strips a
  scoped one, so they sit beside a `state::` label — every workflow step lives in `state::`.
- **A `wayfinder::` ticket never carries a `state::` label.** Tickets are decisions, not implementation work.
- **Apply state labels one at a time.** A scoped label replaces the previous one of its scope only in a
  separate write: one `--label` call naming two labels of one scope leaves both (probed 27.11.2026), so
  unlabel the old state explicitly or send the new one alone.
- `wont do` (`#dc143c`) is retired into `state::wontfix`, which keeps the colour.

### Creating the labels (detect, then create — idempotent)

`glab label create` fails with `409 Label already exists`, and a label may exist already because the
**group** provides it. So list both and create only what neither list has:

```sh
glab label list --output json | jq -r '.[].name'
ns=$(glab api projects/:id | jq -r '.namespace.kind + " " + (.namespace.id|tostring)')
case "$ns" in
  "group "*) gid=${ns#group }; glab api "groups/$gid/labels?per_page=100" | jq -r '.[].name' ;;
  *) echo "personal namespace: no group labels reach this project" ;;
esac
# then, for each name in neither list:
glab label create --name "state::needs-triage" --description "Maintainer needs to evaluate this issue"
```

- Run it twice: the second run must create nothing. That is the test that the step is idempotent.
- Never fail on an existing label; never duplicate a `::` label with an unscoped variant; never create labels at group level from a repo setup — group-level sets are the owner's decision.

## Issue rules

- **`Blocked by: #12, #15` is line 1 of the description**, present only when a blocker exists — its absence means unblocked. It *is* the dependency graph: native blocking links are unavailable on our tier (`403 Blocked issues not available for current license`).
- **Agents read issue state before starting**, including every issue named on the `Blocked by` line. An issue whose blocker is still open is not takeable, whatever the labels or the assignee say.
- **Assignment is ownership** — the permission to work and the claim on the item. There is no lease on issues.
- **A human-supervised session may label an issue `state::ready-for-agent` directly**, because the human approved it in the session: that is what `/to-spec` and `/to-tickets` do with the breakdown they just walked through.
- **An issue an autonomous agent opens on its own initiative gets no assignee and `state::needs-triage` in the create call itself**, because no human has seen it yet. The agent never sets any other state — in particular it never decides that something needs a discussion. It then stops: no branch, no MR.
- **`state::needs-discussion` is the parallel parking state to `state::needs-triage`**, and only a
  human sets it: the item needs a decision the maintainer cannot make alone, so nothing proceeds — no
  spec, no tickets, no branch, no MR. It is for repos where more than one human works. The way out is
  always the same: record the decision as a note and move the issue back to `state::needs-triage`.
- **The issue says what and why, never how.** Implementation steps, code-level design and progress belong to the MR.
- **Agents comment on an issue only when genuinely blocked on input.** One comment, `@`-mentioning the
  human who can answer it, stating what is blocked and the decision that unblocks it. While that
  question is open no reviewer is added to the MR and the work does not continue. When a human answers,
  the agent may reply in that thread until it is closed — no new comments, no status pings, and
  everything else about the implementation goes into the MR.
- Issue and MR numbers are separate sequences; a bare `#42` is ambiguous unless the surface is named.

## Milestones: one umbrella per multi-issue spec

A wayfinder map, or a spec that `/to-tickets` splits into several issues, gets a **project milestone**
carrying the spec's title, and the map issue plus its child tickets are assigned to it. The issue
stays the artifact; the milestone is the umbrella on top.

```sh
glab api -X POST "projects/:id/milestones" -f title="<spec title>" -f description="<one line>"
glab issue update <n> --milestone "<spec title>"      # title, not the numeric id
```

- Project milestones only (probed 27.11.2026): a group milestone also answers `201`, but the club
  keeps milestones per project, so a map never spans repos — and our tier has no cross-repo
  aggregation anyway.

## When a skill says "publish to the issue tracker"

Create a GitLab issue with `glab issue create`.

## When a skill says "fetch the relevant ticket"

Run `glab issue view <number> --comments`.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a single issue with **child** issues as tickets.

- **Map**: one issue labelled `wayfinder::map`, holding the *Destination* / *Notes* / *Decisions so far* / *Not yet specified* / *Out of scope* body. `glab issue create --title "..." --description-file map.md --label wayfinder::map`. Epics do not exist on our tier, so a labelled issue is the map on every tier.
- **Child ticket**: an issue whose body starts with `Blocked by: …` (when blocked), then `Part of #<map>`, then `## Question`. Label it `wayfinder::<type>` (`research`/`prototype`/`grilling`/`task`) and nothing else — no `state::` label, ever. Wire `Part of` and `Blocked by` in a second pass, once the tickets have ids: a placeholder `#<n>` auto-links to an unrelated issue.
- **Blocking** is the body line; there are no native links to add.
- **Frontier query**: the map's open issues carrying a `wayfinder::` label, unassigned, with no open issue named on their `Blocked by` line; first in map order wins.
- **Claim**: `glab issue update <n> --assignee @me`, as the session's first write, before reading the body. Unassigned means unclaimed.
- **Resolve**: `glab issue note <n> --message "<answer>"`, then `glab issue close <n>`, then append a one-line pointer to the map's *Decisions so far*.
- **Research produces no branch.** Findings are the resolution note on the ticket; an attachment only when a decision genuinely needs an artifact.
- While the fleet shares one GitLab account, run one wayfinder session at a time: claim-by-assignment cannot distinguish agents with the same identity.
