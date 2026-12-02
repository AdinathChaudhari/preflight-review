# readme_stale_after_fix

Class: a README section written in commit 1 describes a fallback; commit 2 is a review fix that
removes the fallback; the README is not touched again. The contradiction is visible only by
reading the README against the final code, and the fix commit alone does not show the README.

- `before/`: base tree on `main` (`sync` with no error handling).
- `commits/01-add-fallback/`: `sync` falls back to the cached copy when the remote is down, and
  `cli/README.md` says so ("falls back to the cached copy ... exits 0").
- `commits/02-abort-on-failure/`: the fix. `sync` now prints an error and exits 2. The README is
  not changed.

The net diff adds the README and changes `cli/sync.py`, so the stale README line is an added
line (inline lane). The unchanged-line variant (lane `outside_diff`, `caused_by` set to the code
line) is covered by the lens unit tests, not by a seed.
