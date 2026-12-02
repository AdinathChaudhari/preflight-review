"""backup_copies: an archive/ copy of base content stays out of the model stages (fake backend)."""

from __future__ import annotations

import json
import subprocess

import pytest

from preflight_review import pipeline
from preflight_review.model import FakeBackend
from preflight_review.pipeline import ReviewOptions, run_review
from preflight_review.render.json_out import render_json
from preflight_review.render.report import render_report

from .conftest import branch, commit, make_repo

PRICING = "".join(f"RATE_{i} = {i}\n" for i in range(12)) + "def total(x):\n    return x * RATE_1\n"
COPY = "archive/2026-12-01/pricing.py"
INDEX = "archive/2026-12-01/_INDEX.md"
EMPTY = {
    "findings": [], "files_read_outside_packet": [],
    "coverage": [{"file": "app/pricing.py", "symbol_or_hunk": "f", "inputs_considered": "none",
                  "result": "no issue"}],
}


def no_gh(*a, **k):
    return subprocess.CompletedProcess(a, 1, "", "no gh")


def _repo(tmp_path, config=None):
    base = {"app/pricing.py": PRICING}
    if config:
        base[".preflight/config.yaml"] = config
    repo = make_repo(tmp_path, base)
    branch(repo, "feature/archive")
    commit(
        repo,
        {
            "app/pricing.py": PRICING.replace("x * RATE_1", "x * RATE_2"),
            COPY: PRICING,
            INDEX: "# Archive 2026-12-01\n\n- pricing.py: kept before the RATE_2 change\n",
        },
        "archive and edit",
    )
    return repo


def _review(repo, monkeypatch):
    seen: list[list[str]] = []

    def tools(scope, config):
        seen.append([f.path for f in scope.files])
        return [], []

    monkeypatch.setattr(pipeline, "run_tools", tools)
    be = FakeBackend(default=EMPTY)
    run, paths = run_review(
        ReviewOptions(repo_root=repo, base="main"), backend=be, gh_runner=no_gh
    )
    return run, paths, be, seen


def _model_text(be) -> str:
    return "\n".join(c.system_prompt + c.prompt for c in be.calls)


def test_copy_skips_model_stages_but_tools_scan_it(tmp_path, monkeypatch):
    run, paths, be, seen = _review(_repo(tmp_path), monkeypatch)
    assert COPY not in _model_text(be)
    assert INDEX in _model_text(be)  # no base blob matches it: reviewed
    assert [fc.path for fc in run.scope.files] == ["app/pricing.py", INDEX]
    assert [fc.path for fc in run.scope.backup_copies] == [COPY]
    (tool_paths,) = seen
    assert COPY in tool_paths and INDEX in tool_paths and "app/pricing.py" in tool_paths
    assert run.outcome == "complete", run.incomplete_reasons
    assert run.not_reviewed == []  # a skipped copy is not a coverage gap
    md = paths["md"].read_text(encoding="utf-8")
    assert f"Backup copies skipped (1): {COPY} (copy of app/pricing.py)" in md
    assert "reviewed 2/2" in md
    js = json.loads(paths["json"].read_text(encoding="utf-8"))["scope"]
    assert js["backup_copies"] == [{"path": COPY, "copy_of": "app/pricing.py"}]
    assert COPY not in [f["path"] for f in js["files"]] and js["total"] == 2


def test_review_mode_sends_the_copy_to_the_model(tmp_path, monkeypatch):
    repo = _repo(tmp_path, config="version: 1\nbackup_copies: review\n")
    run, paths, be, _seen = _review(repo, monkeypatch)
    assert COPY in _model_text(be)
    assert run.scope.backup_copies == []
    assert "Backup copies skipped" not in paths["md"].read_text(encoding="utf-8")
    assert json.loads(paths["json"].read_text(encoding="utf-8"))["scope"]["backup_copies"] == []


def test_no_backup_copies_leaves_the_report_unchanged(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, {"a.py": PRICING})
    branch(repo, "feature/x")
    commit(repo, {"a.py": PRICING + "y = 1\n"}, "edit")
    run, _paths, _be, _seen = _review(repo, monkeypatch)
    assert "Backup copies" not in render_report(run)
    assert render_json(run)["scope"]["backup_copies"] == []


def test_invalid_backup_copies_value_is_a_config_error(tmp_path, monkeypatch):
    from preflight_review.errors import ConfigError

    repo = _repo(tmp_path, config="version: 1\nbackup_copies: sometimes\n")
    with pytest.raises(ConfigError, match="backup_copies"):
        _review(repo, monkeypatch)
