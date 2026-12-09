from __future__ import annotations

import pytest

from preflight_review.errors import ScopeError
from preflight_review.scope import (
    changed_line_ranges,
    docs_only_skip,
    glob_to_regex,
    is_in_diff,
    matches_path_filters,
    only_docs_or_lockfiles,
    resolve_scope,
)

from .conftest import _git, branch, commit, make_repo, write

TEN = "".join(f"line{i}\n" for i in range(1, 11))


def _feature(tmp_path, files=None):
    repo = make_repo(tmp_path, files or {"a.py": TEN, "README.md": "hi\n"})
    branch(repo, "feature/x")
    return repo


def _by_path(scope):
    return {f.path: f for f in scope.files}


# ------------------------------------------------------------------- line endings


def _crlf_repo(tmp_path):
    repo = _feature(tmp_path)
    _git(repo, "config", "core.autocrlf", "false")
    return repo


def test_line_ending_only_file_is_listed_not_reviewed(tmp_path):
    # A file rewritten with CRLF (an editor, or core.autocrlf on Windows) is not a change to
    # review: before 1.5.0 its every line was packed as removed and added again.
    repo = _crlf_repo(tmp_path)
    (repo / "a.py").write_bytes(TEN.replace("\n", "\r\n").encode())
    s = resolve_scope(repo, "main")
    assert "a.py" not in _by_path(s)
    assert s.eol_only == ["a.py"]


def test_line_ending_flip_with_a_real_edit_packs_only_the_edit(tmp_path):
    repo = _crlf_repo(tmp_path)
    (repo / "a.py").write_bytes(TEN.replace("line5", "LINE5").replace("\n", "\r\n").encode())
    s = resolve_scope(repo, "main")
    fc = _by_path(s)["a.py"]
    assert (fc.added_lines, fc.deleted_lines) == (1, 1)
    assert s.eol_only == []


def test_plain_edit_has_no_eol_only_entry(tmp_path):
    repo = _crlf_repo(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5", "LINE5")}, "edit")
    s = resolve_scope(repo, "main", include_worktree=False)
    assert "a.py" in _by_path(s) and s.eol_only == []


def test_modified_file_hunks_and_texts(tmp_path):
    repo = _feature(tmp_path)
    new = TEN.replace("line5\n", "LINE5\nextra\n")
    commit(repo, {"a.py": new}, "edit")
    s = resolve_scope(repo, "main")
    f = _by_path(s)["a.py"]
    assert f.status == "M" and not f.is_binary and f.old_path is None
    assert len(f.hunks) == 1
    h = f.hunks[0]
    assert (h.old_start, h.old_len, h.new_start, h.new_len) == (2, 7, 2, 8)
    assert h.added_ranges == [(5, 6)]
    assert "-line5" in h.lines and "+LINE5" in h.lines and " line4" in h.lines
    assert f.added_lines == 2 and f.deleted_lines == 1
    assert f.new_text == new and f.old_text == TEN
    assert s.branch == "feature/x" and s.repo_name == "repo"
    assert s.base_sha != s.head_sha and not s.incremental


def test_added_file(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"new.py": "x = 1\ny = 2\n"}, "add")
    f = _by_path(resolve_scope(repo, "main"))["new.py"]
    assert f.status == "A" and f.old_text is None and f.new_text == "x = 1\ny = 2\n"
    assert f.hunks[0].added_ranges == [(1, 2)] and f.added_lines == 2


def test_deleted_file(tmp_path):
    repo = _feature(tmp_path)
    (repo / "a.py").unlink()
    commit(repo, {}, "del")
    f = _by_path(resolve_scope(repo, "main"))["a.py"]
    assert f.status == "D" and f.new_text is None and f.old_text == TEN
    assert f.deleted_lines == 10 and f.added_lines == 0
    assert f.hunks[0].added_ranges == []


