from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path

import pytest
from cmarkgfm import github_flavored_markdown_to_html
from cmarkgfm.cmark import Options

from gh_slate.cli import build_parser, run
from gh_slate.codec import decode_comment
from tests.support.fake_gh import STATE_ENV, committed_write_methods, initialize_state, install_executable, load_state

README = Path(__file__).resolve().parents[1] / "README.md"


def test_every_gh_extension_quickstart_command_parses() -> None:
    commands = [
        line
        for line in README.read_text(encoding="utf-8").splitlines()
        if line.startswith("gh slate ") and line != "gh slate --help"
    ]

    assert len(commands) >= 10
    for command in commands:
        arguments = shlex.split(command)[2:]
        namespace = build_parser(prog="gh slate").parse_args(arguments)
        assert callable(namespace.handler), command


@pytest.mark.skipif(os.name == "nt", reason="the fake gh executable uses a Unix shebang")
def test_quick_start_updates_one_review_comment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    readme = README.read_text(encoding="utf-8")
    tutorial = readme.split("## Quick start\n")[1].split("\n## ")[0]
    commands = re.findall(r"```bash\n(.*?)\n```", tutorial, re.DOTALL)
    state_path = tmp_path / "state.json"
    install_executable(tmp_path / "gh")
    monkeypatch.chdir(README.parent)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv(STATE_ENV, str(state_path))
    monkeypatch.delenv("GH_HOST", raising=False)
    target = ""
    records = []
    markdown = []
    for line in "\n".join(commands).splitlines():
        if line.startswith("TARGET="):
            target = line.removeprefix("TARGET=")
            initialize_state(state_path, target_url=target)
            continue
        argv = shlex.split(line.replace("$TARGET", target))
        assert argv[:2] == ["gh", "slate"]
        status = run(argv[2:], prog="gh slate")
        output = capsys.readouterr()
        assert status == 0 and not output.err, (line, output.err)
        if "--json" in argv:
            records.append(json.loads(output.out))
        else:
            markdown.append(output.out)

    local, diff = markdown
    doctor, preview, created, before, resolved, after, approval, approved, verified, replay = records
    assert "Review · Changes requested" in local and local.index("F17") < local.index("F2") < local.index("F10")
    excerpt = "\n".join(
        line[1:].lstrip() for line in readme.split("## Install")[0].splitlines() if line.startswith(">")
    )
    html = github_flavored_markdown_to_html(local.split("<details>")[0], options=Options.CMARK_OPT_UNSAFE)
    # The Markdown links in the README omit the span that md_link puts around labels.
    assert github_flavored_markdown_to_html(excerpt) == html.replace("<span>", "").replace("</span>", "")
    assert doctor["ok"] and preview["dry_run"] and preview["action"] == created["action"] == "created"
    assert preview["state_sha256"] == created["state_sha256"]
    assert before["revision"] == created["revision"] == 1
    assert before["data"]["findings"]["F17"]["status"] == "open"
    assert "F17" in diff and "| open |" in diff and "| resolved |" in diff and "<!-- gh-slate:" not in diff
    assert after["revision"] == resolved["revision"] == 2
    assert after["data"]["findings"]["F17"] == {"status": "resolved"}
    assert after["data"]["current"]["outcome"] == "changes_requested"
    assert approval["dry_run"] and approval["state_sha256"] == approved["state_sha256"]
    assert approved["revision"] == verified["revision"] == replay["revision"] == 3
    assert verified["verified"] and replay["action"] == "unchanged"
    assert committed_write_methods(state_path) == ["POST", "PATCH", "PATCH"]
    (comment,) = load_state(state_path)["comments"]
    assert comment["id"] == created["comment_id"] == resolved["comment_id"] == approved["comment_id"]
    stored = decode_comment(comment["body"])
    assert "Review · Approved" in stored.visible_markdown
    assert "Previous reviews (2)" in stored.visible_markdown
    assert stored.visible_markdown.count("| resolved |") == 3
    history = stored.state.data["history"]
    assert isinstance(history, tuple) and history[-1] == after["data"]["current"]
