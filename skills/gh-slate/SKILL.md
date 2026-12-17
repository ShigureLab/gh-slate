---
name: gh-slate
description: >-
   Create and maintain named dashboard comments on GitHub Issues and Pull
   Requests with gh-slate. Use for CI, review, or benchmark reports backed by
   structured data, partial updates, verification, drift repair, and cleanup.
license: MIT
metadata:
   primary-tools:
      - gh-slate
      - gh
---

# gh-slate

Use profiles and typed JSON to maintain one named dashboard comment. The CLI
owns encoding, validation, rendering, conflict checks, and publishing.

## Use the installed CLI

Choose the command prefix that matches the installation:

| Installation                                                                              | Command prefix | Platforms                            |
| ----------------------------------------------------------------------------------------- | -------------- | ------------------------------------ |
| Python CLI (`uv tool install gh-slate` from PyPI, or `uv tool install .` from a checkout) | `gh-slate ...` | Linux, macOS, Windows                |
| GitHub CLI extension (`gh extension install ShigureLab/gh-slate`)                         | `gh slate ...` | Unix environments with Bash and `uv` |

Both entrypoints expose the same commands and options. Examples below use
`gh-slate`; substitute `gh slate` when using the extension. Check the installed
entrypoint and use it consistently. An unavailable `gh slate` command does not
mean the standalone `gh-slate` CLI is missing.

```bash
# Python CLI installed with uv tool:
gh-slate --version

# GitHub CLI extension installed with gh extension:
gh slate --version
```