def test_renamed_file(tmp_path):
    repo = _feature(tmp_path)
    (repo / "a.py").unlink()
    commit(repo, {"b.py": TEN.replace("line5", "five")}, "rename")
    s = resolve_scope(repo, "main")
    f = _by_path(s)["b.py"]
    assert f.status == "R" and f.old_path == "a.py"
    assert f.old_text == TEN and "five" in f.new_text
    assert "a.py" not in _by_path(s)


def test_binary_file(tmp_path):
    repo = _feature(tmp_path)
    (repo / "blob.bin").write_bytes(b"\x00\x01\x02\x00binary")
    commit(repo, {}, "bin")
    f = _by_path(resolve_scope(repo, "main"))["blob.bin"]
    assert f.is_binary and f.hunks == [] and f.new_text is None and f.old_text is None


def test_path_with_spaces(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"dir x/my file.py": "a = 1\n"}, "sp")
    f = _by_path(resolve_scope(repo, "main"))["dir x/my file.py"]
    assert f.status == "A" and f.new_text == "a = 1\n"


def test_untracked_only_with_worktree(tmp_path):
    repo = _feature(tmp_path)
    write(repo, "u.py", "a\nb\n")
    s = resolve_scope(repo, "main", include_worktree=True)
    f = _by_path(s)["u.py"]
    assert s.untracked == ["u.py"] and f.status == "A"
    assert f.hunks[0].added_ranges == [(1, 2)] and f.added_lines == 2
    s2 = resolve_scope(repo, "main", include_worktree=False)
    assert "u.py" not in _by_path(s2) and s2.untracked == []


def test_committed_only_ignores_uncommitted_edits(tmp_path):
    repo = _feature(tmp_path)
    write(repo, "a.py", TEN + "dirty\n")
    wt = resolve_scope(repo, "main", include_worktree=True)
    co = resolve_scope(repo, "main", include_worktree=False)
    assert "a.py" in _by_path(wt) and "dirty" in _by_path(wt)["a.py"].new_text
    assert co.files == []
    assert wt.diff_hash != co.diff_hash


def test_path_filters_exclude_and_include(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"uv.lock": "x\n", "sub/p.lock": "y\n", "src/m.py": "m\n", "d.md": "d\n"}, "c")
    s = resolve_scope(repo, "main", path_filters=["!**/*.lock"])
    assert sorted(_by_path(s)) == ["d.md", "src/m.py"]
    assert sorted(s.filtered_out) == ["sub/p.lock", "uv.lock"]
    s = resolve_scope(repo, "main", path_filters=["src/**"])
    assert sorted(_by_path(s)) == ["src/m.py"]
    assert "d.md" in s.filtered_out


def test_matches_path_filters_and_globs():
    assert matches_path_filters("a/b/c.lock", ["!**/*.lock"]) is False
    assert matches_path_filters("c.lock", ["!**/*.lock"]) is False
    assert matches_path_filters("c.py", ["!**/*.lock"]) is True
    assert matches_path_filters("c.py", []) is True
    assert matches_path_filters("src/a.py", ["src/**", "!src/gen/**"]) is True
    assert matches_path_filters("src/gen/a.py", ["src/**", "!src/gen/**"]) is False
    assert matches_path_filters("lib/a.py", ["src/**"]) is False
    assert glob_to_regex("src/**/x.py").match("src/x.py")
    assert glob_to_regex("src/**/x.py").match("src/a/b/x.py")
    assert not glob_to_regex("src/*.py").match("src/a/x.py")
    assert glob_to_regex("a?.py").match("ab.py") and not glob_to_regex("a?.py").match("a/.py")
    assert glob_to_regex("dist/").match("dist/x/y.js")
    assert glob_to_regex("*.md").match("docs/readme.md")


