"""Canonical staging catalog; preserve existing aliases and image metadata."""
from collections import defaultdict
from dataclasses import dataclass, field
from sqlalchemy import select, or_, and_
from database.schema import catalog_v5, aliases_v5, prices, ensure_schema
from database.upsert import upsert


def gtin(value):
    s = str(value or '').strip()
    if len(s) not in (8, 12, 13, 14) or not s.isascii() or not s.isdigit():
        return None
    if (sum(int(n) * (3 if i % 2 == 0 else 1) for i, n in enumerate(reversed(s[:-1]))) + int(s[-1])) % 10:
        return None
    return s.zfill(14)


@dataclass
class CatalogResult:
    new_aliases: int = 0
    images: dict = field(default_factory=dict)
    conflicts: set = field(default_factory=set)


def sync_rows(conn, source, rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row['sku']].append(row)
    result = CatalogResult()
    if not grouped:
        return result
    # One join for aliases and their metadata; only unknown keys need another read.
    joined = aliases_v5.join(catalog_v5, aliases_v5.c.catalog_key == catalog_v5.c.catalog_key)
    q = select(aliases_v5.c.sku, catalog_v5).select_from(joined).where(aliases_v5.c.source == source, aliases_v5.c.sku.in_(grouped))
    old = {r['sku']: r for r in conn.execute(q).mappings()}
    existing = {r['catalog_key']: {k: r[k] for k in catalog_v5.c.keys()} for r in old.values()}
    entries = {}
    links = []
    keys = {}
    for sku, values in grouped.items():
        codes = {g for r in values if (g := gtin(r.get('ean')))}
        previous = old.get(sku)
        known_gtin = previous['gtin'] if previous else None
        if len(codes) > 1 or (known_gtin and codes and known_gtin not in codes):
            result.conflicts.add(sku)
            print(f'[CATALOGO] GTIN conflitante SKU={sku}; observacao ignorada', flush=True)
            continue
        g = next(iter(codes)) if codes else None
        key = previous['catalog_key'] if previous else (f'gtin:{g}' if g else f'sku:{source}:{sku}')
        if g and key.startswith('gtin:') and key != f'gtin:{g}':
            result.conflicts.add(sku)
            continue
        name = next((r['name'] for r in values if r.get('name')), None)
        if not name:
            result.conflicts.add(sku)
            continue
        image = next((r['image_url'] for r in values if r.get('image_url')), None)
        if key not in entries:
            entries[key] = dict(catalog_key=key, name=name, gtin=g, image_url=image)
        elif not entries[key]['image_url']:
            entries[key]['image_url'] = image
        keys[sku] = key
        if not previous:
            links.append(dict(source=source, sku=sku, catalog_key=key))
    unknown = set(entries) - set(existing)
    if unknown:
        existing.update({r['catalog_key']: dict(r) for r in conn.execute(select(catalog_v5).where(catalog_v5.c.catalog_key.in_(unknown))).mappings()})
    changed = []
    final_images = {}
    for key, incoming in entries.items():
        prev = existing.get(key)
        row = dict(prev) if prev else dict(incoming)
        if prev:
            row['image_url'] = prev['image_url'] or incoming['image_url']
            # Record a previously missing valid GTIN without remapping a legacy alias.
            row['gtin'] = prev['gtin'] or incoming['gtin']
        if not prev or row != prev:
            changed.append(row)
        final_images[key] = row['image_url']
    upsert(conn, catalog_v5, changed, ['catalog_key'])
    upsert(conn, aliases_v5, links, ['source','sku'])
    result.new_aliases = len(links)
    result.images = {sku: final_images[key] for sku, key in keys.items()}
    return result


def sync_existing(engine, source, batch_size=500):
    from core.orchestrator import execution_lock
    count = links = conflicts = 0
    with execution_lock(engine):
        ensure_schema(engine)
        last = None
        while True:
            with engine.begin() as conn:
                # Only missing aliases and genuinely missing images need backfill.
                join = prices.outerjoin(aliases_v5, and_(prices.c.source == aliases_v5.c.source, prices.c.sku == aliases_v5.c.sku)).outerjoin(catalog_v5, aliases_v5.c.catalog_key == catalog_v5.c.catalog_key)
                q = select(prices.c.sku).select_from(join).where(prices.c.source == source, or_(aliases_v5.c.sku.is_(None), and_(catalog_v5.c.image_url.is_(None), prices.c.image_url.is_not(None)))).distinct().order_by(prices.c.sku).limit(batch_size)
                if last is not None:
                    q = q.where(prices.c.sku > last)
                skus = conn.execute(q).scalars().all()
                if not skus:
                    break
                rows = conn.execute(select(prices.c.sku, prices.c.name, prices.c.ean, prices.c.image_url).where(prices.c.source == source, prices.c.sku.in_(skus)).order_by(prices.c.sku, prices.c.store)).mappings().all()
                result = sync_rows(conn, source, rows)
                links += result.new_aliases
                conflicts += len(result.conflicts)
                count += len(rows)
                last = skus[-1]
    return {'observations_read': count, 'new_aliases': links, 'conflicting_skus': conflicts}
