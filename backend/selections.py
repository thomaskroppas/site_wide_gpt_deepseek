"""Ordered manual placements shared by cart review, scheduling and checkout."""

from collections import Counter

MAX_ITEMS = 500000


def quantities(target):
    amounts = target.get("quantities", {})
    return [(sid, amounts.get(str(sid), 1)) for sid in dict.fromkeys(target["siteIds"])]


def assignments(data):
    groups = data.get("groups", [])
    if data.get("mode") == "groups":
        for i, g in enumerate(groups):
            for sid, n in quantities(g):
                yield i, sid, n
    elif data.get("mode") == "sites":
        offset = 0
        for sid, n in quantities(data):
            offset = data.get("distribution", {}).get(f"offset:{sid}", offset)
            fixed = data.get("distribution", {}).get(str(sid))
            for i in range(len(groups)):
                count = (
                    fixed.get(str(i), 0)
                    if fixed is not None
                    else (n + len(groups) - 1 - (i - offset) % len(groups)) // len(groups)
                )
                if count:
                    yield i, sid, count
            offset = (offset + n) % len(groups)


def placements(data):
    """Expand in donor order, cycling over groups once per placement."""
    if data["mode"] == "groups":
        for i, sid, n in assignments(data):
            for _ in range(n):
                yield i, sid
        return
    from collections import deque

    size = len(data["groups"])
    offset = 0
    distribution = data.get("distribution", {})
    for sid, n in quantities(data):
        offset = distribution.get(f"offset:{sid}", offset)
        fixed = distribution.get(str(sid))
        if fixed is None:
            for j in range(n):
                yield (offset + j) % size, sid
        else:
            remaining = {int(k): v for k, v in fixed.items()}
            indices = deque((offset + j) % size for j in range(size) if remaining.get((offset + j) % size))
            while indices:
                i = indices.popleft()
                yield i, sid
                remaining[i] -= 1
                if remaining[i]:
                    indices.append(i)
        offset = (offset + n) % size


def counts(data):
    if data.get("mode") == "auto":
        return {
            i: (
                g["count"]
                if (g.get("count_requested") or g["count"] != 1 or g["anchor"] or g["acceptor"])
                else 0
            )
            for i, g in enumerate(data["groups"])
        }
    result = Counter()
    for i, _, n in assignments(data):
        result[i] += n
    return result
