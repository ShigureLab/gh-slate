# gh-slate

Manage named, data-backed dashboard comments on GitHub Issues and Pull Requests.

<p align="center">
   <a href="https://python.org/" target="_blank"><img alt="PyPI - Python Version" src="https://img.shields.io/pypi/pyversions/gh-slate?logo=python&style=flat-square"></a>
   <a href="https://pypi.org/project/gh-slate/" target="_blank"><img src="https://img.shields.io/pypi/v/gh-slate?style=flat-square" alt="pypi"></a>
   <a href="https://pypi.org/project/gh-slate/" target="_blank"><img alt="PyPI - Downloads" src="https://img.shields.io/pypi/dm/gh-slate?style=flat-square"></a>
   <a href="LICENSE"><img alt="LICENSE" src="https://img.shields.io/github/license/ShigureLab/gh-slate?style=flat-square"></a>
   <br/>
   <a href="https://github.com/astral-sh/uv"><img alt="uv" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json&style=flat-square"></a>
   <a href="https://github.com/astral-sh/ruff"><img alt="ruff" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json&style=flat-square"></a>
   <a href="https://gitmoji.dev"><img alt="Gitmoji" src="https://img.shields.io/badge/gitmoji-%20😜%20😍-FFDD67?style=flat-square"></a>
</p>

A **slate** stores its data, schema, and template in the same GitHub comment
as the dashboard. A later run can pick up where you left off using just the
target, name, and same GitHub account.

