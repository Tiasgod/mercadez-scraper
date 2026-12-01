"""Set-based, transactional publication to the existing FastAPI tables.
Session policy is explicitly provisional, never creates independent evidence.
"""
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
import sys
from core.orchestrator import execution_lock

STORES = {
    '22':'Nagumo Poa','45':'Nagumo Poa_Kemel','27':'Nagumo Suzano',
    '23':'Nagumo_Suzano_Dona_Benta','30':'Nagumo Itaqua',
    '39':'Nagumo_Itaqua_Vila_Zeferina','52':'Nagumo_Mogi_Alto_Ipiranga',
    '41':'Nagumo_Guarulhos_Merc_Bonsucesso','42':'Nagumo_Guarulhos_Cumbica',
    '49':'Nagumo_Guarulhos_Shopping_Pimentas','51':'Nagumo_Guarulhos_Continental',
    '55':'Nagumo_Guarulhos_Bonsucesso','56':'Nagumo_Guarulhos_Elenco',
    '57':'Nagumo_Guarulhos_Anel_Viario','61':'Nagumo_Guarulhos_Alvorada',
}

CANDIDATES = '''CREATE TEMP TABLE v52_candidates ON COMMIT DROP AS
WITH raw AS (
 SELECT s.*, lower(trim(s.name)) AS normalized,
 COUNT(*) OVER (PARTITION BY lower(trim(s.name))) AS name_count,
 COUNT(*) OVER (PARTITION BY coalesce(a.catalog_key,'sku:'||s.sku)) AS canonical_count,
 CASE WHEN e.checked_at IS NOT NULL THEN 'VERIFIED'
      WHEN q.checked_at IS NOT NULL THEN 'SESSION' END AS association,
 CASE WHEN s.image_url LIKE 'https://%' AND length(s.image_url)<=2048 THEN s.image_url
      WHEN c.image_url LIKE 'https://%' AND length(c.image_url)<=2048 THEN c.image_url END AS image,
 l.product_id AS linked_id, l.checked_at AS published_at
 FROM scraper_v4_prices s
 LEFT JOIN scraper_v51_price_evidence e ON e.source=s.source AND e.store=s.store AND e.sku=s.sku AND e.checked_at=s.checked_at
 LEFT JOIN scraper_v52_session_observations q ON q.source=s.source AND q.store=s.store AND q.sku=s.sku AND q.checked_at=s.checked_at
 LEFT JOIN scraper_v5_aliases a ON a.source=s.source AND a.sku=s.sku
 LEFT JOIN scraper_v5_catalog c ON c.catalog_key=a.catalog_key
 LEFT JOIN scraper_v52_publication l ON l.source=s.source AND l.store=s.store AND l.sku=s.sku
 WHERE s.source='nagumo' AND s.store=:store
), existing AS (
 SELECT lower(trim(nome_produto)) AS normalized, count(*) AS n, min(id) AS pid
 FROM produtos WHERE loja_externa_id=:sid GROUP BY 1
)
SELECT r.*, x.pid, x.n, p.atualizado_em AS backend_updated
FROM raw r LEFT JOIN existing x USING (normalized)
LEFT JOIN produtos p ON p.id=x.pid
WHERE r.name_count=1 AND r.canonical_count=1 AND length(trim(r.name)) BETWEEN 1 AND 500
 AND r.price>0 AND r.price<=99999999.99 AND r.available IS TRUE
 AND r.checked_at BETWEEN now()-interval '24 hours' AND now()
 AND (r.association='VERIFIED' OR (:session AND r.association='SESSION'))
 AND (r.published_at IS NULL OR r.checked_at>r.published_at)
 AND (x.n IS NULL OR (x.n=1 AND p.origem='EXTERNO' AND p.ativo IS TRUE))
 AND (r.linked_id IS NULL OR r.linked_id=x.pid)
 AND (x.pid IS NULL OR p.atualizado_em IS NULL OR p.atualizado_em<=r.checked_at)
'''

UPDATE = '''WITH changed AS (
 UPDATE produtos p SET preco=c.price, atualizado_em=now(),
 imagem_url=coalesce(nullif(trim(p.imagem_url),''),c.image),
 imagens_urls=CASE WHEN (p.imagens_urls IS NULL OR p.imagens_urls::text IN ('[]','null')) AND c.image IS NOT NULL THEN json_build_array(c.image) ELSE p.imagens_urls END
 FROM v52_candidates c WHERE p.id=c.pid AND p.preco IS DISTINCT FROM c.price
 RETURNING p.id,p.preco
), h AS (INSERT INTO historico_precos(produto_id,preco,registrado_em)
 SELECT id,preco,now() FROM changed RETURNING id)
 SELECT count(*) FROM h'''
