"""The stale-install check: a clone behind its upstream says so; everything else stays quiet."""

from __future__ import annotations

import subprocess
from pathlib import Path

from preflight_review import __version__
from preflight_review.doctor import run_doctor
from preflight_review.install_check import commits_behind, stale_note


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        cwd=cwd, check=True, capture_output=True,
    )


def _clone_behind(tmp_path: Path, extra: int) -> Path:
    upstream = tmp_path / "upstream.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(upstream))
    seed = tmp_path / "seed"
    _git(tmp_path, "clone", str(upstream), str(seed))
    (seed / "a.txt").write_text("a", encoding="utf-8")
    _git(seed, "add", ".")
    _git(seed, "commit", "-m", "first")
    _git(seed, "push", "origin", "HEAD:main")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", str(upstream), str(clone))
    for i in range(extra):
        (seed / "a.txt").write_text(f"a{i}", encoding="utf-8")
        _git(seed, "commit", "-am", f"more {i}")
    _git(seed, "push", "origin", "HEAD:main")
    _git(clone, "fetch")  # the check reads local refs; a fetch is the user's job
    return clone


def test_counts_commits_behind_upstream(tmp_path):
    clone = _clone_behind(tmp_path, 2)
    assert commits_behind(clone) == 2
    note = stale_note(clone)
    assert __version__ in note and "2 commits behind" in note


def test_up_to_date_checkout_is_quiet(tmp_path):
    clone = _clone_behind(tmp_path, 0)
    assert commits_behind(clone) == 0
    assert stale_note(clone) is None


def test_no_upstream_or_not_a_checkout_is_skipped(tmp_path):
    lone = tmp_path / "lone"
    lone.mkdir()
    _git(lone, "init", "-b", "main")
    (lone / "a.txt").write_text("a", encoding="utf-8")
    _git(lone, "add", ".")
    _git(lone, "commit", "-m", "first")
    assert commits_behind(lone) is None
    assert stale_note(lone) is None
    plain = tmp_path / "plain"
    plain.mkdir()
    assert commits_behind(plain) is None


def test_doctor_reports_version_and_warns_when_behind(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    monkeypatch.setattr("preflight_review.doctor.commits_behind", lambda: None)
    ok = next(c for c in run_doctor(repo, which=lambda n: None, claude_version_fn=lambda: None)
              if c.name == "preflight-review")
    assert ok.ok and ok.detail == __version__ and not ok.required
    monkeypatch.setattr("preflight_review.doctor.commits_behind", lambda: 3)
    stale = next(c for c in run_doctor(repo, which=lambda n: None, claude_version_fn=lambda: None)
                 if c.name == "preflight-review")
    assert not stale.ok and not stale.required and "3 commits behind" in stale.detail
