import random
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from urllib.parse import urlsplit, urlunsplit

import networkx as nx
from fastapi import HTTPException
from sqlalchemy import func

from db import Offer, Order, OrderItem, Site, Supplier


def normalize_url(value):
    v = value.strip()
    u = urlsplit(v if "://" in v else "https://" + v)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username
        or u.password
        or re.search(r"[\s\\]", v)
    ):
        raise ValueError("Укажите URL сайта")
    host = u.hostname.encode("idna").decode().lower()
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9-]+", host):
        raise ValueError("Некорректный домен")
    port = u.port
    if port and (u.scheme, port) not in {("http", 80), ("https", 443)}:
        host += f":{port}"
    return urlunsplit((u.scheme, host, u.path or "/", u.query, ""))


def exclude_ids(db, uid, acceptor, ignore_order=None):
    target = urlsplit(normalize_url(acceptor))
    root = target.path == "/" and not target.query
    excluded = set()
    rows = (
        db.query(OrderItem.acceptor, func.coalesce(OrderItem.client_domain, Site.domain))
        .select_from(OrderItem)
        .join(Order)
        .join(Site, Site.id == OrderItem.site_id)
        .filter(Order.user_id == uid, Order.paid_at.isnot(None), OrderItem.status != "unavailable")
    )
    if ignore_order is not None:
        rows = rows.filter(Order.id != ignore_order)
    for url, sid in rows:
        try:
            old = urlsplit(normalize_url(url))
        except ValueError:
            continue
        if old.netloc.removeprefix("www.") == target.netloc.removeprefix("www.") and (
            root or (target.path, target.query) == (old.path, old.query)
        ):
            excluded.add(sid)
    if not excluded:
        return set()
    return {sid for sid, domain in db.query(Site.id, Site.domain) if domain in excluded}


def offers(db):
    return (
        db.query(Offer.site_id, Offer.supplier_id, Offer.price)
        .join(Supplier)
        .join(Site, Offer.site_id == Site.id)
        .filter(
            Offer.price >= 0, Offer.active.is_(True), Supplier.active.is_(True), Site.is_active.is_(True)
        )
    )


def validate_filters(filters):
    supported = {"q", "country", "category", "language", "drMin", "drMax", "trafficMin"}
    if set(filters) - supported:
        raise ValueError("Неизвестный фильтр")
    result = {}
    for k, v in filters.items():
        if k in {"language", "category", "trafficMin"}:
            continue
        if not isinstance(v, (str, int)) or len(str(v)) > (4096 if k == "country" else 255):
            raise ValueError("Проверьте значение фильтра")
        if k in {"drMin", "drMax"} and v != "":
            v = int(v)
            if not 0 <= v <= 100:
                raise ValueError("Проверьте числовой фильтр")
        result[k] = str(v)
    if result.get("drMin") and result.get("drMax") and int(result["drMin"]) > int(result["drMax"]):
        raise ValueError("Нижняя граница DR выше верхней")
    return result


def catalog(db, f):
    try:
        f = validate_filters(
            {k: v for k, v in f.items() if k not in {"page", "limit", "desc", "sort", "index"}}
        )
    except ValueError as e:
        raise HTTPException(422, str(e))
    available = (
        db.query(Offer.site_id)
        .join(Supplier)
        .filter(Offer.price >= 0, Offer.active.is_(True), Supplier.active.is_(True))
    )
    q = db.query(Site).filter(Site.is_active.is_(True), Site.id.in_(available))
    if f.get("q"):
        q = q.filter(Site.domain.contains(f["q"].strip().lower(), autoescape=True))
    if f.get("country"):
        q = q.filter(Site.country.in_(f["country"].split(",")))
    for key, col, lower in (
        ("drMin", Site.dr, True),
        ("drMax", Site.dr, False),
    ):
        if f.get(key) not in (None, ""):
            try:
                value = int(f[key])
            except (TypeError, ValueError):
                raise HTTPException(422, "Проверьте числовой фильтр")
            q = q.filter(col >= value if lower else col <= value)
    return q


