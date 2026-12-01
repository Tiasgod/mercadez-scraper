from sqlalchemy import select,func,and_
from database.schema import tasks,prices,history,aliases_v5,proofs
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
        return dict(source=source,cycle=cycle,outcome=outcome,tasks=status,requested_tasks=total,requested_stores=stores,resumable_tasks=pending,task_completion_pct=round(100*status.get('DONE',0)/total,2) if total else 0,pages=pages,products=records,verified_observations=verified,unverified_observations=records-verified,canonical_products=c.execute(select(func.count(func.distinct(aliases_v5.c.catalog_key))).where(aliases_v5.c.source==source)).scalar_one(),history=c.execute(select(func.count()).select_from(history).where(history.c.source==source)).scalar_one(),blocked_reason=block)
