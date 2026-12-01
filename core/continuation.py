"""Resume only already registered tasks. No new requests for terminal limits."""
from datetime import date, timedelta
from sqlalchemy import select, func
from database.schema import tasks
from core.circuit_breaker import reason

RESUMABLE = frozenset({'PENDING', 'PAUSED', 'RUNNING', 'FAILED', 'PARTIAL'})
CRITICAL = frozenset({'CRITICAL', 'BLOCKED'})


def find_cycle(engine, source, target, lookback_days=1):
    """Oldest eligible cycle among the target day and the previous day."""
    lower = (date.fromisoformat(target) - timedelta(days=lookback_days)).isoformat()
    with engine.connect() as conn:
        if reason(conn, source):
            return None
        rows = conn.execute(select(tasks.c.cycle, tasks.c.status, func.count()).where(
            tasks.c.source == source, tasks.c.cycle >= lower, tasks.c.cycle <= target
        ).group_by(tasks.c.cycle, tasks.c.status)).all()
    by_cycle = {}
    for cycle, status, count in rows:
        by_cycle.setdefault(cycle, {})[status] = count
    for cycle in sorted(by_cycle):
        statuses = by_cycle[cycle]
        if not CRITICAL.intersection(statuses) and RESUMABLE.intersection(statuses):
            return cycle
    return None