Installing this skill does not install the CLI. If it is missing, follow the
installation instructions in the repository
[README](https://github.com/ShigureLab/gh-slate#readme).

When authentication or runtime state is uncertain, preflight before inspecting
or mutating a target:

```bash
gh auth status
gh-slate doctor --json
```

## Definitions and context

Choose an explicit config path with `--config` or `GH_SLATE_CONFIG` and a named
`--profile`. Paths are relative to the config; there is no special directory or
config search. A profile stores schema plus one template or a JSON Pointer
`view_by` and complete `views`. Direct `--template` plus optional `--schema`
works too; it cannot combine with `--profile`.

Templates use business `data` and read-only `meta`. Apply fetches target
identity from GitHub. Offline rendering can use `--meta FILE`; absent metadata
has null host/repository/target. Store the analyzed revision and run provenance
in the data, such as `data.source` or the review tracker’s `data.current`.
Producers decide outcomes. Missing or unknown routed values fail validation.

Ordinary strings are escaped. Use `md_text`, `md_body`, `md_link`, `md_code`,
`md_codeblock`, `md_table`, `md_list`, and `md_details` to compose Markdown.
Use `{{ data.summary | md_body }}` for prose with inline code and bare HTTP(S)
URLs. Matching backtick runs delimit code in prose and HTML table cells.
URLs inside code and invalid URL-like tokens stay unlinked. Each validated URL
outside code becomes an explicit link preserving display text, query, and fragment.
Chinese punctuation, trailing sentence punctuation, and unmatched closing brackets
stay outside links. Percent-encode ambiguous punctuation that belongs to a URL ending.
Use default interpolation or `md_text` to keep backticks visible and `md_code`
or `md_codeblock` for code fields. For an existing comment, pass the updated
`--template` or `--profile` explicitly; a data-only update keeps its stored template.
Templates and schemas are public inside the managed comment. Use trusted default-branch
sources in privileged workflows and never embed credentials or private logs.

## Inspect, preview, publish

Resolve `TARGET`, `OWNER_REPO`, and a stable lowercase `NAME` from the task.
Inspect existing data and set REVISION from its revision before updates; never reverse-parse Markdown
into typed data:

```bash
gh-slate view "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --json
```

For a known field, narrow the result with `--json revision,data.findings.F17`.
Unknown paths fail, and explicit nulls remain null. Use `state export` only
when you need the complete stored definition including templates and schema.

Preview a selected profile, then use the same candidate for publishing within
the user's authorized scope:

```bash
gh-slate render "$NAME" --config boards.toml --profile review --data review.json
gh-slate render "$NAME" --template report.j2 --schema report.schema.json --data report.json --meta target.json
gh-slate apply "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --config boards.toml --profile review --data review.json --dry-run --json
gh-slate apply "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --config boards.toml --profile review --data review.json --json
```

Later full snapshots need only data. Definitions are embedded and are reloaded
only when explicitly selected, even in a new process without the original files:

```bash
gh-slate apply "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --data next.json --if-revision "$REVISION" --json
gh-slate state verify "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --json
```

## Partial updates

Use RFC 6902 operations on the data root. Prefer stable object keys such as
`/findings/F17/status` over moving array positions. Read `REVISION` from the
preceding view. Patch requires that revision and an existing instance:

```bash
gh-slate apply "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --patch patch.json --if-revision "$REVISION" --dry-run --json
gh-slate apply "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --patch patch.json --if-revision "$REVISION" --json
```

Read `changes` and `size_bytes` in the JSON preview. Data changes summarize
operations and paths. Add `--diff` for visible Markdown changes or `--full` for
candidate data, metadata, Markdown and operation values. These flags are only
for preview. Check the independent `body` and `visible` budgets before expanding
a large dashboard. If `changes.render` is the only change, inspect the diff
before publishing a new rendering.

Patch and data are mutually exclusive. A patch cannot change metadata,
controller, or definition; explicitly selecting a new profile can replace the
definition in the same apply. The full batch is validated and routed once after
all operations, so cross-view transitions can remove old fields and add the new
shape together. A failed test, stale revision, invalid schema, or unknown view
performs no write. No-op keeps revision. Use JSON output with external query
tools when needed.

## Conflicts and recovery

Use a single writer per target/name. GitHub has no server-side compare-and-swap and
concurrency groups do not guarantee FIFO event order. For a current dashboard, refetch the current resource
inside the writer. Preserve the actual
analyzed commit for reviews and benchmarks instead of relabelling older work.
See the repository [Actions examples](https://github.com/ShigureLab/gh-slate/tree/main/examples/actions)
for trusted fork reducers and single-writer publication.

For `post_write_verification_unknown`, `write_timeout_unknown`,
`write_outcome_unknown`, `repair_outcome_unknown`, or `delete_outcome_unknown`,
treat the unknown outcome as unresolved and inspect before any later write;
never blindly replay:

```bash
gh-slate list --target "$TARGET" --repo "$OWNER_REPO" --json
gh-slate view "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --json
```

Stop when the intended state is observed. If an unknown create is still absent,
one read is not proof that GitHub rejected it. Keep the outcome unresolved;
another create requires a deliberate operator decision accepting duplicate risk.
Do not turn duplicate matches into bulk cleanup.

Inspect `state verify --json` for independent `checks.visible` and
`checks.render` results. A `rerender_mismatch` means the installed renderer
cannot reproduce the stored hash. If the visible content is intact, preview
with `apply --dry-run --diff` and the observed revision. A corrupt comment
fails separately with `slate_corrupt`.

Visible drift blocks normal apply. When the user wants to discard the visible
edit, restore the saved state with the observed revision:

```bash
gh-slate repair "$NAME" --from-state --target "$TARGET" --repo "$OWNER_REPO" --if-revision "$REVISION" --json
```

Delete when requested, using the exact name:

```bash
gh-slate delete "$NAME" --target "$TARGET" --repo "$OWNER_REPO" --confirm "$NAME" --json
```

Report the confirmed action (`created`, `updated`, `unchanged`, or recovery action),
revision, and comment URL. Distinguish dry-run from
publication. For an unfamiliar flag, read installed command help; the repository
[README](https://github.com/ShigureLab/gh-slate#readme) provides runnable profiles.
