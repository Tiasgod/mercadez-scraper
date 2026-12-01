from contextlib import contextmanager
from collections import defaultdict
import json
from sqlalchemy import text, select
from connectors.base import AccessDenied, InvalidSource, TemporaryFailure
from core import checkpoint, circuit_breaker
from core.retry import retry
from core.budget import Budget, BudgetExpired
from database.schema import tasks
from database.staging import persist_page

@contextmanager
def execution_lock(engine):
    with engine.connect() as conn:
        if engine.dialect.name == 'postgresql':
            ok = conn.execute(text('SELECT pg_try_advisory_lock(724193801)')).scalar_one()
            conn.commit()
            if not ok:
                raise RuntimeError('Outra execucao ativa')
        try:
            yield
        finally:
            if engine.dialect.name == 'postgresql':
                conn.execute(text('SELECT pg_advisory_unlock(724193801)'))
                conn.commit()

TERMINAL = {'DONE', 'LIMIT', 'INVALID'}

def run(engine, connector, source, stores, categories, cycle, budget=None, resume_only=False):
    budget = budget or Budget()
    if hasattr(connector, 'budget'):
        connector.budget = budget
    with execution_lock(engine):
        return _run(engine, connector, source, stores, categories, cycle, budget, resume_only)

def _run(engine, connector, source, stores, categories, cycle, budget, resume_only=False):
    plan = [(store, cat) for store in stores for cat in (categories[store.code] if isinstance(categories, dict) else categories)]
    with engine.begin() as conn:
        existing = {(r['store'], r['category']): r for r in conn.execute(select(tasks).where(tasks.c.source==source,tasks.c.cycle==cycle)).mappings()}
        # Old V4/V5 offsets at the known cap are terminal until a revised plan exists.
        for (code, cat), row in existing.items():
            if row['status'] in ('FAILED','PARTIAL') and 'Limite de paginacao atingido' in (row['error'] or ''):
                checkpoint.save(conn, dict(source=source, cycle=cycle, store=code, category=cat), row['cursor'], 'LIMIT', row['pages'], row['error'])
                existing[(code, cat)] = dict(row, status='LIMIT')
        # Continuations never silently expand a manual scope.
        if resume_only:
            plan = [(store, cat) for store, cat in plan if (store.code, cat) in existing]
            missing = set(existing) - {(store.code, cat) for store, cat in plan}
            if missing:
                print(f'[INFO] {len(missing)} tarefas fora do plano atual; preservadas', flush=True)
        # Register the entire plan before collection: unvisited tasks remain visible.
        new = [dict(source=source,cycle=cycle,store=s.code,category=c,cursor=None,status='PENDING',pages=0,error=None) for s,c in plan if (s.code,c) not in existing]
        if new:
            conn.execute(tasks.insert(), new)
            existing.update({(row['store'], row['category']): row for row in new})
        reason = circuit_breaker.reason(conn,source)
        if reason:
            print(f'[CRITICO] Fonte bloqueada: {reason}',flush=True)
            return False
    # Give untouched categories priority over retries, retaining filial grouping.
    plan.sort(key=lambda pair: 0 if existing.get((pair[0].code,pair[1]), {}).get('status','PENDING') == 'PENDING' else 1)
    success = True
    counters = defaultdict(lambda: dict(pages=0, products=0, written=0, unchanged=0, price_changes=0, conflicts=0))
    remaining = defaultdict(int)
    for st, cat in plan:
        if existing[(st.code, cat)]['status'] not in TERMINAL:
            remaining[st.code] += 1
    def summary(code):
        with engine.connect() as conn:
            from sqlalchemy import func
            status = dict(conn.execute(select(tasks.c.status, func.count()).where(tasks.c.source==source,tasks.c.cycle==cycle,tasks.c.store==code).group_by(tasks.c.status)).all())
        print('[RELATORIO FILIAL] '+json.dumps(dict(store=code, tasks=status, execution=counters[code]), ensure_ascii=False), flush=True)
    for store, category in plan:
        if budget.expired():
            print('[PARCIAL] Orcamento encerrado; tarefas pendentes preservadas',flush=True)
            return False
        key = dict(source=source,cycle=cycle,store=store.code,category=category)
        previous = existing[(store.code, category)]
        if previous['status'] in TERMINAL:
            success = success and previous['status']=='DONE'
            continue
        cursor=previous['cursor']; pages=previous['pages'] or 0
        seen=set(); signatures=set()
        try:
            while True:
                if budget.expired():
                    with engine.begin() as conn:
                        checkpoint.save(conn,key,cursor,'PAUSED',pages,'Orcamento de tempo')
                    summary(store.code)
                    return False
                if cursor in seen or pages>=10000:
                    raise InvalidSource('Paginacao circular ou limite local')
                seen.add(cursor)
                page=retry(lambda:connector.fetch(store,category,cursor), budget=budget)
                signature=tuple(sorted(p.sku for p in page.products))
                if signature and signature in signatures:
                    raise InvalidSource('Pagina de produtos repetida')
                signatures.add(signature)
                if str(page.store_code)!=str(store.code):
                    raise InvalidSource('Filial divergente')
                if page.next_cursor is not None and (page.next_cursor in seen or not page.products):
                    raise InvalidSource('Paginacao invalida')
                discovered = []
                with engine.begin() as conn:
                    stats = persist_page(conn,source,store.code,page.products,evidence=page.store_evidence, session_associated=page.session_associated)
                    checkpoint.save(conn,key,page.next_cursor,'DONE' if page.next_cursor is None else 'RUNNING',pages+1)
                    if page.discovered_categories and hasattr(connector, 'plan'):
                        from core.category_discovery import register
                        mapping = connector.plan['stores'][store.code]['categories']
                        discovered = register(conn,source,store.code,category,page.discovered_categories,mapping)
                        for child in discovered:
                            child_key=dict(source=source,cycle=cycle,store=store.code,category=child['path'])
                            if (store.code,child['path']) not in existing:
                                conn.execute(tasks.insert(),dict(**child_key,cursor=None,status='PENDING',pages=0,error=None))
                for child in discovered:
                    path=child['path']
                    connector.plan['stores'][store.code]['categories'][path]=child['category_id']
                    if (store.code,path) not in existing:
                        existing[(store.code,path)]=dict(status='PENDING',cursor=None,pages=0)
                        plan.append((store,path)); remaining[store.code]+=1
                        print(f'[DESCOBERTA] filial={store.code} categoria={path}',flush=True)
                pages+=1; cursor=page.next_cursor
                cnt=counters[store.code]
                cnt["pages"]+=1; cnt["products"]+=len(page.products)
                for metric in ("written","unchanged","price_changes","conflicts"): cnt[metric]+=stats[metric]
                print(f"[OK] filial={store.code} categoria={category} paginas={pages} produtos={len(page.products)} gravados={stats['written']} sem_alteracao={stats['unchanged']} precos_alterados={stats['price_changes']} conflitos={stats['conflicts']} evidencia={bool(page.store_evidence)}",flush=True)
                if cursor is None: break
        except BudgetExpired as exc:
            with engine.begin() as conn:
                checkpoint.save(conn,key,cursor,'PAUSED',pages,str(exc))
            print('[PARCIAL] Prazo encerrado; checkpoint preservado', flush=True)
            summary(store.code)
            return False
        except AccessDenied as exc:
            with engine.begin() as conn:
                checkpoint.save(conn,key,cursor,'BLOCKED',pages,str(exc))
                circuit_breaker.block(conn,source,str(exc))
            print(f'[CRITICO] {exc}',flush=True)
            summary(store.code)
            return False
        except Exception as exc:
            message=str(exc) if isinstance(exc,(InvalidSource,TemporaryFailure)) else type(exc).__name__
            structural = isinstance(exc,InvalidSource) and any(x in message for x in ('Formato de catalogo invalido','Lista de produtos ausente','Catalogo retornado, mas nenhum produto valido','Resposta do Nagumo nao e JSON','Filial divergente','Filial retornada diverge'))
            limit=isinstance(exc,InvalidSource) and 'Limite de paginacao atingido' in message
            critical=structural or not isinstance(exc,(InvalidSource,TemporaryFailure,ValueError))
            status='CRITICAL' if critical else 'LIMIT' if limit else 'INVALID' if isinstance(exc,InvalidSource) else 'PARTIAL' if pages else 'FAILED'
            with engine.begin() as conn:
                checkpoint.save(conn,key,cursor,status,pages,message[:1000])
            print(f'[{status}] filial={store.code} categoria={category} motivo={message}',flush=True)
            success=False
            if critical:
                print('[CRITICO] Coleta interrompida',flush=True)
                summary(store.code)
                return False
        remaining[store.code] -= 1
        if remaining[store.code] == 0:
            summary(store.code)
    return success
