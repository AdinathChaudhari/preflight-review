"""Branch cost guards (1.5.0): max_rounds and branch_confirm_above_usd stop a run that only
--over-limit (or a pick at the terminal menu) lets through, the branch ledger, and deep once
(a crucial file reviewed deep on the branch runs standard in later rounds)."""

from __future__ import annotations

import dataclasses
import json
import subprocess

import pytest
import yaml

from preflight_review import cli, naming, pipeline
from preflight_review.errors import BackendError
from preflight_review.ledger import LEDGER_PATH, BranchLedger, load_ledger, save_ledger
from preflight_review.model import FakeBackend
from preflight_review.pipeline import ReviewOptions, run_review, summary_line
from preflight_review.state import BranchState

from .conftest import branch, commit, make_repo
from .test_usage_limit import LIMIT_TEXT

EMPTY = {"findings": [], "files_read_outside_packet": []}
AUTH = "def login(user):\n    return user\n"
SVC = "def f(x):\n    return x + 1\n"


def no_gh(*a, **k):
    return subprocess.CompletedProcess(a, 1, "", "no gh")


def _repo(tmp_path, config: dict | None = None):
    cfg = {"version": 1, "confirm_above_usd": None, **(config or {})}
    r = make_repo(tmp_path, {
        "app/auth/login.py": AUTH, "app/service.py": SVC, "README.md": "hi\n",
        ".preflight/config.yaml": yaml.safe_dump(cfg),
    })
    branch(r, "feature/x")
    return r


def _review(repo, be=None, choose=None, **kw):
    be = be if be is not None else FakeBackend(default=EMPTY)
    opts = ReviewOptions(repo_root=repo, base="main", **kw)
    extra = {"choose": choose} if choose is not None else {"choose": lambda menu: None}
    run, paths = run_review(opts, backend=be, gh_runner=no_gh, **extra)
    return run, paths, be


def _bump(repo, path, n):
    text = (repo / path).read_text(encoding="utf-8")
    commit(repo, {path: text + f"# fix {n}\n"}, f"fix {n}")


# ------------------------------------------------------------------- round limit


def test_round_past_max_rounds_needs_over_limit(tmp_path):
    r = _repo(tmp_path, {"max_rounds": 1})
    _bump(r, "app/service.py", 1)
    run, _, _ = _review(r)
    assert run.outcome == "complete" and run.round == 1

    _bump(r, "app/service.py", 2)
    run, paths, be = _review(r, yes=True)  # --yes answers the depth menu, not the limit
    assert run.outcome == "not_started" and be.calls == []
    assert any("past max_rounds 1" in w for w in run.branch_limits)
    assert all("--over-limit" in c for c in run.rerun_commands)
    line = summary_line(run, paths)
    assert line.startswith("preflight: not started: round 2 is past max_rounds 1")
    assert "--over-limit" in line

    run, _, be = _review(r, over_limit=True)
    assert run.outcome == "complete" and run.round == 2 and be.calls


def test_max_rounds_null_never_stops(tmp_path):
    r = _repo(tmp_path, {"max_rounds": None})
    for n in range(1, 5):
        _bump(r, "app/service.py", n)
        run, _, _ = _review(r)
        assert run.outcome == "complete" and run.round == n


def test_terminal_pick_answers_the_limit_once(tmp_path):
    r = _repo(tmp_path, {"max_rounds": 1})
    _bump(r, "app/service.py", 1)
    _review(r)
    _bump(r, "app/service.py", 2)
    menus: list[str] = []

    def enter(menu):
        menus.append(menu)
        return "\n"

    run, _, be = _review(r, choose=enter)
    assert run.outcome == "complete" and be.calls
    assert len(menus) == 1  # one question for the limit and the depth together
    assert menus[0].startswith("preflight: round 2 is past max_rounds 1")


# ------------------------------------------------------------------- branch spend


