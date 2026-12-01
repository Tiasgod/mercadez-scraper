from sqlalchemy import create_engine,select,func
from database.schema import m,prices,history,tasks
from core.orchestrator import run
from connectors.demo import DemoConnector
from connectors.base import AccessDenied
from models.store import Store
from models.execution import Page
from models.product import Product

def engine():
    e=create_engine('sqlite://'); m.create_all(e); return e
S=[Store(code='1',name='Teste',verified=True)]
def count(e,t):
    with e.connect() as c: return c.execute(select(func.count()).select_from(t)).scalar_one()
def test_daily_idempotence():
    e=engine(); d=DemoConnector()
    assert run(e,d,'demo',S,['a'],'1')
    assert run(e,d,'demo',S,['a'],'1')
    assert run(e,d,'demo',S,['a'],'2')
    assert count(e,prices)==1 and count(e,history)==0 and count(e,tasks)==2

def test_change():
    e=engine(); run(e,DemoConnector(),'demo',S,['a'],'1')
    class Changed(DemoConnector):
        def fetch(self,*args): return Page('1',[Product(sku='a-001',name='Produto',price='15.00',available=True)],None)
    assert run(e,Changed(),'demo',S,['a'],'2'); assert count(e,history)==1

def test_block():
    e=engine()
    class Denied(DemoConnector):
        def fetch(self,*args): raise AccessDenied('403')
    assert not run(e,Denied(),'demo',S,['a'],'1')
    assert not run(e,DemoConnector(),'demo',S,['a'],'2')
    assert count(e,prices)==0

def test_checkpoint_resume():
    e=engine()
    class Partial(DemoConnector):
        def fetch(self,store,category,cursor):
            if cursor: raise ValueError('failure')
            return Page('1',[Product(sku='first',name='First',price=1,available=True)],'next')
    assert not run(e,Partial(),'demo',S,['a'],'1')
    class Resume(DemoConnector):
        def fetch(self,store,category,cursor):
            assert cursor=='next'; return super().fetch(store,category,cursor)
    assert run(e,Resume(),'demo',S,['a'],'1'); assert count(e,prices)==2

def test_wrong_store():
    e=engine()
    class Wrong(DemoConnector):
        def fetch(self,*args): return Page('wrong',[],None)
    assert not run(e,Wrong(),'demo',S,['a'],'1'); assert count(e,prices)==0