def _solve_worker(graph, output):
    try:
        output.send(("done", nx.network_simplex(graph)))
    except nx.NetworkXUnfeasible:
        output.send(("infeasible", None))
    finally:
        output.close()


def solve(graph):
    if graph.number_of_edges() < 10000:
        return nx.network_simplex(graph)
    import multiprocessing
    import os

    context = multiprocessing.get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    process = context.Process(target=_solve_worker, args=(graph, writer))
    process.start()
    writer.close()
    try:
        if not reader.poll(int(os.getenv("OPTIMIZER_TIMEOUT_SECONDS", "60"))):
            raise HTTPException(503, "Расчёт превысил отведённое время. Корзина и назначения сохранены")
        state, result = reader.recv()
        if state == "infeasible":
            raise nx.NetworkXUnfeasible
        return result
    finally:
        reader.close()
        if process.is_alive():
            process.terminate()
        process.join()


def auto_sites(db, groups, uid, price_limit, seed, whole=False, ignore_order=None):
    prices = dict(offers(db).with_entities(Offer.site_id, func.min(Offer.price)).group_by(Offer.site_id))
    eligible = [sid for sid, price in prices.items() if price <= price_limit]
    rng = random.Random(seed)
    rng.shuffle(eligible)
    n = sum(g.count for g in groups)
    if n > len(eligible):
        raise HTTPException(400, f"Доступно уникальных сайтов: {len(eligible)}, требуется {n}")
    if not any(g.exclude or g.filters for g in groups):
        ordered = eligible if whole else sorted(eligible, key=prices.get)
        ids = iter(ordered)
        return [(i, g, next(ids)) for i, g in enumerate(groups) for _ in range(g.count)]
    # Sites with the same eligibility and price are interchangeable in the flow.
    # This keeps a broad filter from introducing one graph edge per site per group.
    mask = dict.fromkeys(eligible, 0)
    for i, g in enumerate(groups):
        allowed = set(eligible)
        if g.filters:
            allowed.intersection_update(s for s, in catalog(db, g.filters).with_entities(Site.id))
        if g.exclude:
            allowed.difference_update(exclude_ids(db, uid, g.acceptor, ignore_order))
        for sid in allowed:
            mask[sid] |= 1 << i
    buckets = defaultdict(list)
    for sid in eligible:
        if mask[sid]:
            buckets[(mask[sid], 0 if whole else int(prices[sid] * 10000))].append(sid)
    graph = nx.DiGraph()
    graph.add_node("source", demand=-n)
    graph.add_node("sink", demand=n)
    for i, g in enumerate(groups):
        graph.add_edge("source", i, capacity=g.count, weight=0)
    scale = n * len(buckets) + 1
    for tie, (bucket, ids) in enumerate(buckets.items()):
        valid, cost = bucket
        graph.add_edge(bucket, "sink", capacity=len(ids), weight=cost * scale + tie)
        for i, g in enumerate(groups):
            if valid & (1 << i):
                graph.add_edge(i, bucket, capacity=min(g.count, len(ids)), weight=0)
    try:
        _, flow = solve(graph)
    except nx.NetworkXUnfeasible:
        capacity = nx.maximum_flow_value(graph, "source", "sink")
        raise HTTPException(400, f"С учётом фильтров доступно {capacity} из {n} размещений")
    return [
        (i, g, buckets[bucket].pop())
        for i, g in enumerate(groups)
        for bucket, count in flow[i].items()
        for _ in range(count)
    ]


