"""Only explicit child category identifiers supplied by catalog metadata.
Discovered paths are candidates, not a claim of complete coverage.
"""
import re
from sqlalchemy import select
from database.schema import category_registry
from database.upsert import upsert

MAX_DISCOVERED = 128


def children(data, parent_id):
    search=data.get('productSearch')
    if not isinstance(search,dict): return ()
    found=[]
    for key in ('subCategories','subcategories'):
        values=search.get(key)
        if not isinstance(values,list): continue
        for child in values:
            if not isinstance(child,dict): continue
            value=child.get('cgid') or child.get('categoryId') or child.get('id')
            if isinstance(value,str) and value!=parent_id and re.fullmatch(r'[A-Za-z0-9_-]{1,100}',value) and value not in found:
                found.append(value)
    return tuple(found[:MAX_DISCOVERED])


def restore(engine, source, plan, categories, selected=None):
    with engine.connect() as conn:
        rows=conn.execute(select(category_registry).where(category_registry.c.source==source)).mappings().all()
    for row in rows:
        code,path=row['store'],row['path']
        if code not in categories: continue
        if selected and not any(path==x or path.startswith(x+'/') for x in selected): continue
        mapping=plan['stores'][code]['categories']
        if path not in mapping and row['category_id'] not in mapping.values():
            mapping[path]=row['category_id']; categories[code].append(path)


def register(conn, source, store, parent, identifiers, mapping):
    existing=conn.execute(select(category_registry.c.path,category_registry.c.category_id).where(category_registry.c.source==source,category_registry.c.store==store)).all()
    known=set(mapping.values()) | {r[1] for r in existing}
    result=[]
    for ident in identifiers:
        path=parent+'/@'+ident
        if ident in known or len(path)>200 or len(existing)+len(result)>=MAX_DISCOVERED: continue
        known.add(ident); result.append(dict(source=source,store=store,path=path,category_id=ident))
    upsert(conn,category_registry,result,['source','store','path'])
    return result
