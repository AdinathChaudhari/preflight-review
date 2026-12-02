"""`tool sync`: pull the remote catalogue into the local cache."""


def sync(fetch, cache):
    try:
        items = fetch()
    except ConnectionError:
        return cache.read()  # remote unreachable: keep working from the cached copy
    cache.write(items)
    return items