def test_diff_hash_ignores_trailing_whitespace_only_edit(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5\n", "NEW\n")}, "edit")
    h1 = resolve_scope(repo, "main").diff_hash
    # trailing whitespace on a changed (added) line and on an untouched line
    write(repo, "a.py", TEN.replace("line5\n", "NEW  \n").replace("line8\n", "line8 \n"))
    h2 = resolve_scope(repo, "main").diff_hash
    assert h1 == h2
    write(repo, "a.py", TEN.replace("line5\n", "DIFFERENT\n"))
    assert resolve_scope(repo, "main").diff_hash != h1


def test_diff_hash_ignores_line_shifts(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line9\n", "NEW\n")}, "edit")
    h1 = resolve_scope(repo, "main").diff_hash
    commit(repo, {"a.py": "pre\n" + TEN.replace("line9\n", "NEW\n")}, "shift")
    h2 = resolve_scope(repo, "main").diff_hash
    assert h1 != h2  # the added "pre" line is a real change
    # pure shift: same added/removed text, different numbers
    (tmp_path / "o").mkdir()
    repo2 = make_repo(tmp_path / "o", {"a.py": TEN})
    branch(repo2, "f")
    commit(repo2, {"a.py": TEN.replace("line9\n", "NEW\n")}, "e")
    h3 = resolve_scope(repo2, "main").diff_hash
    assert h3 == h1


def test_incremental_since_sha(tmp_path):
    repo = _feature(tmp_path)
    c1 = commit(repo, {"one.py": "1\n"}, "one")
    commit(repo, {"two.py": "2\n"}, "two")
    s = resolve_scope(repo, "main", since_sha=c1)
    assert s.incremental and s.diff_from == c1
    assert sorted(_by_path(s)) == ["two.py"]


def test_non_ancestor_since_falls_back(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"one.py": "1\n"}, "one")
    s = resolve_scope(repo, "main", since_sha="0" * 40)
    assert not s.incremental and s.diff_from == s.base_sha
    assert "one.py" in _by_path(s)
    # real commit that is not an ancestor of HEAD
    (tmp_path / "x").mkdir()
    repo2 = _feature(tmp_path / "x")
    sha_feature = commit(repo2, {"f.py": "f\n"}, "f")
    from .conftest import _git

    _git(repo2, "checkout", "-q", "main")
    branch(repo2, "other")
    commit(repo2, {"o.py": "o\n"}, "o")
    s2 = resolve_scope(repo2, "main", since_sha=sha_feature)
    assert not s2.incremental


def test_base_ref_fallback_and_origin(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"n.py": "n\n"}, "n")
    s = resolve_scope(repo, "origin/main")  # no remote: stripped name used
    assert s.base_ref == "main" and "n.py" in _by_path(s)
    s = resolve_scope(repo, "main")
    assert s.base_ref == "main"


def test_unresolvable_base_names_refs(tmp_path):
    repo = _feature(tmp_path)
    with pytest.raises(ScopeError) as ei:
        resolve_scope(repo, "nope")
    assert "nope" in str(ei.value) and "origin/nope" in str(ei.value)


