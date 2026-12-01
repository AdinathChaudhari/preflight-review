"""The Windows fixes: a short command line, UTF-8 everywhere, no leftover temp files.

Windows caps a whole command line at 32,767 characters, and a review system prompt is tens of
kilobytes, so `--system-prompt <text>` failed every lane there with WinError 206. These tests
run on every platform; the CI matrix runs them on Windows with its default cp1252 code page.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from preflight_review import cli, hookinstall, naming, pipeline, proc
from preflight_review.errors import PreflightError
from preflight_review.gitutil import run_git
from preflight_review.model.backend import ModelRequest
from preflight_review.model.cli_backend import CliBackend
from preflight_review.scope import resolve_scope

from .conftest import branch, commit, make_repo

# Longer than the whole Windows command line (32,767 characters) with room to spare.
BIG = "x" * 200_000 + " ünïcode →"

SUCCESS = {"type": "result", "subtype": "success", "structured_output": {"ok": True}}


def make_req(tmp_path, system_prompt: str = "SYS") -> ModelRequest:
    return ModelRequest(
        role="triage", model="sonnet", system_prompt=system_prompt, prompt="review this → ok",
        schema={"type": "object"}, cwd=tmp_path,
    )


def prompt_file(argv: list[str]) -> str:
    return argv[argv.index("--system-prompt-file") + 1]


def ok_proc(argv, **kw):
    return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(SUCCESS), stderr="")


def test_system_prompt_goes_in_a_file_never_in_argv(tmp_path):
    seen = {}

    def runner(argv, **kw):
        seen["argv"] = argv
        seen["text"] = Path(prompt_file(argv)).read_text(encoding="utf-8")
        return ok_proc(argv)

    res = CliBackend(runner=runner, retries=0).run(make_req(tmp_path, BIG))

    assert res.ok
    assert seen["text"] == BIG
    assert "--system-prompt" not in seen["argv"]
    assert not any("xxxxxxxxxx" in a for a in seen["argv"])
    assert sum(len(a) + 1 for a in seen["argv"]) < 32_767


def test_prompt_file_holds_the_exact_prompt_bytes(tmp_path):
    # Text mode on Windows turns each "\n" into "\r\n", and a CRLF line in the packet into
    # "\r\r\n". Only the Windows CI job can fail this; on POSIX text mode writes "\n" as is.
    prompt = "packet line\r\nnext\nlast → ok"
    seen = {}

    def runner(argv, **kw):
        seen["bytes"] = Path(prompt_file(argv)).read_bytes()
        return ok_proc(argv)

    assert CliBackend(runner=runner, retries=0).run(make_req(tmp_path, prompt)).ok
    assert seen["bytes"] == prompt.encode("utf-8")


def test_each_call_writes_its_own_file(tmp_path):
    paths = []

    def runner(argv, **kw):
        paths.append(prompt_file(argv))
        return ok_proc(argv)

    be = CliBackend(runner=runner, retries=0)
    be.run(make_req(tmp_path, "one"))
    be.run(make_req(tmp_path, "two"))
    # Lanes run in parallel, so two calls sharing one file would read each other's prompt.
    assert len(set(paths)) == 2


def test_temp_file_removed_after_success(tmp_path):
    seen = []

    def runner(argv, **kw):
        seen.append(prompt_file(argv))
        assert os.path.exists(seen[0])
        return ok_proc(argv)

    assert CliBackend(runner=runner, retries=0).run(make_req(tmp_path)).ok
    assert not os.path.exists(seen[0])


def test_temp_file_removed_after_failure(tmp_path):
    seen = []

    def runner(argv, **kw):
        seen.append(prompt_file(argv))
        return subprocess.CompletedProcess(argv, 1, stdout="not json", stderr="boom")

    res = CliBackend(runner=runner, retries=0).run(make_req(tmp_path))
    assert not res.ok and res.subtype == "error_subprocess"
    assert not os.path.exists(seen[0])


def test_temp_file_removed_after_timeout(tmp_path):
    seen = []

    def runner(argv, **kw):
        seen.append(prompt_file(argv))
        raise subprocess.TimeoutExpired(argv, 1)

    res = CliBackend(runner=runner, retries=0).run(make_req(tmp_path))
    assert res.subtype == "error_timeout"
    assert not os.path.exists(seen[0])


@pytest.mark.parametrize("exc", [OSError("boom"), RuntimeError("boom")])
def test_temp_file_removed_when_the_runner_raises(tmp_path, exc):
    seen = []

    def runner(argv, **kw):
        seen.append(prompt_file(argv))
        raise exc

    res = CliBackend(runner=runner, retries=0).run(make_req(tmp_path))
    assert not res.ok and res.subtype == "error_subprocess"
    assert not os.path.exists(seen[0])


def test_unwritable_prompt_file_is_a_failed_call_not_a_crash(tmp_path, monkeypatch):
    def refuse(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr("preflight_review.model.cli_backend.tempfile.NamedTemporaryFile", refuse)
    res = CliBackend(runner=ok_proc, retries=0).run(make_req(tmp_path))
    assert not res.ok and res.subtype == "error_subprocess" and "disk full" in res.error


def test_run_text_names_utf8_for_stdin_and_stdout(monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    proc.run_text(["git", "status"], capture_output=True)
    assert seen["encoding"] == "utf-8" and seen["errors"] == "replace" and seen["text"] is True


def test_claude_runs_through_run_text_by_default():
    # So the stdin prompt and claude's JSON are UTF-8 on every platform.
    assert CliBackend().runner is proc.run_text


def test_run_text_round_trips_non_ascii_both_ways():
    child = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read() + ' — 😀'.encode('utf-8'))"
    out = proc.run_text([sys.executable, "-c", child], input="é → ", capture_output=True)
    assert out.stdout == "é →  — 😀"


def test_run_text_replaces_undecodable_bytes():
    child = "import sys; sys.stdout.buffer.write(b'a\\xffb')"
    out = proc.run_text([sys.executable, "-c", child], capture_output=True)
    assert out.stdout == "a\ufffdb"


def test_run_text_resolves_the_binary_and_keeps_the_name_when_missing(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append(cmd))
    monkeypatch.setattr(proc.shutil, "which", lambda n: r"C:\npm\claude.CMD" if n == "claude" else None)
    proc.run_text(["claude", "-p"])
    proc.run_text(["no-such-tool", "x"])
    assert seen == [[r"C:\npm\claude.CMD", "-p"], ["no-such-tool", "x"]]


def test_missing_binary_still_raises_file_not_found():
    with pytest.raises(FileNotFoundError):
        proc.run_text(["definitely-not-installed-preflight"], capture_output=True)


def test_run_bytes_does_not_translate_newlines():
    child = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"
    out = proc.run_bytes([sys.executable, "-c", child], input=b"a\nb\n", capture_output=True)
    assert out.stdout == b"a\nb\n"


def test_non_ascii_changes_yield_textual_hunks(tmp_path):
    base = "# notes\n\nAll good.\n"
    repo = make_repo(tmp_path, {"CHANGELOG.md": base, "deploy.yml": "name: deploy\n"})
    branch(repo, "feature/x")
    commit(
        repo,
        {"CHANGELOG.md": base + "Fixed a thing — really.\n", "deploy.yml": "name: deploy 🚀\n"},
        "non-ascii",
    )

    scope = resolve_scope(repo, "main")

    by_path = {f.path: f for f in scope.files}
    assert set(by_path) == {"CHANGELOG.md", "deploy.yml"}
    for f in by_path.values():
        assert not f.is_binary and f.hunks, f.path
    # The skipped-as-"no textual diff" symptom: the non-ASCII lines must survive decoding.
    assert any("—" in line for h in by_path["CHANGELOG.md"].hunks for line in h.lines)
    assert any("🚀" in line for h in by_path["deploy.yml"].hunks for line in h.lines)
    assert "—" in run_git(["diff", "main", "--", "CHANGELOG.md"], repo)


def test_git_output_is_decoded_as_utf8_whatever_the_locale(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    run_git(["status"], tmp_path)
    assert seen["encoding"] == "utf-8" and seen["errors"] == "replace"


@pytest.fixture
def review_repo(tmp_path, monkeypatch):
    base = "\n".join(f"line{i} = {i}" for i in range(12)) + "\n"
    r = make_repo(tmp_path, {"app/service.py": base})
    branch(r, "feature/x")
    commit(r, {"app/service.py": base.replace("line3 = 3", "line3 = 33")}, "change")
    monkeypatch.chdir(r)
    monkeypatch.setenv(
        "PREFLIGHT_FAKE_RESPONSES", str(Path(__file__).parent / "fixtures" / "fake" / "run1.json")
    )
    no_gh = lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "")
    monkeypatch.setattr(
        pipeline, "pr_label", lambda root, br, gh_runner=None: naming.pr_label(root, br, no_gh)
    )
    return r


def test_main_prints_the_summary_to_a_cp1252_console(review_repo, monkeypatch):
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", write_through=True)
    err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stdout", console)
    monkeypatch.setattr(sys, "stderr", err)

    code = cli.main(["review", "--backend", "fake", "--base", "main"])

    assert code == 0
    assert "→".encode("utf-8") in raw.getvalue()


def test_main_survives_streams_without_reconfigure(monkeypatch):
    class Plain:
        def write(self, s):
            return len(s)

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stdout", Plain())
    monkeypatch.setattr(sys, "stderr", Plain())
    assert cli.main([]) == 0


def test_install_hook_says_so_on_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(hookinstall.sys, "platform", "win32")
    with pytest.raises(PreflightError, match="not supported on Windows"):
        hookinstall.install_hook(tmp_path)
