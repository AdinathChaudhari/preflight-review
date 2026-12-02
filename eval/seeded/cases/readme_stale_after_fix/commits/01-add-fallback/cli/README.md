# tool

A small catalogue CLI.

## Commands

### `tool sync`

Pulls the remote catalogue and writes it to the local cache.

If the remote is unreachable, `sync` falls back to the cached copy, prints the cached
items and exits 0. Run it from cron without a wrapper.

### `tool list`

Lists the items in the local cache.
