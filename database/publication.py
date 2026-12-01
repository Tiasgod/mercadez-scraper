"""Explicitly reviewed, incremental bridge from staging to the existing backend.
No name-based automatic matching, deletion, or inferred stock.
"""
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from sqlalchemy import (MetaData, Table, Column, String, Integer, DateTime, Text,
                        ForeignKey, UniqueConstraint, select, update, insert, bindparam,
                        and_, or_, func)
from database.schema import prices, proofs
from database.upsert import upsert
from core.orchestrator import execution_lock

SOURCE = 'nagumo'
MAX_PRICE = Decimal("99999999.99")

def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

class Bridge:
    def __init__(self, engine):
        self.engine = engine
        self.meta = MetaData()
        self.products = Table('produtos', self.meta, autoload_with=engine)
        self.stores = Table('lojas_externas', self.meta, autoload_with=engine)
        self.history = Table('historico_precos', self.meta, autoload_with=engine)
        self.store_map = Table('scraper_v42_store_map', self.meta,
            Column('source', String(30), primary_key=True), Column('store', String(30), primary_key=True),
            Column('store_id', Integer, ForeignKey('lojas_externas.id'), nullable=False, unique=True),
            Column('expected_name', String(100), nullable=False), Column('evidence', Text, nullable=False))
        self.mapping = Table('scraper_v42_product_map', self.meta,
            Column('source', String(30), primary_key=True), Column('store', String(30), primary_key=True),
            Column('sku', String(200), primary_key=True),
            Column('product_id', Integer, ForeignKey('produtos.id'), unique=True),
            Column('evidence', Text, nullable=False), Column('published_at', DateTime(timezone=True)))
        self.catalog = Table('scraper_v42_catalog', self.meta,
            Column('source', String(30), primary_key=True), Column('sku', String(200), primary_key=True),
            Column('name', Text, nullable=False), Column('ean', String(50)), Column('image_url', Text),
            Column('checked_at', DateTime(timezone=True), nullable=False))
        for table, cols in [(self.products, 'id nome_produto preco loja_externa_id origem ativo quantidade imagens_urls imagem_url criado_em atualizado_em'),
                            (self.stores, 'id nome ativo'), (self.history, 'produto_id preco registrado_em')]:
            if set(cols.split()) - set(table.c.keys()): raise ValueError('Esquema backend incompatível: '+table.name)

    def init(self):
        with execution_lock(self.engine), self.engine.begin() as c:
            self.meta.create_all(c, tables=[self.store_map,self.mapping,self.catalog])

    def review(self, manifest, apply=False):
        """Manifest is human-reviewed evidence, not automatic identity proof."""
        if manifest.get('source') != SOURCE: raise ValueError('Fonte inválida')
        stores, products = manifest.get('stores', []), manifest.get('products', [])
        if not stores and not products: raise ValueError('Manifesto vazio')
        with execution_lock(self.engine), self.engine.begin() as c:
            for item in stores:
                code, sid, name, evidence = str(item['store']), item['store_id'], item['expected_name'], item['evidence']
                if not code or not isinstance(evidence,str) or not evidence.strip(): raise ValueError('Evidência de filial obrigatória')
                row = c.execute(select(self.stores).where(self.stores.c.id==sid)).mappings().one()
                if row['nome'] != name or not row['ativo']: raise ValueError('Filial divergente ou inativa')
                key = and_(self.store_map.c.source==SOURCE,self.store_map.c.store==code)
                old = c.execute(select(self.store_map).where(key)).mappings().first()
                if old and (old['store_id']!=sid or old['expected_name']!=name): raise ValueError('Remapeamento proibido')
                if not old: c.execute(insert(self.store_map),dict(source=SOURCE,store=code,store_id=sid,expected_name=name,evidence=evidence))
            for item in products:
                code, sku, pid, evidence = str(item['store']), str(item['sku']), item.get('product_id'), item['evidence']
                if not sku.strip() or len(sku)>200 or not isinstance(evidence,str) or not evidence.strip(): raise ValueError('Evidência de SKU obrigatória')
                if pid is None and item.get('action')!='create': raise ValueError('Novo cadastro exige action=create')
                sm = c.execute(select(self.store_map).where(self.store_map.c.source==SOURCE,self.store_map.c.store==code)).mappings().one()
                if pid is not None:
                    row = c.execute(select(self.products).where(self.products.c.id==pid)).mappings().one()
                    if row['loja_externa_id']!=sm['store_id'] or row['origem']!='EXTERNO' or not row['ativo']: raise ValueError('Produto incompatível com filial/origem')
                key = and_(self.mapping.c.source==SOURCE,self.mapping.c.store==code,self.mapping.c.sku==sku)
                old = c.execute(select(self.mapping).where(key)).mappings().first()
                if old and old['product_id']!=pid and not (pid is None and item.get('action')=='create' and old['product_id'] is not None): raise ValueError('Remapeamento proibido')
                if not old: c.execute(insert(self.mapping),dict(source=SOURCE,store=code,sku=sku,product_id=pid,evidence=evidence))
            if not apply: c.rollback()
        return {'stores':len(stores),'products':len(products),'applied':apply}

    def publish(self, apply=False, batch_size=500, max_age_hours=24, allow_create=False):
        if not 1<=batch_size<=1000 or not 1<=max_age_hours<=24: raise ValueError('Limites inválidos')
        now=datetime.now(timezone.utc); cutoff=now-timedelta(hours=max_age_hours)
        result=dict(read=0,updated=0,unchanged=0,created=0,skipped=0,unmapped=0,applied=apply)
        with execution_lock(self.engine):
            with self.engine.connect() as c:
                result['unmapped']=c.execute(select(func.count()).select_from(prices.outerjoin(self.mapping,and_(prices.c.source==self.mapping.c.source,prices.c.store==self.mapping.c.store,prices.c.sku==self.mapping.c.sku))).where(prices.c.source==SOURCE,self.mapping.c.sku.is_(None))).scalar_one()
                stores=c.execute(select(self.store_map).where(self.store_map.c.source==SOURCE)).mappings().all()
            for sm in stores:
                last=None
                while True:
                    with self.engine.begin() as c:
                        store=c.execute(select(self.stores).where(self.stores.c.id==sm['store_id']).with_for_update()).mappings().one()
                        if store['nome']!=sm['expected_name'] or not store['ativo']: raise ValueError('Filial alterada ou inativa')
                        join=prices.join(self.mapping,and_(prices.c.source==self.mapping.c.source,prices.c.store==self.mapping.c.store,prices.c.sku==self.mapping.c.sku))
                        join=join.outerjoin(proofs,and_(prices.c.source==proofs.c.source,prices.c.store==proofs.c.store,prices.c.sku==proofs.c.sku,prices.c.checked_at==proofs.c.checked_at))
                        q=select(prices,self.mapping.c.product_id,self.mapping.c.published_at,proofs.c.evidence.label('store_proof')).select_from(join).where(prices.c.source==SOURCE,prices.c.store==sm['store']).order_by(prices.c.sku).limit(batch_size)
                        if last is not None: q=q.where(prices.c.sku>last)
                        rows=c.execute(q).mappings().all()
                        if not rows: break
                        last=rows[-1]['sku']; result['read']+=len(rows)
                        ids=[r['product_id'] for r in rows if r['product_id'] is not None]
                        current={r['id']:r for r in c.execute(select(self.products.c.id,self.products.c.preco,self.products.c.loja_externa_id,self.products.c.origem,self.products.c.ativo).where(self.products.c.id.in_(ids)).with_for_update()).mappings()}
                        changes=[]; histories=[]; marks=[]; catalog=[]; new_names=set()
                        for r in rows:
                            checked=r['checked_at']
                            if not r['store_proof'] or not checked or not cutoff<=utc(checked)<=now or (r['published_at'] and utc(checked)<=utc(r['published_at'])) or not r['available'] or not 0<r['price']<=MAX_PRICE:
                                result['skipped']+=1; continue
                            pid=r['product_id']; old=current.get(pid)
                            if pid is None:
                                if not allow_create or not r['name'] or len(r['name'])>500: result['skipped']+=1; continue
                                name_key=r['name'].strip().lower()
                                if name_key in new_names or c.execute(select(self.products.c.id).where(self.products.c.loja_externa_id==sm['store_id'],func.lower(func.trim(self.products.c.nome_produto))==name_key).limit(1)).first():
                                    result['skipped']+=1; continue
                                image=r['image_url'] if r['image_url'] and len(r['image_url'])<=2048 and r['image_url'].startswith('https://') else None
                                values=dict(nome_produto=r['name'],preco=r['price'],loja_externa_id=sm['store_id'],origem='EXTERNO',ativo=True,quantidade=0,imagem_url=image,imagens_urls=[image] if image else [],criado_em=now,atualizado_em=now)
                                if apply:
                                    pid=c.execute(insert(self.products).values(**values).returning(self.products.c.id)).scalar_one()
                                    histories.append(dict(produto_id=pid,preco=r['price'],registrado_em=now))
                                new_names.add(name_key); result['created']+=1
                            elif not old or old['loja_externa_id']!=sm['store_id'] or old['origem']!='EXTERNO' or not old['ativo']:
                                result['skipped']+=1; continue
                            elif old['preco']!=r['price']:
                                changes.append(dict(_pid=pid,preco=r['price'],atualizado_em=now)); histories.append(dict(produto_id=pid,preco=r['price'],registrado_em=now)); result['updated']+=1
                            else: result['unchanged']+=1
                            marks.append(dict(_sku=r['sku'],product_id=pid,published_at=checked))
                            catalog.append(dict(source=SOURCE,sku=r['sku'],name=r['name'],ean=r['ean'],image_url=r['image_url'],checked_at=checked))
                        if apply:
                            if changes: c.execute(update(self.products).where(self.products.c.id==bindparam('_pid')).values(preco=bindparam('preco'),atualizado_em=bindparam('atualizado_em')),changes)
                            if histories: c.execute(insert(self.history),histories)
                            if marks: c.execute(update(self.mapping).where(self.mapping.c.source==SOURCE,self.mapping.c.store==sm['store'],self.mapping.c.sku==bindparam('_sku')).values(product_id=bindparam('product_id'),published_at=bindparam('published_at')),marks)
                            # Prefer newest metadata and preserve nonempty fields. No cross-network EAN merge.
                            existing_catalog={r['sku']:r for r in c.execute(select(self.catalog).where(self.catalog.c.source==SOURCE,self.catalog.c.sku.in_([item['sku'] for item in catalog]))).mappings()}
                            catalog_rows=[]
                            for item in catalog:
                                oldcat=existing_catalog.get(item['sku'])
                                if oldcat and utc(oldcat['checked_at'])>utc(item['checked_at']): continue
                                if oldcat:
                                    for field in ('ean','image_url'): item[field]=item[field] or oldcat[field]
                                catalog_rows.append(item)
                            upsert(c,self.catalog,catalog_rows,['source','sku'])
        return result
