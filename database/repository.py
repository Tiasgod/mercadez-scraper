from sqlalchemy import select,func,and_
from database.schema import tasks,prices,history,aliases_v5,proofs,session_observations,publication_log,category_registry
from core.circuit_breaker import reason
from core.continuation import RESUMABLE


def report(engine,source,cycle):
    with engine.connect() as c:
        status=dict(c.execute(select(tasks.c.status,func.count()).where(tasks.c.source==source,tasks.c.cycle==cycle).group_by(tasks.c.status)).all())
        total=sum(status.values())
        pending=sum(status.get(k,0) for k in RESUMABLE)
        block=reason(c,source)
        # Only evidence attached to the current observation is valid.
        joined=prices.join(proofs,and_(prices.c.source==proofs.c.source,prices.c.store==proofs.c.store,prices.c.sku==proofs.c.sku,prices.c.checked_at==proofs.c.checked_at))
        records=c.execute(select(func.count()).select_from(prices).where(prices.c.source==source)).scalar_one()
        verified=c.execute(select(func.count()).select_from(joined).where(prices.c.source==source)).scalar_one()
        stores=c.execute(select(tasks.c.store).where(tasks.c.source==source,tasks.c.cycle==cycle).distinct().order_by(tasks.c.store)).scalars().all()
        pages=c.execute(select(func.coalesce(func.sum(tasks.c.pages),0)).where(tasks.c.source==source,tasks.c.cycle==cycle)).scalar_one()
        outcome='CRITICAL' if block or status.get('BLOCKED') or status.get('CRITICAL') or (status.get('INVALID') and not pages and not status.get('DONE')) else 'EMPTY' if not total else 'COMPLETE' if status.get('DONE',0)==total else 'PARTIAL'
        by_store = {}
        for store,status_key,n in c.execute(select(tasks.c.store,tasks.c.status,func.count()).where(tasks.c.source==source,tasks.c.cycle==cycle).group_by(tasks.c.store,tasks.c.status)):
            by_store.setdefault(store,{})[status_key]=n
        session_join=prices.join(session_observations,and_(prices.c.source==session_observations.c.source,prices.c.store==session_observations.c.store,prices.c.sku==session_observations.c.sku,prices.c.checked_at==session_observations.c.checked_at))
        session_count=c.execute(select(func.count()).select_from(session_join).where(prices.c.source==source)).scalar_one()
        published=dict(c.execute(select(publication_log.c.association,func.count()).where(publication_log.c.source==source).group_by(publication_log.c.association)).all())
        images=c.execute(select(func.count()).select_from(prices).where(prices.c.source==source,prices.c.image_url.is_not(None),prices.c.image_url!='')).scalar_one()
        discovered=c.execute(select(func.count()).select_from(category_registry).where(category_registry.c.source==source)).scalar_one()
        limits=[dict(store=st,category=cat) for st,cat in c.execute(select(tasks.c.store,tasks.c.category).where(tasks.c.source==source,tasks.c.cycle==cycle,tasks.c.status=='LIMIT').order_by(tasks.c.store,tasks.c.category))]
        return dict(records_with_image=images,discovered_categories=discovered,limited_categories=limits,by_store=by_store,session_observations=session_count,published_associations=published,source=source,cycle=cycle,outcome=outcome,tasks=status,requested_tasks=total,requested_stores=stores,resumable_tasks=pending,task_completion_pct=round(100*status.get('DONE',0)/total,2) if total else 0,pages=pages,products=records,verified_observations=verified,unverified_observations=records-verified,canonical_products=c.execute(select(func.count(func.distinct(aliases_v5.c.catalog_key))).where(aliases_v5.c.source==source)).scalar_one(),history=c.execute(select(func.count()).select_from(history).where(history.c.source==source)).scalar_one(),blocked_reason=block)
