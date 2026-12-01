from sqlalchemy import select
from database.schema import tasks
from database.upsert import upsert

def load(conn,key):
    return conn.execute(select(tasks).filter_by(**key)).mappings().first()

def save(conn,key,cursor,status,pages,error=None):
    upsert(conn,tasks,[dict(**key,cursor=cursor,status=status,pages=pages,error=error)],list(key))
