from sqlalchemy import select,delete
from database.schema import blocks
from database.upsert import upsert

def reason(conn,source): return conn.execute(select(blocks.c.reason).where(blocks.c.source==source)).scalar_one_or_none()
def block(conn,source,message): upsert(conn,blocks,[dict(source=source,reason=message)],['source'])
def clear(conn,source): conn.execute(delete(blocks).where(blocks.c.source==source))
