from sqlalchemy import create_engine, select, func
from core.budget import Budget
from core.continuation import find_cycle
from core.orchestrator import run
from database.schema import m, prices, tasks, history, proofs
from database.repository import report
from database.staging import persist_page
from database.catalog import sync_existing
from connectors.base import InvalidSource
from models.store import Store
from models.execution import Page
from models.product import Product
from validators.store import catalog_store_evidence
from core.source_plan import load_plan
import pytest


def engine():
    e=create_engine('sqlite://'); m.create_all(e); return e


def product(sku='A', price='12.00', ean=None, image=None):
    return Product(sku=sku,name='Produto',price=price,available=True,ean=ean,image_url=image)


S=[Store(code='22',name='Poa',verified=False)]


def test_budget_pause_and_resume():
    e=engine(); budget=Budget(); calls=[]
    class Pause:
        def fetch(self,store,cat,cursor):
            calls.append((cat,cursor)); budget.stop()
            return Page(store.code,[product()], '40')
    assert not run(e,Pause(),'nagumo',S,['a','b'],'2026-12-01',budget)
    r=report(e,'nagumo','2026-12-01')
    assert r['tasks']=={'PAUSED':1,'PENDING':1} and r['products']==1
    assert r['outcome']=='PARTIAL' and r['resumable_tasks']==2
    assert find_cycle(e,'nagumo','2026-12-02')=='2026-12-01'
    class Resume:
        def fetch(self,store,cat,cursor):
            calls.append((cat,cursor)); return Page(store.code,[product(cat)],None)
    assert run(e,Resume(),'nagumo',S,['a','b','new'],'2026-12-01',resume_only=True)
    assert calls==[('a',None),('b',None),('a','40')]
    assert report(e,'nagumo','2026-12-01')['outcome']=='COMPLETE'
    assert find_cycle(e,'nagumo','2026-12-02') is None


def test_limit_not_retried():
    e=engine(); calls=[]
    class Limited:
        def fetch(self,store,cat,cursor):
            calls.append(cursor)
            if cursor: raise InvalidSource('Limite de paginacao atingido: 1000')
            return Page(store.code,[product()], '1000')
    assert not run(e,Limited(),'nagumo',S,['a'],'2026-12-01')
    assert report(e,'nagumo','2026-12-01')['tasks']=={'LIMIT':1}
    assert not run(e,Limited(),'nagumo',S,['a'],'2026-12-01')
    assert calls==[None,'1000']
    assert find_cycle(e,'nagumo','2026-12-01') is None


def test_evidence_and_unchanged_write():
    e=engine()
    with e.begin() as c:
        p=product()
        a=persist_page(c,'nagumo','22',[p]); b=persist_page(c,'nagumo','22',[p])
        assert a['written']==1 and b['written']==0 and b['unchanged']==1
        p2=product(price='13.00')
        assert persist_page(c,'nagumo','22',[p2],evidence='storeId=22')['price_changes']==1
    assert report(e,'nagumo','2026-12-01')['verified_observations']==1
    with e.begin() as c:
        persist_page(c,'nagumo','22',[p2])
    assert report(e,'nagumo','2026-12-01')['verified_observations']==0
    assert sync_existing(e,'nagumo')['observations_read']==0


def test_store_metadata():
    assert catalog_store_evidence({'productSearch':{'storeId':'M_22'}},'22')=='productSearch.storeId=M_22'
    assert catalog_store_evidence({'queryString':'storeId=22'},'22') is None
    with pytest.raises(InvalidSource): catalog_store_evidence({'storeId':'22','productSearch':{'storeId':'45'}},'22')


def test_default_plan():
    _,stores,categories=load_plan('data/nagumo_config.json')
    assert len(stores)==15 and sum(map(len,categories.values()))==1755


def test_critical_not_resumed():
    e=engine()
    class Wrong:
        def fetch(self,*_): raise InvalidSource('Filial divergente')
    assert not run(e,Wrong(),'nagumo',S,['a','b'],'2026-12-01')
    assert report(e,'nagumo','2026-12-01')['outcome']=='CRITICAL'
    assert find_cycle(e,'nagumo','2026-12-01') is None
