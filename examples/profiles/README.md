# CI, review, and benchmark profiles

This directory is an example location, with no special discovery behavior.
Select `boards.toml` explicitly. All referenced paths are relative to that file.

## Track a review across rounds

Copy the `[profiles.review-tracker]` section of [boards.toml](boards.toml),
[review-tracker.schema.json](review-tracker.schema.json), and
[review-tracker.md.j2](review-tracker.md.j2) into the same directory.
Start with [review-tracker.json](review-tracker.json). Replace the example
commits, discussion links, and review text before using it on your PR.

```bash
gh slate render review --config examples/profiles/boards.toml --profile review-tracker --data examples/profiles/review-tracker.json
```

- `current` records the last review's commit, outcome, and summary. The
  producer chooses `changes_requested`, `approved`, or `error`. The template
  shows the first eight characters of the stored commit and uses `md_body`
  for links in a summary.
- `findings` is keyed by stable IDs. The template shows open findings
  first, with natural order within each group. Text priorities such as
  `P1` keep the table compact. Put lengthy evidence in the linked discussion.
- [resolve-finding.patch.json](resolve-finding.patch.json) checks that F17
  is open and changes only its status. Resolving the last finding preserves
  the verdict for the commit that was reviewed.
- [approve-review.patch.json](approve-review.patch.json) moves `current` to
  the end of `history` and records the next review. The schema rejects
  approval while any finding is open. Earlier rounds appear in a collapsed
  section and still count toward the comment size.

Follow the [quick start](../../README.md#quick-start) to publish these updates.
Read `revision` before each edit. Check `changes` and `size_bytes` in
`apply --dry-run --json`, or add `--full` for the complete candidate.

## Route a single review by outcome

The `review` profile maps `data.outcome` to three different page layouts. The
producer supplies `approved`, `changes_requested`, or `error`. An execution
error never falls back to the approval template. The schema rejects leftover
fields from another outcome, while templates handle local optional sections.

Preview each synthetic example from the repository root:

```bash
gh slate render review --config examples/profiles/boards.toml \
  --profile review --data examples/profiles/review-approved.json
gh slate render review --config examples/profiles/boards.toml \
  --profile review --data examples/profiles/review-changes.json
gh slate render review --config examples/profiles/boards.toml \
  --profile review --data examples/profiles/review-error.json
```

Add `--json` to inspect the selected `view`, data, and metadata provenance.
For a real target preview, use `apply --target <ISSUE_OR_PR_URL> --dry-run`
with the same profile and data arguments. `apply` publishes ordinary comments;
rendered Markdown can separately be passed to an existing review workflow.

After initial publication, `apply --data FILE` selects the view from the new
data using the stored templates. Switching outcomes updates the same comment,
even on a machine without this directory. Pass `--profile` explicitly only
when reloading the definition. Missing, non-string, or unknown outcomes fail
before writing; there is no independent `--view` override.

Findings have stable keys such as `F17`. Resolving a finding changes its status;
the producer still decides whether the complete review can be approved. The
analyzed revision in `data.source.head_sha` is supplied by the producer and is
never replaced with a current head by gh-slate.

## CI and benchmark reports

CI and benchmark use single templates, with no outcome routing requirement:

```bash
gh slate render ci --config examples/profiles/boards.toml --profile ci --data examples/profiles/ci.json
gh slate render benchmark --config examples/profiles/boards.toml --profile benchmark --data examples/profiles/benchmark.json
```

These are synthetic fixtures. Producers supply job diagnoses, source revisions,
measurements, and computed changes. The core contains no CI/review/benchmark
branches and does not infer success from incomplete execution.
