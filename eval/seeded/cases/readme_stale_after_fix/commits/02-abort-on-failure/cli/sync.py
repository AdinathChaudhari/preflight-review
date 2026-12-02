"""`tool sync`: pull the remote catalogue into the local cache."""
import sys


def sync(fetch, cache):
    try:
        items = fetch()
    except ConnectionError as exc:
        # A stale cache hid an outage for days, so a failed sync now ends the command.
        print(f"sync failed: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    cache.write(items)
    return items
