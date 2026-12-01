"""Is this install of preflight-review behind its git upstream? Local refs only, never fetches."""

from __future__ import annotations

from pathlib import Path

from preflight_review import __version__
from preflight_review.errors import GitError
from preflight_review.gitutil import run_git

# src/preflight_review/install_check.py -> the checkout root, when installed editable.
PACKAGE_CHECKOUT = Path(__file__).resolve().parents[2]


def commits_behind(checkout: Path = PACKAGE_CHECKOUT) -> int | None:
    """Commits on the upstream that HEAD lacks, or None when that cannot be known.

    None covers a wheel install, a checkout with no upstream, and a missing git. No fetch,
    so the count is as fresh as the last `git fetch` the user ran.
    """
    if not (checkout / ".git").exists():
        return None
    try:
        return int(run_git(["rev-list", "--count", "HEAD..@{u}"], checkout).strip())
    except (GitError, ValueError):
        return None


def stale_note(checkout: Path = PACKAGE_CHECKOUT) -> str | None:
    """One line for the report and doctor when the install is behind, else None."""
    behind = commits_behind(checkout)
    if not behind:
        return None
    return (f"preflight-review {__version__} is {behind} commits behind its upstream; "
            "run `git pull` in the checkout")
