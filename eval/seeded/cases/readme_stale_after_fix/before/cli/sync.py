"""`tool sync`: pull the remote catalogue into the local cache."""


def sync(fetch, cache):
    items = fetch()
    cache.write(items)
    return items