def test_ranges_and_is_in_diff(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5\n", "A\nB\n").replace("line9\n", "Z\n")}, "e")
    s = resolve_scope(repo, "main")
    r = changed_line_ranges(s)
    assert r["a.py"] == [(5, 6), (10, 10)]
    assert is_in_diff(s, "a.py", 6) and is_in_diff(s, "a.py", 10)
    assert not is_in_diff(s, "a.py", 7) and not is_in_diff(s, "zzz.py", 1)


def test_only_docs_or_lockfiles(tmp_path):
    repo = _feature(tmp_path)
    assert only_docs_or_lockfiles(resolve_scope(repo, "main")) is True  # empty
    commit(repo, {"docs/x.md": "m\n", "uv.lock": "l\n", "LICENSE-MIT": "l\n"}, "d")
    assert only_docs_or_lockfiles(resolve_scope(repo, "main")) is True
    commit(repo, {"code.py": "c\n"}, "c")
    assert only_docs_or_lockfiles(resolve_scope(repo, "main")) is False


def test_prompt_and_agent_files_are_not_docs(tmp_path):
    for i, path in enumerate(
        ["prompts/agent/system.md", "CLAUDE.md", "AGENTS.md", "skills/x/SKILL.md",
         ".claude/commands/ship.md", "templates/prompts/a.txt"]
    ):
        (tmp_path / str(i)).mkdir()
        repo = _feature(tmp_path / str(i))
        commit(repo, {path: "Always answer in JSON.\n"}, "p")
        s = resolve_scope(repo, "main")
        assert only_docs_or_lockfiles(s) is False, path
        assert docs_only_skip(s, "off") is False, path


def test_docs_only_skip_follows_docs_review(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    repo = _feature(tmp_path / "a")
    commit(repo, {"PLAN.md": "8 backups\n", "PROGRESS.md": "7 backups\n"}, "d")
    s = resolve_scope(repo, "main")
    assert only_docs_or_lockfiles(s) is True
    assert docs_only_skip(s, "auto") is False and docs_only_skip(s, "on") is False
    assert docs_only_skip(s, "off") is True
    lock = _feature(tmp_path / "b")
    commit(lock, {"uv.lock": "l\n", "LICENSE-MIT": "l\n", "requirements.txt": "x==1\n"}, "l")
    assert docs_only_skip(resolve_scope(lock, "main"), "auto") is True  # no prose to review


# ----------------------------------------------------------------- backup copies


def _copies(scope):
    return {f.path: f.copy_of for f in scope.backup_copies}


def test_copy_of_a_modified_file_is_a_backup_copy(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5", "LINE5"), "archive/2026-12-01/a.py": TEN}, "x")
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert _copies(s) == {"archive/2026-12-01/a.py": "a.py"}
    assert [f.path for f in s.files] == ["a.py"]
    assert s.backup_copies[0].added_lines == 10  # still a full FileChange, for the tools
    # committed-only reviews take the new blob from HEAD, not the worktree
    s = resolve_scope(repo, "main", include_worktree=False, backup_copies="skip")
    assert _copies(s) == {"archive/2026-12-01/a.py": "a.py"}


def test_untracked_copy_of_a_modified_file_is_a_backup_copy(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5", "LINE5")}, "edit")
    write(repo, "archive/a.py", TEN)
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert _copies(s) == {"archive/a.py": "a.py"}
    assert "archive/a.py" in s.untracked and "archive/a.py" not in _by_path(s)


def test_copy_of_a_deleted_original_is_reviewed(tmp_path):
    repo = _feature(tmp_path)
    (repo / "a.py").unlink()
    write(repo, "archive/a.py", TEN)  # not committed: git sees a delete plus a new file
    s = resolve_scope(repo, "main", backup_copies="skip")
    # Unstaged, a move and an archive-then-delete look the same; once staged both are a rename,
    # which is reviewed. Skipping here could hide the only live copy of the file.
    assert s.backup_copies == []
    assert _by_path(s)["a.py"].status == "D" and "archive/a.py" in _by_path(s)


def test_uncommitted_move_keeps_the_moved_file_reviewed(tmp_path):
    repo = _feature(tmp_path, {"a.py": TEN, "use.py": "import a\n"})
    write(repo, "pkg/a.py", TEN)
    (repo / "a.py").unlink()
    write(repo, "use.py", "from pkg import a\n")
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert s.backup_copies == []
    assert {p: f.status for p, f in _by_path(s).items()} == {
        "a.py": "D", "use.py": "M", "pkg/a.py": "A",
    }


def test_second_copy_of_a_moved_original_is_reviewed(tmp_path):
    repo = _feature(tmp_path)
    (repo / "a.py").unlink()
    commit(repo, {"archive/one/a.py": TEN, "pkg/a.py": TEN}, "move and copy")
    s = resolve_scope(repo, "main", backup_copies="skip")
    # git pairs one of the two as the rename, by its own heuristics, so the other may be the
    # live file; neither is skipped while the original path is gone.
    (renamed,) = [f for f in s.files if f.status == "R"]
    assert renamed.old_path == "a.py"
    assert s.backup_copies == [] and len(s.files) == 2


def test_pure_rename_is_not_a_backup_copy(tmp_path):
    repo = _feature(tmp_path)
    (repo / "a.py").unlink()
    commit(repo, {"b.py": TEN}, "rename")
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert s.backup_copies == []
    assert _by_path(s)["b.py"].status == "R"


def test_crlf_worktree_copy_matches_the_lf_base_blob(tmp_path):
    # Git for Windows defaults to core.autocrlf=true: blobs are LF, worktree files CRLF.
    repo = _feature(tmp_path)
    _git(repo, "config", "core.autocrlf", "true")
    crlf = TEN.replace("\n", "\r\n").encode()
    (repo / "a.py").write_bytes(crlf.replace(b"line5", b"LINE5"))
    (repo / "archive").mkdir()
    (repo / "archive/a.py").write_bytes(crlf)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "archive and edit")
    (repo / "archive/b.py").write_bytes(crlf)  # an untracked copy too
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert _copies(s) == {"archive/a.py": "a.py", "archive/b.py": "a.py"}
    s = resolve_scope(repo, "main", include_worktree=False, backup_copies="skip")
    assert _copies(s) == {"archive/a.py": "a.py"}


def test_copy_of_an_unchanged_file_is_reviewed(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"README.md": "hello\n", "archive/a.py": TEN}, "x")  # a.py itself untouched
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert s.backup_copies == []
    assert set(_by_path(s)) == {"README.md", "archive/a.py"}


def test_edited_copy_is_reviewed(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5", "LINE5"), "archive/a.py": TEN + "extra\n"}, "x")
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert s.backup_copies == [] and "archive/a.py" in _by_path(s)


@pytest.mark.parametrize("kwargs", [{"backup_copies": "review"}, {}])  # {} is the default
def test_backup_copies_review_marks_nothing(tmp_path, kwargs):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5", "LINE5"), "archive/a.py": TEN}, "x")
    s = resolve_scope(repo, "main", **kwargs)
    assert s.backup_copies == []
    assert set(_by_path(s)) == {"a.py", "archive/a.py"}
    assert all(f.copy_of is None for f in s.files)


def test_empty_new_file_is_not_a_copy_of_an_empty_base_file(tmp_path):
    repo = _feature(tmp_path, {"pkg/__init__.py": "", "a.py": TEN})
    commit(repo, {"pkg/__init__.py": "x = 1\n", "pkg2/__init__.py": ""}, "x")
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert s.backup_copies == [] and "pkg2/__init__.py" in _by_path(s)


def test_archive_index_matches_no_base_blob_and_stays_reviewed(tmp_path):
    repo = _feature(tmp_path)
    commit(
        repo,
        {
            "a.py": TEN.replace("line5", "LINE5"),
            "archive/2026-12-01/a.py": TEN,
            "archive/2026-12-01/_INDEX.md": "# Archive\n\n- a.py: identical to the live file\n",
        },
        "x",
    )
    s = resolve_scope(repo, "main", backup_copies="skip")
    assert _copies(s) == {"archive/2026-12-01/a.py": "a.py"}
    assert "archive/2026-12-01/_INDEX.md" in _by_path(s)


def test_copy_hash_is_unchanged_by_the_split(tmp_path):
    repo = _feature(tmp_path)
    commit(repo, {"a.py": TEN.replace("line5", "LINE5"), "archive/a.py": TEN}, "x")
    assert (
        resolve_scope(repo, "main", backup_copies="skip").diff_hash
        == resolve_scope(repo, "main", backup_copies="review").diff_hash
    )


def test_hash_object_answer_of_the_wrong_length_leaves_every_path_unknown(tmp_path, monkeypatch):
    import subprocess

    from preflight_review import gitutil

    repo = make_repo(tmp_path, {"a.txt": "a\n", "b.txt": "b\n"})

    def short_answer(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout=b"0" * 40 + b"\n", stderr=b"")

    monkeypatch.setattr(gitutil, "run_bytes", short_answer)
    assert gitutil.worktree_blob_shas(repo, ["a.txt", "b.txt"]) == {"a.txt": None, "b.txt": None}
