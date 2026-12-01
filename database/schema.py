from sqlalchemy import MetaData, Table, Column, String, Text, Numeric, Boolean, DateTime, Integer
m = MetaData()
prices = Table('scraper_v4_prices',m,Column('source',String(30),primary_key=True),Column('store',String(30),primary_key=True),Column('sku',String(200),primary_key=True),Column('name',Text),Column('price',Numeric(12,2),nullable=False),Column('available',Boolean),Column('ean',String(50)),Column('image_url',Text),Column('checked_at',DateTime(timezone=True)))
history = Table('scraper_v4_history',m,Column('id',Integer,primary_key=True),Column('source',String(30)),Column('store',String(30)),Column('sku',String(200)),Column('old_price',Numeric(12,2)),Column('new_price',Numeric(12,2)),Column('changed_at',DateTime(timezone=True)))
tasks = Table('scraper_v4_tasks',m,Column('source',String(30),primary_key=True),Column('cycle',String(20),primary_key=True),Column('store',String(30),primary_key=True),Column('category',String(200),primary_key=True),Column('cursor',Text),Column('status',String(30)),Column('error',Text),Column('pages',Integer,default=0))
blocks = Table('scraper_v4_blocks',m,Column('source',String(30),primary_key=True),Column('reason',Text))

# Additive V5 tables; legacy staging remains intact.
from sqlalchemy import ForeignKey
catalog_v5 = Table('scraper_v5_catalog', m,
    Column('catalog_key', String(250), primary_key=True),
    Column('name', Text, nullable=False), Column('gtin', String(14)),
    Column('image_url', Text))
aliases_v5 = Table('scraper_v5_aliases', m,
    Column('source', String(30), primary_key=True),
    Column('sku', String(200), primary_key=True),
    Column('catalog_key', String(250), ForeignKey('scraper_v5_catalog.catalog_key'), nullable=False))

# Evidence belongs to a particular price observation, not just a store ID.
proofs = Table('scraper_v51_price_evidence', m,
    Column('source', String(30), primary_key=True),
    Column('store', String(30), primary_key=True),
    Column('sku', String(200), primary_key=True),
    Column('checked_at', DateTime(timezone=True), nullable=False),
    Column('evidence', Text, nullable=False))

# The original PK starts with (source, store); backfill by SKU needs this order.
from sqlalchemy import Index
sku_index = Index('ix_scraper_v51_prices_source_sku', prices.c.source, prices.c.sku)


def ensure_schema(engine):
    m.create_all(engine)
    # create_all does not add a new index to a previously existing table.
    sku_index.create(engine, checkfirst=True)

# Session association is intentionally NOT independent store evidence.
session_observations = Table('scraper_v52_session_observations', m,
    Column('source', String(30), primary_key=True),
    Column('store', String(30), primary_key=True),
    Column('sku', String(200), primary_key=True),
    Column('checked_at', DateTime(timezone=True), nullable=False))
publication_log = Table('scraper_v52_publication', m,
    Column('source', String(30), primary_key=True),
    Column('store', String(30), primary_key=True),
    Column('sku', String(200), primary_key=True),
    Column('product_id', Integer, nullable=False),
    Column('checked_at', DateTime(timezone=True), nullable=False),
    Column('association', String(30), nullable=False))

category_registry = Table('scraper_v52_categories', m,
    Column('source', String(30), primary_key=True),
    Column('store', String(30), primary_key=True),
    Column('path', String(200), primary_key=True),
    Column('category_id', String(200), nullable=False))
