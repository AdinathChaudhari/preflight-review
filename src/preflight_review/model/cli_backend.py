"""`claude -p` subprocess backend."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import replace
from typing import Callable

from preflight_review.model.backend import (
    ModelRequest,
    ModelResult,
    claude_version,
)
from preflight_review.model.limits import result_limit
from preflight_review.proc import run_text

__all__ = ["CliBackend", "claude_version"]


def _parse_stdout(stdout: str) -> dict | None:
    stdout = stdout or ""
    try:
        data = json.loads(stdout)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("type") == "result":
            return data
    return None


# A retry with the same budget, turn or time cap hits the cap again and just spends it twice.
NO_RETRY_SUBTYPES = frozenset({"error_max_budget_usd", "error_max_turns", "error_timeout"})

# A Sonnet lane past 25 minutes is hung; a timeout fails the lane (reported as not reviewed).
DEFAULT_TIMEOUT_S = 1500

# Waits before each retry of a transient rate limit (HTTP 429): it clears within a minute.
# The account's usage limit is never retried (it holds until its reset).
TRANSIENT_LIMIT_WAITS_S = (20, 60)


class CliBackend:
    name = "cli"

    def __init__(
        self,
        claude_bin: str = "claude",
        runner: Callable = run_text,
        retries: int = 1,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.claude_bin = claude_bin
        self.runner = runner
        self.retries = retries
        self.timeout_s = timeout_s
        self.sleep = sleep

    def build_argv(self, req: ModelRequest, system_prompt_file: str) -> list[str]:
        """The `claude -p` command line.

        The system prompt goes in a file, not on the command line: with the packet in it, it
        runs to tens of kilobytes. Windows caps a whole command line at 32,767 characters, so
        `--system-prompt <text>` failed every lane there with WinError 206, and Linux caps a
        single argument at 128 KB. The user prompt already goes on stdin for the same reason.
        """
        argv = [
            self.claude_bin,
            "-p",
            "--model", req.model,
            "--output-format", "json",
            "--json-schema", json.dumps(req.schema, separators=(",", ":")),
            "--max-turns", str(req.max_turns),
        ]
        if req.max_budget_usd is not None:
            argv += ["--max-budget-usd", f"{req.max_budget_usd:.2f}"]
        if req.effort is not None:
            argv += ["--effort", req.effort]
        return argv + [
            "--setting-sources", "",
            "--system-prompt-file", system_prompt_file,
            "--no-session-persistence",
            "--permission-mode", "dontAsk",
            # claude.ai connectors and skills add ~3k tokens of tool/skill listings per call.
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--tools", ",".join(req.tools),
        ]

    def _attempt(self, req: ModelRequest) -> ModelResult:
        env = os.environ | {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        prompt_file = None
        try:
            # Every call writes its own file, because lanes run in parallel. delete=False and a
            # closed handle: on Windows a file still open for writing cannot be opened by the child.
            # Bytes, not text mode, so Windows does not rewrite the prompt's newlines.
            with tempfile.NamedTemporaryFile(
                "wb", prefix="preflight-system-", suffix=".txt", delete=False
            ) as f:
                prompt_file = f.name
                f.write(req.system_prompt.encode("utf-8"))
            proc = self.runner(
                self.build_argv(req, prompt_file),
                input=req.prompt,
                capture_output=True,
                cwd=req.cwd,
                timeout=self.timeout_s,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return ModelResult(
                ok=False, structured=None, subtype="error_timeout",
                error=f"timed out after {self.timeout_s}s"[:500],
            )
        except OSError as exc:
            return ModelResult(
                ok=False, structured=None, subtype="error_subprocess",
                error=str(exc)[:500],
            )
        except Exception as exc:  # run() must never raise
            return ModelResult(
                ok=False, structured=None, subtype="error_subprocess",
                error=f"{type(exc).__name__}: {exc}"[:500],
            )
        finally:
            if prompt_file is not None:
                try:
                    os.remove(prompt_file)
                except OSError:
                    pass
        data = _parse_stdout(getattr(proc, "stdout", "") or "")
        if data is None:
            stderr = getattr(proc, "stderr", "") or ""
            return ModelResult(
                ok=False, structured=None, subtype="error_subprocess",
                error=(stderr or f"unparseable output (exit {proc.returncode})")[:500],
            )
        subtype = str(data.get("subtype") or "error_unknown")
        structured = data.get("structured_output")
        ok = subtype == "success" and isinstance(structured, dict)
        error = None
        if not ok:
            if subtype == "success":
                subtype = "error_no_structured_output"
            errs = data.get("errors")
            err = data.get("result") or (
                "; ".join(map(str, errs)) if isinstance(errs, list) and errs else None
            )
            error = str(err or subtype)[:500]
        usage = data.get("usage") or {}
        model_usage = data.get("modelUsage") or {}
        model = next(iter(model_usage), None) or req.model
        return ModelResult(
            ok=ok,
            structured=structured if ok else None,
            subtype=subtype,
            error=error,
            cost_usd=float(data.get("total_cost_usd") or 0.0),
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            cache_read_tokens=int(usage.get("cache_read_input_tokens") or 0),
            cache_write_tokens=int(usage.get("cache_creation_input_tokens") or 0),
            duration_ms=int(data.get("duration_ms") or 0),
            num_turns=int(data.get("num_turns") or 0),
            model=model,
            raw=data,
        )

    def run(self, req: ModelRequest) -> ModelResult:
        attempts: list[ModelResult] = []
        retries_left = max(0, self.retries)
        waits = list(TRANSIENT_LIMIT_WAITS_S)
        while True:
            result = self._attempt(req)
            attempts.append(result)
            if result.ok or result.subtype in NO_RETRY_SUBTYPES:
                break
            limit = result_limit(result)
            if limit is not None:
                # A usage limit holds until its reset: a retry fails the same way. A 429 rate
                # limit clears in a minute: wait and retry (a separate allowance from
                # `retries`). One that survives the waits trips the breaker.
                if limit.transient and waits:
                    self.sleep(waits.pop(0))
                    continue
                break
            if retries_left <= 0:
                break
            retries_left -= 1
        last = attempts[-1]
        if len(attempts) == 1:
            return last
        # Report what every attempt spent so cost.calls matches the cost total.
        return replace(
            last,
            cost_usd=sum(a.cost_usd for a in attempts),
            input_tokens=sum(a.input_tokens for a in attempts),
            output_tokens=sum(a.output_tokens for a in attempts),
            cache_read_tokens=sum(a.cache_read_tokens for a in attempts),
            cache_write_tokens=sum(a.cache_write_tokens for a in attempts),
            duration_ms=sum(a.duration_ms for a in attempts),
            num_turns=sum(a.num_turns for a in attempts),
        )
