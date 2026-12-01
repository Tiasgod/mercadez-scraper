from datetime import datetime, timezone, timedelta
from sqlalchemy import select, and_
from database.schema import prices, history, proofs, session_observations
from database.upsert import upsert
from database.catalog import sync_rows, gtin


def utc(t):
    return t.replace(tzinfo=timezone.utc) if t and t.tzinfo is None else t


def persist_page(conn, source, store, products, evidence=None, session_associated=False):
    unique = {}
    for p in products:
        if p.sku in unique and p != unique[p.sku]:
            raise ValueError('SKU conflitante no lote')
        unique[p.sku] = p
    if not unique:
        return {'written': 0, 'unchanged': 0, 'price_changes': 0, 'conflicts': 0}
    # Combine existing price and proof lookup in a single round trip.
    joined = prices.outerjoin(proofs, and_(prices.c.source==proofs.c.source, prices.c.store==proofs.c.store, prices.c.sku==proofs.c.sku, prices.c.checked_at==proofs.c.checked_at))
    joined = joined.outerjoin(session_observations, and_(prices.c.source==session_observations.c.source, prices.c.store==session_observations.c.store, prices.c.sku==session_observations.c.sku, prices.c.checked_at==session_observations.c.checked_at))
    q=select(session_observations.c.checked_at.label("session_at"), prices.c.sku, prices.c.name, prices.c.price, prices.c.available, prices.c.ean, prices.c.image_url, prices.c.checked_at, proofs.c.evidence.label('proof')).select_from(joined).where(prices.c.source==source, prices.c.store==store, prices.c.sku.in_(unique))
    existing = {r['sku']: r for r in conn.execute(q).mappings()}
    local_conflicts = {sku for sku, p in unique.items() if sku in existing and gtin(existing[sku]['ean']) and gtin(p.ean) and gtin(existing[sku]['ean']) != gtin(p.ean)}
    catalog = sync_rows(conn, source, [dict(sku=p.sku,name=p.name,ean=p.ean,image_url=p.image_url) for p in unique.values() if p.sku not in local_conflicts])
    now = datetime.now(timezone.utc)
    rows=[]; changes=[]; confirmed=[]; sessions=[]; unchanged=0; conflicts=set(catalog.conflicts) | local_conflicts
    for sku,p in unique.items():
        old=existing.get(sku)
        previous_gtin=gtin(old['ean']) if old else None
        incoming_gtin=gtin(p.ean)
        if sku in conflicts or (previous_gtin and incoming_gtin and previous_gtin!=incoming_gtin):
            conflicts.add(sku)
            print(f'[CATALOGO] SKU={sku} com identidade divergente; preco anterior preservado', flush=True)
            continue
        row=dict(source=source,store=store,sku=sku,name=p.name,price=p.price,available=p.available,ean=p.ean,image_url=catalog.images.get(sku) or p.image_url,checked_at=now)
        if old:
            for field in ('name','ean','image_url'):
                row[field]=old[field] or row[field]
            if old['price']!=p.price:
                changes.append(dict(source=source,store=store,sku=sku,old_price=old['price'],new_price=p.price,changed_at=now))
            if all(old[k]==row[k] for k in ('name','price','available','ean','image_url')):
                fresh = old['checked_at'] and now - utc(old['checked_at']) < timedelta(hours=6)
                if fresh and bool(evidence)==bool(old['proof']) and bool(session_associated)==bool(old['session_at']):
                    unchanged += 1
                    continue
        rows.append(row)
        if session_associated:
            sessions.append(dict(source=source,store=store,sku=sku,checked_at=now))
        if evidence:
            confirmed.append(dict(source=source,store=store,sku=sku,checked_at=now,evidence=evidence))
    upsert(conn,prices,rows,['source','store','sku'])
    upsert(conn,session_observations,sessions,['source','store','sku'])
    upsert(conn,proofs,confirmed,['source','store','sku'])
    if changes:
        conn.execute(history.insert(),changes)
    return dict(written=len(rows),unchanged=unchanged,price_changes=len(changes),conflicts=len(conflicts))
