import re

import pytest

from preflight_review import prompts
from preflight_review.errors import SchemaError
from preflight_review.prompts import (
    PROMPT_NAMES,
    all_prompt_shas,
    load_prompt,
    prompt_sha,
    render,
)

HEADER_RE = re.compile(
    r"^<!-- preflight-review prompt: (\w+) v\d+ \| adapted from: .+ \| retrieved \d{4}-\d{2}-\d{2} -->$"
)
DUMMY = {"finding_json": "{}"}


@pytest.mark.parametrize("name", PROMPT_NAMES)
def test_loads(name):
    assert load_prompt(name).strip()


@pytest.mark.parametrize("name", PROMPT_NAMES)
def test_header_line(name):
    m = HEADER_RE.match(load_prompt(name).splitlines()[0])
    assert m and m.group(1) == name


def test_system_has_no_slots():
    assert "{{" not in load_prompt("system")


@pytest.mark.parametrize("name", ["lens_correctness", "lens_contracts_tests", "verifier"])
def test_renders_without_leftovers(name):
    out = render(name, **DUMMY)
    assert "{{" not in out


@pytest.mark.parametrize("name", PROMPT_NAMES)
def test_no_packet_slot(name):
    assert "{{packet}}" not in load_prompt(name)


def test_missing_slot_raises():
    with pytest.raises(SchemaError, match="finding_json"):
        render("verifier")


def test_slot_value_with_braces_not_rescanned():
    out = render("verifier", finding_json="code: {{x}} here")
    assert "code: {{x}} here" in out


def test_unknown_prompt_raises():
    with pytest.raises(SchemaError):
        load_prompt("nope")
    with pytest.raises(SchemaError):
        prompt_sha("nope")


def test_shas_deterministic_and_complete():
    a, b = all_prompt_shas(), all_prompt_shas()
    assert a == b and set(PROMPT_NAMES) <= set(a)
    assert list(a) == sorted(a)


def test_shas_change_when_bytes_change(monkeypatch):
    before = all_prompt_shas()
    orig = prompts._read_bytes
    monkeypatch.setattr(
        prompts, "_read_bytes", lambda n: orig(n) + (b"x" if n == "system" else b"")
    )
    after = all_prompt_shas()
    assert after["system"] != before["system"]
    assert after["verifier"] == before["verifier"]


def test_adapted_from_in_system_and_verifier():
    for n in ("system", "verifier"):
        assert "adapted from: research/v1/anthropic/02-code-review-plugin-prompt.md" in load_prompt(n).splitlines()[0]


def test_triage_batch_renders_with_files_slot():
    out = render("triage_batch", files="### a.py\n```diff\n+x\n```")
    assert "### a.py" in out and "{{" not in out and "NEEDS_REVIEW" in out
    with pytest.raises(SchemaError, match="files"):
        render("triage_batch")
    assert "triage" in PROMPT_NAMES and "triage_batch" in PROMPT_NAMES


def test_crlf_prompt_files_load_and_hash_like_lf(monkeypatch):
    from preflight_review import cli, prompts

    lf = prompts._read_bytes("system")
    assert b"\r\n" not in lf
    want_sha, want_all = prompts.prompt_sha("system"), cli.prompts_sha()
    real = prompts._read_bytes
    monkeypatch.setattr(prompts, "_read_bytes", lambda name: real(name).replace(b"\n", b"\r\n"))
    assert "\r" not in prompts.load_prompt("system")
    assert prompts.prompt_sha("system") == want_sha
    assert cli.prompts_sha() == want_all