IMAGES = '''WITH changed AS (UPDATE produtos p SET imagem_url=c.image,
 imagens_urls=CASE WHEN p.imagens_urls IS NULL OR p.imagens_urls::text IN ('[]','null') THEN json_build_array(c.image) ELSE p.imagens_urls END,
 atualizado_em=now() FROM v52_candidates c WHERE p.id=c.pid AND c.image IS NOT NULL
 AND (p.imagem_url IS NULL OR trim(p.imagem_url)='') RETURNING p.id) SELECT count(*) FROM changed'''
CREATE = '''WITH created AS (INSERT INTO produtos(nome_produto,preco,imagem_url,imagens_urls,quantidade,afiliado_id,loja_externa_id,origem,ativo,criado_em,atualizado_em)
 SELECT name,price,image,CASE WHEN image IS NULL THEN '[]'::json ELSE json_build_array(image) END,0,NULL,:sid,'EXTERNO',true,now(),now()
 FROM v52_candidates WHERE pid IS NULL RETURNING id,preco),
 h AS (INSERT INTO historico_precos(produto_id,preco,registrado_em) SELECT id,preco,now() FROM created RETURNING id)
 SELECT count(*) FROM h'''
MARK = '''INSERT INTO scraper_v52_publication(source,store,sku,product_id,checked_at,association)
 SELECT c.source,c.store,c.sku,p.id,c.checked_at,c.association FROM v52_candidates c JOIN produtos p
 ON p.loja_externa_id=:sid AND lower(trim(p.nome_produto))=c.normalized AND p.origem='EXTERNO' AND p.ativo
 ON CONFLICT(source,store,sku) DO UPDATE SET product_id=excluded.product_id,checked_at=excluded.checked_at,association=excluded.association'''


def publish(engine, policy='verified', apply=False, stores=None):
    if engine.dialect.name!='postgresql':
        raise ValueError('Publicacao requer PostgreSQL')
    if policy not in ('verified','session'):
        raise ValueError('Politica invalida')
    result={'policy':policy,'applied':apply,'stores':{},'updated':0,'created':0,'images':0,'eligible':0,'errors':0}
    with execution_lock(engine):
        for code,name in STORES.items():
            if stores and code not in stores: continue
            try:
                with engine.connect() as conn:
                    with conn.begin() as tx:
                        conn.execute(text("SET LOCAL lock_timeout='10s'"))
                        conn.execute(text("SET LOCAL statement_timeout='90s'"))
                        ids=conn.execute(text('SELECT id FROM lojas_externas WHERE nome=:name AND ativo IS TRUE'),{'name':name}).scalars().all()
                        if len(ids)!=1:
                            result['stores'][code]={'skipped':'Filial ausente, inativa ou ambigua'}
                            continue
                        sid=ids[0]; params={'store':code,'sid':sid,'session':policy=='session'}
                        if apply: conn.execute(text('LOCK TABLE produtos IN SHARE ROW EXCLUSIVE MODE'))
                        conn.execute(text(CANDIDATES),params)
                        eligible=conn.execute(text('SELECT count(*) FROM v52_candidates')).scalar_one()
                        if apply:
                            updated=conn.execute(text(UPDATE)).scalar_one()
                            images=conn.execute(text(IMAGES)).scalar_one()
                            created=conn.execute(text(CREATE),params).scalar_one()
                            conn.execute(text(MARK),params)
                        else:
                            updated=conn.execute(text('SELECT count(*) FROM v52_candidates c JOIN produtos p ON p.id=c.pid WHERE p.preco IS DISTINCT FROM c.price')).scalar_one()
                            images=conn.execute(text("SELECT count(*) FROM v52_candidates c JOIN produtos p ON p.id=c.pid WHERE c.image IS NOT NULL AND (p.imagem_url IS NULL OR trim(p.imagem_url)='')")).scalar_one()
                            created=conn.execute(text('SELECT count(*) FROM v52_candidates WHERE pid IS NULL')).scalar_one()
                        stats=dict(eligible=eligible,updated=updated,created=created,images=images)
                    result['stores'][code]=stats
                    for key,value in stats.items(): result[key]+=value
                    print(f'[PUBLICACAO] filial={code} {stats}',file=sys.stderr,flush=True)
            except SQLAlchemyError as exc:
                result['stores'][code]={'error':type(exc).__name__}
                result['errors']+=1
                print(f'[PUBLICACAO] filial={code} erro={type(exc).__name__}; transacao revertida',file=sys.stderr,flush=True)
    return result
