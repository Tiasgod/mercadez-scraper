from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

def upsert(conn, table, rows, keys):
    if not rows: return
    factory = pg_insert if conn.dialect.name == 'postgresql' else sqlite_insert
    stmt = factory(table).values(rows)
    conn.execute(stmt.on_conflict_do_update(index_elements=keys,set_={k:stmt.excluded[k] for k in rows[0] if k not in keys}))
