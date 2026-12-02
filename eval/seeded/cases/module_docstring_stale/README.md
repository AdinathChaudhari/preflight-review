# module_docstring_stale

Class: a module docstring written in commit 1 states when and where a value is read; commit 2 is a
review fix that moves the read to a different place; the docstring is not updated. Nothing in the
code is wrong. The docstring now states behaviour the code no longer has (lens correctness item
`[stale-comment]`).

- `before/`: base tree on `main` (a one-line `take_snapshot`).
- `commits/01-add-snapshot/`: adds the module docstring ("read after the transfer commits, outside
  the account lock") and a `take_snapshot` that does exactly that.
- `commits/02-read-in-transaction/`: reads the balance inside the transaction, under the lock. The
  docstring is not touched.

The net diff adds the docstring and the final function, so the stale lines are added lines (inline
lane) and the golden is on the docstring (lines 3-4). No prose doc is in this diff, so the
`docs_claims` lens does not run; the finding comes from the correctness lens.
