"""Guard for the Windows fixes: nothing in src/ or tests/ may depend on the locale code page.

On Windows the default text encoding is cp1252, so a subprocess or a text-mode file that
does not name UTF-8 fails on the first non-ASCII byte in a diff. These tests fail the build
when a new call site forgets, instead of waiting for a Windows user to report it.
"""

from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SRC = TESTS.parent / "src" / "preflight_review"

# Everything in `subprocess` that starts a child. Only proc.py may touch it, so that every
# child is decoded as UTF-8 and found through PATH/PATHEXT.
SUBPROCESS_STARTERS = {"run", "Popen", "check_output", "check_call", "call"}


def _is_name(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _mode(call: ast.Call, position: int) -> str | None:
    """The literal `mode` of an open-like call; "r" when absent, None when not a literal."""
    node = call.args[position] if len(call.args) > position else None
    for kw in call.keywords:
        if kw.arg == "mode":
            node = kw.value
    if node is None:
        return "r"
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _has_kw(call: ast.Call, name: str) -> bool:
    return any(kw.arg == name for kw in call.keywords)


def call_problem(call: ast.Call) -> str | None:
    """What is wrong with a text-mode file call that names no encoding; None when it is fine."""
    func = call.func
    text = next((kw.value for kw in call.keywords if kw.arg == "text"), None)
    if isinstance(text, ast.Constant) and text.value is True and not _has_kw(call, "encoding"):
        return "text=True without encoding= (decodes the child's output with the locale)"
    if _is_name(func, "open"):
        kind, mode = "open(", _mode(call, 1)
    elif isinstance(func, ast.Attribute) and func.attr == "open":
        kind, mode = ".open(", _mode(call, 0)
    elif isinstance(func, ast.Attribute) and func.attr == "fdopen" and _is_name(func.value, "os"):
        kind, mode = "os.fdopen(", _mode(call, 1)
    elif isinstance(func, ast.Attribute) and func.attr == "read_text":
        kind, mode = ".read_text(", "r"
        if call.args:  # read_text(encoding, errors): the first positional is the encoding
            return None
    elif isinstance(func, ast.Attribute) and func.attr == "write_text":
        kind, mode = ".write_text(", "w"
        if len(call.args) >= 2:  # write_text(data, encoding)
            return None
    else:
        return None
    binary = mode is not None and "b" in mode
    if binary or _has_kw(call, "encoding"):
        return None
    return f"{kind}...) in text mode without encoding="


def encoding_problems(source: str, allow_subprocess: bool = False) -> list[tuple[int, str]]:
    """(line, what) for each subprocess use and each text-mode file call without encoding=."""
    problems = []
    for node in ast.walk(ast.parse(source)):
        if (
            not allow_subprocess
            and isinstance(node, ast.Attribute)
            and _is_name(node.value, "subprocess")
            and node.attr in SUBPROCESS_STARTERS
        ):
            problems.append((node.lineno, f"subprocess.{node.attr} outside proc.py"))
        if isinstance(node, ast.Call) and (what := call_problem(node)):
            problems.append((node.lineno, what))
    return sorted(problems)


def test_src_never_depends_on_the_locale_encoding():
    found = []
    for path in sorted(SRC.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for line, what in encoding_problems(source, allow_subprocess=path.name == "proc.py"):
            found.append(f"{path.relative_to(SRC.parent)}:{line}: {what}")
    assert not found, "\n".join(found)


def test_tests_never_depend_on_the_locale_encoding():
    # Tests read reports and learnings the code writes as UTF-8 and assert on non-ASCII text,
    # so a test-side read without encoding= fails on the Windows job's cp1252. Tests may start
    # subprocesses themselves; their text-mode output must still name UTF-8.
    found = []
    for path in sorted(TESTS.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for line, what in encoding_problems(source, allow_subprocess=True):
            found.append(f"{path.relative_to(TESTS.parent)}:{line}: {what}")
    assert not found, "\n".join(found)


def test_guard_flags_each_kind_of_violation():
    bad = (
        "import os, subprocess\n"
        "subprocess.run(['git'])\n"
        "runner = subprocess.run\n"
        "open('f')\n"
        "open('f', 'w')\n"
        "p.open('a')\n"
        "p.read_text()\n"
        "p.read_text(errors='replace')\n"
        "p.write_text('x')\n"
        "os.fdopen(fd, 'w')\n"
        "run(['git'], text=True)\n"
    )
    assert [line for line, _ in encoding_problems(bad)] == [2, 3, 4, 5, 6, 7, 8, 9, 10, 11]


def test_guard_accepts_explicit_encoding_and_binary_modes():
    good = (
        "import os\n"
        "open('f', encoding='utf-8')\n"
        "open('f', 'rb')\n"
        "p.open('wb')\n"
        "p.open('a', encoding='utf-8')\n"
        "p.read_text(encoding='utf-8')\n"
        "p.write_text('x', encoding='utf-8')\n"
        "os.fdopen(fd, 'w', encoding='utf-8')\n"
        "os.fdopen(fd, 'wb')\n"
        "run(['git'], text=True, encoding='utf-8')\n"
    )
    assert encoding_problems(good) == []