def test_ledger_records_each_run_and_state_keeps_its_14_shape(tmp_path):
    r = _repo(tmp_path)
    _bump(r, "app/service.py", 1)
    run, _, _ = _review(r)
    led = load_ledger(r)["feature/x"]
    assert led.runs == 1 and abs(led.spent_usd - run.cost_usd) < 1e-9 and run.cost_usd > 0
    _bump(r, "app/service.py", 2)
    run2, _, _ = _review(r)
    led = load_ledger(r)["feature/x"]
    assert led.runs == 2 and abs(led.spent_usd - run.cost_usd - run2.cost_usd) < 1e-9
    assert any(n.startswith("branch spend before this run: ~USD") for n in run2.notes)
    # 1.4.0 builds BranchState(**b) and fails on unknown keys: state.json must not grow.
    data = json.loads((r / ".preflight/state.json").read_text(encoding="utf-8"))
    fields = {f.name for f in dataclasses.fields(BranchState)}
    assert set(data["branches"]["feature/x"]) == fields


def test_branch_spend_cap_stops_without_over_limit(tmp_path):
    r = _repo(tmp_path, {"branch_confirm_above_usd": 10})
    save_ledger(r, {"feature/x": BranchLedger(spent_usd=9.999, runs=7)})
    _bump(r, "app/service.py", 1)
    run, paths, be = _review(r, yes=True)
    assert run.outcome == "not_started" and be.calls == []
    assert any("spent ~USD 10.00 over 7 run(s)" in w for w in run.branch_limits)
    assert "branch_confirm_above_usd $10" in summary_line(run, paths)
    run, _, be = _review(r, over_limit=True)
    assert run.outcome == "complete" and be.calls


def test_branch_cap_never_stops_a_first_run(tmp_path):
    # A large first review is the per-run confirm_above_usd question, which --yes answers.
    r = _repo(tmp_path, {"branch_confirm_above_usd": 0.0001})
    _bump(r, "app/service.py", 1)
    run, _, be = _review(r, yes=True)
    assert run.outcome == "complete" and be.calls and run.branch_limits == []
    _bump(r, "app/service.py", 2)
    run, _, be = _review(r, yes=True)  # now the branch has spent: the cap applies
    assert run.outcome == "not_started" and be.calls == []


def test_limit_report_explains_the_limit_not_the_estimate(tmp_path):
    r = _repo(tmp_path, {"max_rounds": 1})
    _bump(r, "app/service.py", 1)
    _review(r)
    _bump(r, "app/service.py", 2)
    _run, paths, _ = _review(r)
    md = paths["md"].read_text(encoding="utf-8")
    assert "only `--over-limit` does" in md
    assert "estimated above `confirm_above_usd` asks first" not in md
    assert "past the branch limit" in md


def test_branch_cap_null_never_stops(tmp_path):
    r = _repo(tmp_path, {"branch_confirm_above_usd": None})
    save_ledger(r, {"feature/x": BranchLedger(spent_usd=500.0, runs=99)})
    _bump(r, "app/service.py", 1)
    run, _, _ = _review(r)
    assert run.outcome == "complete"


@pytest.mark.parametrize("text", [
    "{not json",
    '{"branches": ["a"]}',
    '{"branches": "x"}',
    '[1, 2]',
    '{"branches": {"feature/x": {"runs": 1e999, "spent_usd": "NaN"}}}',
    '{"branches": {"feature/x": {"runs": -3, "spent_usd": -50}}}',
])
def test_damaged_ledger_never_blocks_a_review(tmp_path, text):
    r = _repo(tmp_path)
    (r / LEDGER_PATH).parent.mkdir(parents=True, exist_ok=True)
    (r / LEDGER_PATH).write_text(text, encoding="utf-8")
    _bump(r, "app/service.py", 1)
    run, _, _ = _review(r)
    assert run.outcome == "complete"
    led = load_ledger(r)["feature/x"]
    assert led.runs == 1 and 0 < led.spent_usd < 1


def test_paused_run_counts_its_spend(tmp_path):
    r = _repo(tmp_path)
    _bump(r, "app/service.py", 1)
    n = {"calls": 0}

    def respond(req):
        n["calls"] += 1
        return BackendError(LIMIT_TEXT) if n["calls"] > 2 else EMPTY

    run, _, _ = _review(r, be=FakeBackend(default=respond))
    assert run.outcome == "paused"
    led = load_ledger(r)["feature/x"]
    assert led.runs == 1 and abs(led.spent_usd - 0.02) < 1e-9
    assert led.deep_reviewed == []