> ## Review · Changes requested
>
> `b720de65` · Quoted fields now work. Empty files were untested at this commit.
>
> | Finding                                                          | Priority | Status   | Request                                      |
> | ---------------------------------------------------------------- | -------- | -------- | -------------------------------------------- |
> | [F17](https://github.com/example/project/pull/42#discussion_r17) | P2       | open     | Cover an empty CSV file in the import tests. |
> | [F2](https://github.com/example/project/pull/42#discussion_r2)   | P1       | resolved | Keep commas inside quoted fields.            |
> | [F10](https://github.com/example/project/pull/42#discussion_r10) | P3       | resolved | Include the row number in parse errors.      |

In this [multi-round review](examples/profiles/review-tracker.json), a
[two-operation patch](examples/profiles/resolve-finding.patch.json) changes
**F17 from open to resolved**. The next review records **Approved** on
`9fa14418`. The same comment keeps all three findings and both earlier reviews.

## Install

Use Python 3.11 or newer and authenticate `gh` for the target host. Install
the [PyPI package](https://pypi.org/project/gh-slate/) on Linux, macOS, or Windows:

```bash
uv tool install gh-slate
gh-slate --help
```

On Unix systems with Bash and `uv`, you can also install the GitHub CLI extension:

```bash
gh extension install ShigureLab/gh-slate
gh slate --help
```

The examples use `gh slate`. Substitute `gh-slate` with the Python CLI. To
follow the examples with the exact CLI from this checkout, including changes
that have yet to reach PyPI, run the following and use `uv run --frozen gh-slate`
in place of `gh slate`:

```bash
git clone https://github.com/ShigureLab/gh-slate.git
cd gh-slate
uv run --frozen gh-slate --help
```

### Install the agent skill separately

The bundled skill teaches an agent the safe inspect/dry-run/mutate/verify
workflow. Installing the CLI does not install the skill, and installing the
skill does not install the CLI. With Node.js/npm available, install it through
the cross-agent `skills` CLI:

```bash
npx skills add https://github.com/ShigureLab/gh-slate --skill gh-slate
```

GitHub CLI 2.96 or newer can install the same skill through its native,
currently preview, skill command:

```bash
gh skill install ShigureLab/gh-slate gh-slate --agent codex --scope user
```

## Quick start

Run these commands from the repository root. The [example profiles](examples/profiles)
contain synthetic data. Preview the review locally without contacting GitHub.

```bash
gh slate render review --config examples/profiles/boards.toml --profile review-tracker --data examples/profiles/review-tracker.json
```

### Create a comment

Choose a test PR where you can post a comment. Replace the target below,
check your identity, then preview the new comment. Run the last command to
publish after inspecting the preview. Stop if creation fails. `--mode create`
requires a fresh slate named `review` for your account on this PR.

```bash
TARGET=https://github.com/OWNER/REPO/pull/42
gh slate doctor --json
gh slate apply review --target "$TARGET" --mode create --config examples/profiles/boards.toml --profile review-tracker --data examples/profiles/review-tracker.json --dry-run --json
gh slate apply review --target "$TARGET" --mode create --config examples/profiles/boards.toml --profile review-tracker --data examples/profiles/review-tracker.json --json
```

### Resolve F17

Read F17 and the current revision. A fresh comment starts at revision `1`.
Check the visible diff before publishing the patch. Its `test` operation
requires the finding to be open. Both patches in this walkthrough reuse the
definition stored on GitHub, so you can leave the local config and templates
behind.

```bash
gh slate view review --target "$TARGET" --json revision,data.findings.F17
gh slate apply review --target "$TARGET" --patch examples/profiles/resolve-finding.patch.json --if-revision 1 --dry-run --diff
gh slate apply review --target "$TARGET" --patch examples/profiles/resolve-finding.patch.json --if-revision 1 --json
```

### Record the next review

The last verdict still describes the commit that was reviewed. After reviewing
a new commit, explicitly record the outcome. Here the second patch archives
the previous round and records approval in the same comment. This updates a
dashboard only. It does not submit a GitHub PR review.

```bash
gh slate view review --target "$TARGET" --json revision,data.current,data.findings.F17.status
gh slate apply review --target "$TARGET" --patch examples/profiles/approve-review.patch.json --if-revision 2 --dry-run --json
gh slate apply review --target "$TARGET" --patch examples/profiles/approve-review.patch.json --if-revision 2 --json
gh slate state verify review --target "$TARGET" --json
gh slate apply review --target "$TARGET" --mode update --if-revision 3 --dry-run --json
```

Expect `verified: true`, then `action: unchanged` at revision `3`. For real
updates use the revision you inspected. If it differs from the example or
changes before publishing, read the current data and reconsider the edit.
A stale revision or a failed patch precondition leaves the comment untouched.

## Inspect just what changed

`view --json` returns the data, metadata, definition summary, and comment
identity. To read only specific fields, put a comma-separated list of object
paths after `--json`. The result keeps the original nesting and explicit
`null` values. Unknown fields fail with `json_field_invalid`. Select a whole
parent object to inspect arrays or keys containing a period or comma.

```bash
gh slate view review --target "$TARGET" --json revision,data.findings.F17
gh slate list --target "$TARGET" --json
gh slate state export review --target "$TARGET"
```

`apply --dry-run --json` reports the intended action, revision, size and
changes. Each data change names its operation and JSON Pointer path. For
the full candidate data, metadata, Markdown and operation values, add
`--full`. Plain `--dry-run` prints Markdown. Use `state export` for the
complete stored templates and schema.

`view --json` and `apply --dry-run --json` report `size_bytes` for the stored
and candidate comment respectively. Each component reports `used`, `limit`,
and `remaining` in UTF-8 or binary bytes. Check both `body` (the whole comment)
and `visible` (the Markdown) along with the independent data, schema, renderer,
state, compressed, and encoded limits. Local `render` reserves room for an
unknown controller and revision. Target previews use the exact publishable
comment, so a near-limit candidate can still fit even if local preview fails.

Add `--diff` to `apply --dry-run` for a unified diff of just the visible
Markdown. Combine it with `--json` for a `markdown_diff` field. The preview
reports `changes.render` separately from data, definition, controller, target
metadata, and view changes. A change to Markdown helpers alone can update the
render hash and advance the revision.

## Definitions and templates

Configuration is explicit: `--config FILE` overrides `GH_SLATE_CONFIG`.
There is no default directory search or config merging. File paths are relative
to the TOML file, and `--profile NAME` selects a definition:

```toml

[profiles.ci]
schema = "ci.schema.json"
template = "ci.md.j2"

[profiles.review]
schema = "review.schema.json"
view_by = "/outcome"

[profiles.review.views]
approved = "review-approved.md.j2"
changes_requested = "review-changes.md.j2"
error = "review-error.md.j2"
```

The [review tracker](examples/profiles/review-tracker.md.j2) uses one template
across rounds. The separate `review` profile above demonstrates routing with
different layouts and schema branches for `approved`, `changes_requested`, and
`error`. Missing or unknown outcomes fail before publishing.

Single-template definitions also work directly with `--template FILE` and
optional `--schema FILE`. Profile and direct definition overrides are mutually
exclusive. Pass `--profile` explicitly to reload a changed definition; normal
data updates never read local config files.

Templates receive business `data` and read-only `meta`:

```jinja2
## {{ meta.slate.name }}
{% if meta.target is not none %}
Target: {{ meta.repository.full_name | md_link(meta.target.url) }} #{{ meta.target.number }}
{% endif %}

{{ data.jobs | md_table(columns=["name", "status"]) }}
{{ data.notes | md_list }}
```

Ordinary interpolated strings are escaped. Use `md_text`, `md_body`, `md_link`, `md_code`,
`md_codeblock`, `md_table`, `md_list`, and `md_details` for composable Markdown.
Sandbox limits bound template source, loops, output, and the complete comment.
There is no include loader, filesystem access, or arbitrary Python call.

Use `md_body` for summaries, descriptions, or evidence containing dynamic bare
HTTP(S) URLs. The template does not need separate URL fields:

```json
{
   "summary": "第二轮增量审查完成，结论 APPROVE（https://github.com/redai-studio/Relax/pull/425#pullrequestreview-5466052458）："
}
```

```jinja2
{{ data.summary | md_body }}
{{ data.description | md_body }}
{{ data.evidence | md_body | md_details("Evidence") }}
```

`md_body` accepts text and creates explicit links with the original URL as the
display text, preserving its query and fragment. It reuses `md_link` validation
and escaping; `md_link` protects its display text from GitHub's automatic PR
reference shortening and GFM's nested email autolinks. Other HTML and Markdown
characters remain literal. Whitespace, angle brackets, double quotes, backticks,
and Chinese punctuation delimit URLs.
Trailing ASCII sentence punctuation (`.,;:!?'`) and unmatched closing brackets
stay outside the link; percent-encode punctuation that is part of an ambiguous
URL ending. Invalid URL-like tokens and text enclosed by matching backtick runs
are escaped inside code elements to prevent GFM from creating unintended links;
their original text, including backticks, stays visible.

This is plain-text body rendering, not arbitrary Markdown interpretation.
Default `{{ data.summary }}` and `md_text` retain their literal escaping contract;
`md_code` and `md_codeblock` retain code text without linkification. Existing
templates opt in by adding `| md_body`. For an existing comment, explicitly apply
the updated `--template FILE` or `--profile NAME`; a data-only update reuses the
stored template.

`meta` contains host, repository identity, target kind/number/node ID/URL, and
slate name. Apply obtains it from GitHub and stores the exact render snapshot.
Local render sets host/repository/target to null unless given `--meta FILE`.
Use `apply --dry-run` for a preview with real target metadata. An analyzed
commit, run ID, or timestamp belongs in `data.source`; gh-slate never replaces
it with a newer revision merely because the target changed.

## Read and recover

| Task                                             | Command                          |
| ------------------------------------------------ | -------------------------------- |
| Local or stored-state preview                    | `render`                         |
| Publish a full snapshot or RFC 6902 patch        | `apply --data` / `apply --patch` |
| Read current data, metadata, revision, and view  | `view --json`                    |
| List managed comments                            | `list --json`                    |
| Export the complete embedded definition and data | `state export`                   |
| Verify integrity and reproduce rendering         | `state verify`                   |
| Restore visible Markdown from state              | `repair --from-state`            |
| Remove one managed comment                       | `delete --confirm NAME`          |
| Check authentication and local dependencies      | `doctor`                         |

```bash
gh slate render review --target https://github.com/OWNER/REPO/pull/42
gh slate view review --target https://github.com/OWNER/REPO/pull/42 --web
gh slate repair review --target https://github.com/OWNER/REPO/pull/42 --from-state --if-revision 3 --json
gh slate delete review --target https://github.com/OWNER/REPO/pull/42 --confirm review --json
```

## Publishing guarantees

`state verify --json` checks the stored state, visible Markdown, and current
renderer independently. A corrupt comment fails with `slate_corrupt` on stderr.
For decodable comments, `checks.visible` detects edits and `checks.render`
reports whether the installed renderer reproduces the stored hash. A render
mismatch exits 2 (`rerender_mismatch`), visible drift alone exits 4, and both
checks must pass for success. If only rendering changed, preview with
`apply NAME --target URL --if-revision N --dry-run --diff` before publishing
the new rendering. Repair requires an exact reproduction.

Names are scoped to target and controller; they match
`[a-z0-9][a-z0-9._-]{0,63}` and cannot contain `--`. Default apply mode is `upsert`;
`create` rejects an existing instance and `update` rejects a missing one.

A managed comment is one state container. Decode, schema, rendering, identity,
size, drift, duplicate-name, and revision checks run before publishing. An
uncertain write response triggers readback and never automatically replays a
patch. GitHub has no atomic compare-and-swap for comments: serialize publishers
by target/name and refetch before a later update after a conflict.

Visible Markdown is a projection. Manual edits produce drift and block normal
updates; repair explicitly restores the stored projection. A state copied
to a different target cannot be adopted for publishing. Embedded state is
public to anyone who can read the comment, including template sources; keep
credentials and private logs out of it.

For automation, aggregate parallel jobs into one snapshot and publish through
one writer. Use trusted templates and reducer code in privileged workflows.
The [Actions examples](examples/actions) demonstrate current-resource refetch,
serialization, and fork-safe reduction. gh-slate publishes ordinary comments;
its local Markdown output can also feed a separate review workflow.

Use `gh slate --help` and each subcommand's `--help` for the command reference.
