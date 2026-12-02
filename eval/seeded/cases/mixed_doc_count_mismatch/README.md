# mixed_doc_count_mismatch

Class: a mixed diff (code and a changelog) where the changelog's summary count disagrees with the
breakdown it introduces. The code change is correct and plain; the only defect is in the notes.

- `before/`: base tree on `main` (the import validator without the quantity check).
- `commits/01-validate-qty/`: adds the quantity check and `docs/RELEASE_NOTES.md`. The summary
  says 3 items, 2 fixed and 1 declined; the lists below it hold 1 fixed and 2 declined. The one
  fixed item is the quantity check this commit adds; the declined items need no code. So every
  other claim in the notes holds against `rows.py`, and the count is the only defect.

Item (c) of the `docs_claims` lens: counts that disagree. A real run dropped this kind of finding
in the prefilter as a docs file, because both quotes come from the same changed doc and the
category was `data_integrity`. The golden is on the summary line (5-6).
