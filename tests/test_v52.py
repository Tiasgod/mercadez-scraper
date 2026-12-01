from sqlalchemy import create_engine, select, func
from database.schema import m, session_observations, proofs
from database.staging import persist_page
from models.product import Product
from database.repository import report
from core.chain import should_chain
from database.auto_publish import STORES


def test_session_never_counts_as_verified():
    e=create_engine('sqlite://'); m.create_all(e)
    p=Product(sku='1',name='A',price='2.00',available=True)
    with e.begin() as c:
        persist_page(c,'nagumo','22',[p])
        assert persist_page(c,'nagumo','22',[p],session_associated=True)['written']==1
        assert persist_page(c,'nagumo','22',[p],session_associated=True)['unchanged']==1
    r=report(e,'nagumo','2026-12-01')
    assert r['session_observations']==1 and r['verified_observations']==0
    with e.begin() as c:
        persist_page(c,'nagumo','22',[p])
    assert report(e,'nagumo','2026-12-01')['session_observations']==0


def test_chain_requires_progress_and_no_block():
    before={'pages':1,'tasks':{'DONE':1}}
    after={'pages':2,'tasks':{'DONE':1},'outcome':'PARTIAL','resumable_tasks':1}
    assert should_chain(before,after)
    assert not should_chain(after,after)
    assert not should_chain(before,dict(after,blocked_reason='403'))
    assert not should_chain(before,dict(after,outcome='CRITICAL'))
    assert not should_chain(before,dict(after,resumable_tasks=0))


def test_store_map_unique():
    assert len(STORES)==len(set(STORES.values()))==15


def test_discovery_only_explicit_children():
    from core.category_discovery import children, register, restore
    assert children({'queryString':'cgid=foo'},'foo')==()
    assert children({'productSearch':{'subCategories':[{'id':'foo'},{'id':'bar'},{'id':'bar'},{'id':'https://x'}]}},'foo')==('bar',)
    e=create_engine('sqlite://'); m.create_all(e)
    with e.begin() as c:
        assert len(register(c,'nagumo','22','foo',['bar','baz'],{'foo':'foo'}))==2
        assert not register(c,'nagumo','22','foo',['bar'],{'foo':'foo'})
    plan={'stores':{'22':{'categories':{'foo':'foo'}}}}; cats={'22':['foo']}
    restore(e,'nagumo',plan,cats)
    assert set(cats['22'])=={'foo','foo/@bar','foo/@baz'}
