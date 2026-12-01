"""Manual CLI for the V4.2 backend integration. Defaults to read-only preview."""
import argparse, json, os
from pathlib import Path
from database.connection import connect
from database.publication import Bridge
from database.schema import m

def main():
    p=argparse.ArgumentParser(); p.add_argument('command',choices=['init','review','publish']); p.add_argument('--manifest'); p.add_argument('--apply',action='store_true'); p.add_argument('--allow-create',action='store_true'); p.add_argument('--batch-size',type=int,default=500); a=p.parse_args()
    e=connect()
    if e.dialect.name!='postgresql': p.error('Bridge CLI requer PostgreSQL; testes usam SQLite isolado')
    if a.apply and os.getenv('PUBLICATION_APPROVED','').lower()!='true': p.error('Defina PUBLICATION_APPROVED=true somente após revisão')
    b=Bridge(e)
    if a.command=='init':
        if not a.apply: p.error('init exige --apply')
        m.create_all(e); b.init(); result={'initialized':True}
    elif a.command=='review':
        if not a.manifest: p.error('Informe --manifest')
        result=b.review(json.loads(Path(a.manifest).read_text(encoding='utf-8')),a.apply)
    else: result=b.publish(a.apply,a.batch_size,allow_create=a.allow_create)
    print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__': main()
