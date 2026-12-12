from __future__ import annotations

import json
from pathlib import Path

import pytest

from gh_slate.codec import Controller, State, decode_comment, strict_loads
from gh_slate.codec.meta import MetaSnapshot
from gh_slate.configuration import load_profile
from gh_slate.rendering import materialize_comment, render, render_state
from gh_slate.schema import SchemaError

PROFILES = Path(__file__).resolve().parents[2] / "examples" / "profiles"


@pytest.mark.parametrize(
    ("profile", "fixture", "heading", "view"),
    [
        ("ci", "ci.json", "CI analysis", None),
        ("benchmark", "benchmark.json", "Benchmark comparison", None),
        ("review", "review-approved.json", "Review passed", "approved"),
        ("review", "review-changes.json", "Review needs changes", "changes_requested"),
        ("review", "review-error.json", "Review did not complete", "error"),
    ],
)
def test_profiles_render_and_reproduce_embedded_definition(profile, fixture, heading, view):
    definition = load_profile(profile, config=str(PROFILES / "boards.toml"))
    result = render(
        strict_loads((PROFILES / fixture).read_bytes()),
        definition.renderer,
        schema=definition.schema,
        meta=MetaSnapshot.local(profile),
    )
    assert heading in result.markdown
    assert result.view == view
    state = State(
        name=profile,
        revision=1,
        format="gh-slate/state",
        meta=result.meta,
        controller=Controller(login="example", id=1),
        data=result.data,
        data_schema=result.data_schema,
        renderer=result.renderer,
        render_sha256=result.render_sha256,
    )
    stored = decode_comment(materialize_comment(state).encoded.body).state
    assert render_state(stored).markdown == result.markdown
    assert stored.data["source"] == result.data["source"]


def test_review_tracker_rejects_approval_with_open_findings_and_preserves_incomplete_reviews() -> None:
    definition = load_profile("review-tracker", config=str(PROFILES / "boards.toml"))
    data = json.loads((PROFILES / "review-tracker.json").read_text(encoding="utf-8"))
    data["current"]["outcome"] = "approved"
    meta = MetaSnapshot.local("review")
    with pytest.raises(SchemaError) as error:
        render(data, definition.renderer, schema=definition.schema, meta=meta)
    assert error.value.code == "schema_validation_failed"

    data["current"].update(outcome="error", summary="Checkout failed.")
    result = render(data, definition.renderer, schema=definition.schema, meta=meta)
    assert "Review · Incomplete" in result.markdown
    assert "F17" in result.markdown and "Previous reviews (1)" in result.markdown
    assert "Approved" not in result.markdown


def test_review_tracker_can_reproduce_thirty_linked_findings() -> None:
    definition = load_profile("review-tracker", config=str(PROFILES / "boards.toml"))
    data = json.loads((PROFILES / "review-tracker.json").read_text(encoding="utf-8"))
    data["findings"] = {
        f"F{i}": {
            "message": f"第 {i} 行 | quoted field\n" + "Check commas inside quotes. " * 18,
            "priority": "P1",
            "status": "open" if i % 2 else "resolved",
            "url": f"https://github.com/example/project/pull/42#discussion_r{i}",
        }
        for i in range(1, 31)
    }
    state = State(
        name="review",
        revision=50,
        meta=MetaSnapshot.local("review"),
        controller=Controller(login="reviewer", id=1),
        data=data,
        data_schema=definition.schema,
        renderer=definition.renderer,
        render_sha256="0" * 64,
    )
    comment = materialize_comment(state)
    markdown = comment.rendered.markdown
    assert markdown.count("| P1 |") == 30 and markdown.count("<a href=") == 30
    assert "&#124; quoted field<br>" in markdown and "<picture>" not in markdown
    assert markdown.index(">F29<") < markdown.index(">F2<") < markdown.index(">F10<")
    assert render_state(decode_comment(comment.encoded.body).state).markdown == markdown
