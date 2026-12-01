from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Numeric, Boolean, JSON, DateTime, ForeignKey, select, func, update
from database.schema import m, prices
from database.staging import persist_page
from database.publication import Bridge
from models.product import Product
import pytest

def fixture():
    e=create_engine('sqlite://'); meta=MetaData()
    stores=Table('lojas_externas',meta,Column('id',Integer,primary_key=True),Column('nome',String),Column('ativo',Boolean))
    p=Table('produtos',meta,Column('id',Integer,primary_key=True),Column('nome_produto',String),Column('preco',Numeric(10,2)),Column('loja_externa_id',Integer,ForeignKey('lojas_externas.id')),Column('origem',String),Column('ativo',Boolean),Column('quantidade',Integer),Column('imagem_url',String),Column('imagens_urls',JSON),Column('criado_em',DateTime(timezone=True)),Column('atualizado_em',DateTime(timezone=True)))
    h=Table('historico_precos',meta,Column('id',Integer,primary_key=True),Column('produto_id',Integer,ForeignKey('produtos.id')),Column('preco',Numeric(10,2)),Column('registrado_em',DateTime(timezone=True)))
    meta.create_all(e); m.create_all(e)
    with e.begin() as c:
        c.execute(stores.insert(),[dict(id=1,nome='Poa',ativo=True),dict(id=2,nome='Outra',ativo=True)])
        c.execute(p.insert(),[dict(id=10,nome_produto='Arroz',preco=10,loja_externa_id=1,origem='EXTERNO',ativo=True),dict(id=11,nome_produto='Arroz',preco=20,loja_externa_id=2,origem='EXTERNO',ativo=True)])
    b=Bridge(e); b.init(); return e,b,p,h

def manifest(pid=10):
    return dict(source='nagumo',stores=[dict(store='22',store_id=1,expected_name='Poa',evidence='fixture')],products=[dict(store='22',sku='A',product_id=pid,evidence='fixture',action='create' if pid is None else 'link')])

def stage(e,sku='A',price=12,available=True,name='Arroz',evidence='storeId=22'):
    with e.begin() as c: persist_page(c,'nagumo','22',[Product(sku=sku,name=name,price=price,available=available)],evidence=evidence)

def scalar(e,q):
    with e.connect() as c: return c.execute(q).scalar_one()

def test_preview_and_publish_idempotent():
    e,b,p,h=fixture(); b.review(manifest(),True); stage(e)
    assert b.publish()['updated']==1
    assert scalar(e,select(p.c.preco).where(p.c.id==10))==10
    assert b.publish(True)['updated']==1
    assert scalar(e,select(p.c.preco).where(p.c.id==10))==12
    assert scalar(e,select(p.c.preco).where(p.c.id==11))==20
    assert b.publish(True)['updated']==0
    assert scalar(e,select(func.count()).select_from(h))==1
    stage(e); assert b.publish(True)['updated']==0  # unchanged observation stays fresh for six hours
    assert scalar(e,select(func.count()).select_from(h))==1

def test_wrong_store_mapping_rejected():
    e,b,p,h=fixture()
    with pytest.raises(ValueError): b.review(manifest(11),True)
    assert scalar(e,select(func.count()).select_from(b.store_map))==0

def test_unmapped_not_published():
    e,b,p,h=fixture(); b.review(manifest(),True); stage(e,'B')
    assert b.publish(True)['unmapped']==1
    assert scalar(e,select(func.count()).select_from(h))==0

def test_stale_and_unavailable():
    e,b,p,h=fixture(); b.review(manifest(),True); stage(e,available=False)
    assert b.publish(True)['skipped']==1
    stage(e)
    with e.begin() as c: c.execute(update(prices).values(checked_at=datetime.now(timezone.utc)-timedelta(days=2)))
    assert b.publish(True)['skipped']==1
    assert scalar(e,select(func.count()).select_from(h))==0

def test_explicit_new_product():
    e,b,p,h=fixture(); b.review(manifest(None),True); stage(e,name='Feijao')
    assert b.publish(True)['created']==0
    assert b.publish(True,allow_create=True)['created']==1
    assert b.publish(True,allow_create=True)['created']==0
    assert scalar(e,select(func.count()).select_from(p))==3
    assert scalar(e,select(func.count()).select_from(h))==1

def test_review_preview_rolls_back():
    e,b,p,h=fixture(); b.review(manifest())
    assert scalar(e,select(func.count()).select_from(b.mapping))==0

def test_new_name_collision():
    e,b,p,h=fixture(); b.review(manifest(None),True); stage(e)
    assert b.publish(True,allow_create=True)['created']==0
    assert scalar(e,select(func.count()).select_from(p))==2


def test_unverified_and_changed_observation_not_published():
    e,b,p,h=fixture(); b.review(manifest(),True)
    stage(e,evidence=None)
    assert b.publish(True)['skipped']==1
    stage(e)
    assert b.publish(True)['updated']==1
    stage(e,price=13,evidence=None)
    assert b.publish(True)['skipped']==1
    assert scalar(e,select(p.c.preco).where(p.c.id==10))==12