def test_cli_over_limit_flag(tmp_path, monkeypatch, capsys):
    r = _repo(tmp_path, {"max_rounds": 1})
    monkeypatch.chdir(r)
    monkeypatch.setattr(
        pipeline, "pr_label", lambda root, br, gh_runner=None: naming.pr_label(root, br, no_gh)
    )
    _bump(r, "app/service.py", 1)
    assert cli.main(["review", "--backend", "fake", "--base", "main"]) == 0
    _bump(r, "app/service.py", 2)
    assert cli.main(["review", "--backend", "fake", "--base", "main", "--yes"]) == 1
    assert "--over-limit" in capsys.readouterr().out
    assert cli.main(["review", "--backend", "fake", "--base", "main", "--over-limit"]) == 0


# ------------------------------------------------------------------- deep once


def test_fix_round_on_a_crucial_file_runs_standard_without_sweep(tmp_path):
    r = _repo(tmp_path)
    _bump(r, "app/auth/login.py", 1)
    run1, _, be1 = _review(r)
    assert set(run1.batch_modes.values()) == {"deep"}
    assert any(c.role.startswith("sweep") for c in be1.calls)
    assert load_ledger(r)["feature/x"].deep_reviewed == ["app/auth/login.py"]

    _bump(r, "app/auth/login.py", 2)
    run2, paths2, be2 = _review(r)
    assert set(run2.batch_modes.values()) == {"standard"}
    assert not any(c.role.startswith("sweep") for c in be2.calls)
    assert run2.crucial_paths == []
    assert any(n.startswith("deep once: 1 crucial file(s)") for n in run2.notes)
    md = paths2["md"].read_text(encoding="utf-8")
    assert (
        "(deep once: 1 crucial file reviewed deep earlier on this branch (app/auth/login.py))"
        in md
    )
    assert "no crucial paths changed" not in md
    manifest = json.loads(paths2["manifest"].read_text(encoding="utf-8"))
    assert manifest["deep_once"] == ["app/auth/login.py"]


def test_new_crucial_file_still_goes_deep(tmp_path):
    r = _repo(tmp_path)
    _bump(r, "app/auth/login.py", 1)
    _review(r)
    commit(r, {"app/auth/token.py": "def tok():\n    return 1\n"}, "new auth file")
    run, _, _ = _review(r)
    assert "deep" in set(run.batch_modes.values())
    assert run.crucial_paths == ["app/auth/token.py"]


def test_full_and_explicit_mode_ignore_deep_once(tmp_path):
    r = _repo(tmp_path)
    _bump(r, "app/auth/login.py", 1)
    _review(r)
    _bump(r, "app/auth/login.py", 2)
    run, _, _ = _review(r, full=True)
    assert set(run.batch_modes.values()) == {"deep"}
    _bump(r, "app/auth/login.py", 3)
    run, _, _ = _review(r, mode="deep")
    assert set(run.batch_modes.values()) == {"deep"}


def test_deep_once_off_keeps_every_round_deep(tmp_path):
    r = _repo(tmp_path, {"auto": {"deep_once": False}})
    _bump(r, "app/auth/login.py", 1)
    _review(r)
    _bump(r, "app/auth/login.py", 2)
    run, _, _ = _review(r)
    assert set(run.batch_modes.values()) == {"deep"}


def test_unchanged_crucial_file_hits_its_deep_cache_entry(tmp_path):
    # Round 2 demotes login.py to standard; its deep review from round 1 must still count
    # as a cache hit, or deep once would review it again (and cost more, not less).
    r = _repo(tmp_path)
    _bump(r, "app/auth/login.py", 1)
    _review(r)
    commit(r, {"README.md": "hi\nmore\n"}, "docs")
    run, _, _ = _review(r)
    assert "app/auth/login.py" in [p for p, _run, _rnd in run.reviewed_earlier]


def test_failed_deep_round_records_nothing(tmp_path):
    r = _repo(tmp_path)
    _bump(r, "app/auth/login.py", 1)

    def respond(req):  # one finder lane of the deep packet fails: the packet is unclean
        return BackendError("boom") if req.role.startswith("finder:correctness") else EMPTY

    run, _, _ = _review(r, be=FakeBackend(default=respond))
    assert run.outcome == "incomplete"
    assert any("lane failed" in x for x in run.incomplete_reasons)
    assert load_ledger(r)["feature/x"].deep_reviewed == []
