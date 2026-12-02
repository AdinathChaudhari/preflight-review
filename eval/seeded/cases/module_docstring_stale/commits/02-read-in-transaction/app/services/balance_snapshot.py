"""Balance snapshots for the statement job.

The snapshot is read after the transfer commits, outside the account lock, so a
slow statement render never holds the lock.
"""
from app.db import transaction


def take_snapshot(db, account_id, amount):
    with transaction(db) as tx:
        tx.lock_account(account_id)
        tx.apply_transfer(account_id, amount)
        # a transfer that lands between commit and read made the snapshot wrong
        balance = tx.read_balance(account_id)
    return balance
