def take_snapshot(db, account_id):
    return db.read_balance(account_id)
