import argparse
import json
import os

from datetime import date
from pathlib import Path

from config import database_url
from database.connection import connect
from database.schema import ensure_schema
from database.repository import report

from core.scheduler import daily_cycle
from core.orchestrator import run
from core.budget import Budget
from core.circuit_breaker import clear
from core.source_plan import load_plan

from connectors.demo import DemoConnector
from connectors.nagumo_api import NagumoAPI
from connectors.nagumo import NagumoConnector
from connectors.base import InvalidSource

from models.store import Store


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def main():

    parser = argparse.ArgumentParser(
        description="Mercadez Scraper"
    )

    parser.add_argument(
        "command",
        choices=["init", "run", "report", "unblock", "sync", "resume-cycle", "publish"]
    )

    parser.add_argument(
        "--mode",
        choices=["demo", "api", "web"],
        default=os.getenv("SOURCE_MODE", "demo")
    )

    parser.add_argument(
        "--cycle",
        default=daily_cycle()
    )

    parser.add_argument(
        "--confirm-reviewed",
        action="store_true"
    )

    parser.add_argument(
        "--manifest",
        default=os.getenv(
            "NAGUMO_MANIFEST",
            str(DATA_DIR / "nagumo_config.json")
        )
    )

    parser.add_argument("--policy", choices=["verified", "session"], default="verified")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--resume-only", action="store_true")
    parser.add_argument("--stores", nargs="+")
    parser.add_argument("--categories", nargs="+")

    args = parser.parse_args()

    try:
        if date.fromisoformat(args.cycle).isoformat() != args.cycle:
            raise ValueError()

    except ValueError:
        parser.error("Ciclo deve ser YYYY-MM-DD")

    if args.stores:
        args.stores = list(dict.fromkeys(args.stores))

    if args.categories:
        args.categories = list(
            dict.fromkeys(args.categories)
        )

    source = (
        "demo"
        if args.mode == "demo"
        else "nagumo"
    )

    url = database_url()

    if args.mode == "demo":
        if not url.startswith("sqlite:"):
            parser.error("Demo exige SQLite")

    else:
        if not url.startswith("postgresql"):
            parser.error(
                "Coleta real exige PostgreSQL"
            )

    engine = connect()
    connector = None

    try:

        if args.command == "init":

            ensure_schema(engine)

            print("[OK] Banco inicializado.")

            return 0

        if args.command == "resume-cycle":
            from core.continuation import find_cycle
            print(find_cycle(engine, source, args.cycle) or "")
            return 0

        if args.command == "publish":
            from database.auto_publish import publish
            ensure_schema(engine)
            result = publish(engine, args.policy, args.apply, args.stores)
            print(json.dumps(result, indent=2))
            return 1 if result["errors"] else 0

        if args.command == "sync":
            from database.catalog import sync_existing
            print(json.dumps(sync_existing(engine, source), indent=2))
            return 0

        if args.command == "report":

            resultado = report(
                engine,
                source,
                args.cycle
            )

            print(
                json.dumps(
                    resultado,
                    ensure_ascii=False,
                    indent=2
                )
            )

            return 0

        if args.command == "unblock":

            if not args.confirm_reviewed:
                parser.error(
                    "Exige verificacao da causa do bloqueio"
                )

            with engine.begin() as conn:
                clear(conn, source)

            return 0

        if args.mode == "demo":

            stores = [
                Store(
                    code="demo-1",
                    name="Filial ficticia",
                    verified=True
                )
            ]

            categories = ["demo"]

            connector = DemoConnector()

        elif args.mode == "web":

            plan, stores, categories = load_plan(
                args.manifest,
                args.stores,
                args.categories
            )

            ensure_schema(engine)
            from core.category_discovery import restore
            restore(engine, source, plan, categories, args.categories)
            connector = NagumoConnector(plan)

        else:

            stores = [
                Store.model_validate(item)
                for item in json.loads(
                    (DATA_DIR / "stores.json").read_text(
                        encoding="utf-8"
                    )
                )
            ]

            if args.stores:

                conhecidos = {
                    store.code for store in stores
                }

                if set(args.stores) - conhecidos:
                    parser.error("Filial desconhecida")

                stores = [
                    store
                    for store in stores
                    if store.code in args.stores
                ]

            categories = json.loads(
                (DATA_DIR / "categories.json").read_text(
                    encoding="utf-8"
                )
            )

            if args.categories:

                if set(args.categories) - set(categories):
                    parser.error(
                        "Categoria nao validada"
                    )

                categories = args.categories

            if (
                not stores
                or not all(store.verified for store in stores)
                or not categories
            ):
                parser.error(
                    "Valide filiais e categorias"
                )

            connector = NagumoAPI()

        print("=" * 60)
        print("MERCADEZ - SCRAPER")
        print("=" * 60)

        print(f"[INFO] Fonte: {source}")
        print(f"[INFO] Modo: {args.mode}")
        print(f"[INFO] Ciclo: {args.cycle}")
        print(f"[INFO] Filiais: {len(stores)}")

        ensure_schema(engine)

        if args.resume_only:
            current = report(engine, source, args.cycle)
            if current['outcome'] in ('EMPTY', 'COMPLETE', 'CRITICAL') or not current['resumable_tasks']:
                print('[INFO] Nenhuma tarefa elegivel para retomada')
                return 0
        budget = Budget.from_env()
        ok = run(
            engine,
            connector,
            source,
            stores,
            categories,
            args.cycle,
            budget=budget,
            resume_only=args.resume_only
        )

        resultado = report(
            engine,
            source,
            args.cycle
        )


        print(
            json.dumps(
                resultado,
                ensure_ascii=False,
                indent=2
            )
        )

        if resultado['outcome'] == 'CRITICAL':
            return 1
        if ok and resultado['outcome'] == 'COMPLETE':
            return 0
        return 2

    except InvalidSource as exc:

        print(f"[ERRO] {exc}", flush=True)

        return 1

    finally:

        if connector is not None:

            close = getattr(
                connector,
                "close",
                None
            )

            if close:
                close()

            elif getattr(
                connector,
                "client",
                None
            ):
                connector.client.close()

        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())