"""Per-branch spend and deep-review record (.preflight/ledger.json).

Kept apart from state.json on purpose: 1.4.0 and earlier load `BranchState(**b)` and fail on
any key they do not know, so new per-branch data in state.json would break an older install
reading the same checkout. Older versions never read this file.

A damaged or unreadable ledger is treated as empty: it guards cost, it must never stop a
review on its own.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

LEDGER_PATH = Path(".preflight/ledger.json")


@dataclass
class BranchLedger:
    spent_usd: float = 0.0  # model spend of every run on this branch that made calls
    runs: int = 0  # runs that made model calls (paused ones included)
    # Paths reviewed cleanly at deep depth on this branch. Under `mode: auto` with
    # `auto.deep_once`, such a path is reviewed at standard depth from then on.
    deep_reviewed: list[str] = field(default_factory=list)


def load_ledger(repo_root: Path) -> dict[str, BranchLedger]:
    path = Path(repo_root) / LEDGER_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, BranchLedger] = {}
    branches = data.get("branches") if isinstance(data, dict) else None
    if not isinstance(branches, dict):
        return out
    for name, b in branches.items():
        if not isinstance(b, dict):
            continue
        try:
            spent = float(b.get("spent_usd") or 0.0)
            runs = int(b.get("runs") or 0)
        except (TypeError, ValueError, OverflowError):
            spent, runs = 0.0, 0
        if not math.isfinite(spent) or spent < 0:
            spent = 0.0
        runs = max(runs, 0)
        deep = b.get("deep_reviewed") or []
        out[str(name)] = BranchLedger(
            spent_usd=spent, runs=runs,
            deep_reviewed=[str(p) for p in deep] if isinstance(deep, list) else [],
        )
    return out


def save_ledger(repo_root: Path, ledger: dict[str, BranchLedger]) -> None:
    path = Path(repo_root) / LEDGER_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "branches": {k: asdict(v) for k, v in sorted(ledger.items())}}
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".ledger-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, sort_keys=True, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
