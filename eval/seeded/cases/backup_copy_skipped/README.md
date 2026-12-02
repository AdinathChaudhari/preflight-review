# backup_copy_skipped

One commit archives `app/pricing.py` under `archive/2026-12-01/app/` (a byte-identical copy of the base file), edits the live file with a planted bug (`percent` is no longer divided by 100) and adds an `archive/2026-12-01/_INDEX.md` that wrongly says the live file still divides.

With `backup_copies: skip` (the default) the copy matches the base blob of `app/pricing.py`, which the diff modifies, so it stays out of the model stages and the report lists it as a backup copy. `_INDEX.md` matches no base blob, so it is still reviewed: the 11-06 objection to a blanket `!archive/**` filter. Both goldens are on reviewed paths; the copy gets none, and a finding anchored on it would be a false positive.

The golden for `_INDEX.md` carries its own `file`; the planted bug uses `meta.json`'s. The fake backend returns canned answers whatever the prompt holds, so `tests/test_backup_copies.py` and `tests/test_eval_runner.py` check the skip itself.