def daily_counts(n, days, randomized, seed):
    if not randomized or days == 1:
        return [n // days + int(i < n % days) for i in range(days)]
    rng = random.Random(seed)
    base = int(n >= days)
    remainder = n - base * days
    if n < days:
        chosen = set(rng.sample(range(days), n))
        return [int(i in chosen) for i in range(days)]
    weights = [rng.random() + 0.00001 for _ in range(days)]
    scale = remainder / sum(weights)
    counts = [base + int(w * scale) for w in weights]
    for i in rng.sample(range(days), n - sum(counts)):
        counts[i] += 1
    if remainder and len(set(counts)) == 1:
        counts[0] += 1
        counts[-1] -= 1
    return counts


def schedule(group, n):
    first = group.get("date_from") if group.get("useDates") else None
    last = group.get("date_to") or first
    if not first:
        return {"tomorrow": n} if n else {}
    first, last = date.fromisoformat(first), date.fromisoformat(last)
    days = (last - first).days + 1
    if not 1 <= days <= 3660:
        raise ValueError("Проверьте период размещения (до 3660 дней)")
    counts = daily_counts(n, days, group.get("randomDates"), group.get("seed", 0))
    return {(first + timedelta(days=i)).isoformat(): c for i, c in enumerate(counts)}


def allocations(db, items):
    """Compress identical offer sets by donor. Only ten quota edges per participating supplier."""
    options = defaultdict(list)
    for sid, supplier, price in offers(db):
        options[sid].append((price, supplier))
    positions = defaultdict(list)
    plan_a, missing = {}, []
    for item in items:
        if getattr(item, "client_domain", None) and item.client_domain != item.site.domain:
            missing.append(item.id)
        else:
            positions[item.site_id].append(item.id)
    for sid, ids in positions.items():
        if not options[sid]:
            missing.extend(ids)
            continue
        price, supplier = min(options[sid])
        plan_a.update((i, (supplier, price)) for i in ids)
    active = sorted({s for s, _ in plan_a.values()})
    baseline_counts = Counter(s for s, _ in plan_a.values())
    if len(active) <= 1 or min(baseline_counts.values()) >= 10:
        return plan_a, plan_a.copy(), missing
    # Coalesce donors with identical eligible offers. Costs and quotas depend only
    # on the offer matrix, not on how many domains have each row of that matrix.
    compressed = defaultdict(list)
    for sid, ids in positions.items():
        signature = tuple(sorted((p, s) for p, s in options[sid] if s in active))
        if signature:
            compressed[signature].extend(ids)
    positions = {idx: ids for idx, ids in enumerate(compressed.values())}
    options = {idx: signature for idx, signature in enumerate(compressed)}
    n = len(plan_a)
    graph = nx.DiGraph()
    graph.add_node("sink", demand=n - len(active))
    max_cost = max(int(p * 10000) for sid in positions for p, s in options[sid] if s in active)
    tie_scale = n * len(active) + 1
    square_reward = (n * max_cost + 1) * tie_scale
    coverage_reward = (100 * len(active) + 1) * square_reward
    for index, s in enumerate(active):
        sup = ("supplier", s)
        graph.add_node(sup, demand=1)
        graph.add_edge(sup, "sink", capacity=n, weight=0)
        for k in range(2, 11):
            slot = (s, k)
            graph.add_edge(sup, slot, capacity=1, weight=-coverage_reward - (21 - 2 * k) * square_reward)
            graph.add_edge(slot, "sink", capacity=1, weight=0)
    for sid, ids in positions.items():
        if not options[sid]:
            continue
        graph.add_node(sid, demand=-len(ids))
        for p, s in options[sid]:
            if s in active:
                graph.add_edge(
                    sid,
                    ("supplier", s),
                    capacity=len(ids),
                    weight=int(p * 10000) * tie_scale + active.index(s),
                )
    _, flow = solve(graph)
    plan_b = {}
    for sid, ids in positions.items():
        remaining = iter(ids)
        for price, s in sorted(options[sid]):
            for _ in range(flow[sid].get(("supplier", s), 0)):
                plan_b[next(remaining)] = (s, price)
    return plan_a, plan_b, missing
