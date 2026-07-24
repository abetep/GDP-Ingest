"""Interfaz de línea de comandos de GDP Ingest.

Comandos:
  ingest   Procesa uno o varios ficheros por el pipeline completo.
  list     Lista los documentos de una sociedad (aislamiento por RLS local).
  search   Consulta el RAG local filtrado por sociedad.
  verify   Verifica la integridad del ledger encadenado.

Ejemplos:
  python -m gdp_ingest.cli ingest factura.pdf --entity ACME_SL --store ./_store
  python -m gdp_ingest.cli list --entity ACME_SL --store ./_store
  python -m gdp_ingest.cli search "iva factura iberdrola" --entity ACME_SL --store ./_store
  python -m gdp_ingest.cli verify --store ./_store
"""
from __future__ import annotations

import argparse
import json
import sys

from . import knowledge
from .models import AutonomyLevel, EntityScope
from .pipeline import Pipeline
from .storage import Store


def _cmd_ingest(args: argparse.Namespace) -> int:
    store = Store(args.store)
    pipeline = Pipeline(store)
    scope = EntityScope(
        legal_entity_id=args.entity,
        operating_unit=args.unit,
        project=args.project,
    )
    level = AutonomyLevel(args.level)
    exit_code = 0
    for path in args.files:
        try:
            result = pipeline.process(path, scope, args.channel, level)
        except FileNotFoundError:
            print(f"[!] No encontrado: {path}", file=sys.stderr)
            exit_code = 1
            continue
        doc = result.document
        if args.json:
            print(doc.to_json())
        else:
            _print_summary(result)
    store.close()
    return exit_code


def _print_summary(result) -> None:
    doc = result.document
    a = doc.autonomy
    icon = {"auto": "✓", "cockpit": "⚑", "rejected": "✗"}.get(
        a.decision.value, "?"
    )
    print(f"\n{icon} {doc.filename}  [{doc.doc_id[:8]}]")
    print(f"  tipo        : {doc.classification.doc_type.value} "
          f"(conf {doc.classification.confidence})")
    if doc.classification.issuer:
        print(f"  emisor      : {doc.classification.issuer}")
    print(f"  páginas     : " + ", ".join(
        f"{p.number}:{p.nature.value}/{p.engine.value}" for p in doc.pages
    ))
    if doc.fields:
        print("  campos      :")
        for f in doc.fields:
            print(f"      - {f.name} = {f.value}  (conf {round(f.confidence, 2)})")
    errors = [i for i in doc.validations if not i.ok and i.severity == "error"]
    if errors:
        print("  validación  :")
        for i in errors:
            print(f"      ✗ {i.rule}: {i.message}")
    print(f"  GATE        : {a.decision.value.upper()} "
          f"(conf global {a.overall_confidence}, nivel {a.level.value})")
    print(f"                {a.reason}")
    if result.stored:
        print(f"  guardado    : {result.original_path}")
    if result.chunks_indexed:
        print(f"  RAG         : {result.chunks_indexed} chunks indexados")


def _cmd_list(args: argparse.Namespace) -> int:
    store = Store(args.store)
    docs = store.list_documents(args.entity)
    if args.json:
        print(json.dumps(docs, ensure_ascii=False, indent=2))
    else:
        print(f"Documentos de {args.entity}: {len(docs)}")
        for d in docs:
            print(f"  [{d['doc_id'][:8]}] {d['filename']:<30} "
                  f"{d['doc_type']:<12} {d['decision']:<8} conf={d['confidence']}")
    store.close()
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    store = Store(args.store)
    results = knowledge.search(store, args.query, args.entity, args.limit)
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        if not results:
            print("Sin resultados (¿documentos validados en esta sociedad?).")
        for r in results:
            print(f"  [{r['score']}] {r['reference']}")
            print(f"      {r['text']}")
    store.close()
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    store = Store(args.store)
    ok = store.verify_ledger()
    print("Ledger íntegro ✓" if ok else "Ledger MANIPULADO ✗")
    store.close()
    return 0 if ok else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gdp-ingest",
        description="GDP Ingest — motor documental local (prototipo v1.1).",
    )
    parser.add_argument("--store", default="./_store",
                        help="directorio de almacenamiento (por defecto ./_store)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ing = sub.add_parser("ingest", help="procesa ficheros por el pipeline")
    p_ing.add_argument("files", nargs="+")
    p_ing.add_argument("--entity", required=True, help="legal_entity_id")
    p_ing.add_argument("--unit", default=None, help="unidad operativa")
    p_ing.add_argument("--project", default=None, help="proyecto")
    p_ing.add_argument("--channel", default="app",
                       choices=["email", "scanner", "whatsapp", "app"])
    p_ing.add_argument("--level", default="A0",
                       choices=[l.value for l in AutonomyLevel],
                       help="nivel de autonomía del patrón del emisor")
    p_ing.add_argument("--json", action="store_true", help="salida JSON")
    p_ing.set_defaults(func=_cmd_ingest)

    p_list = sub.add_parser("list", help="lista documentos de una sociedad")
    p_list.add_argument("--entity", required=True)
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=_cmd_list)

    p_search = sub.add_parser("search", help="consulta el RAG local")
    p_search.add_argument("query")
    p_search.add_argument("--entity", required=True)
    p_search.add_argument("--limit", type=int, default=5)
    p_search.add_argument("--json", action="store_true")
    p_search.set_defaults(func=_cmd_search)

    p_verify = sub.add_parser("verify", help="verifica el ledger encadenado")
    p_verify.set_defaults(func=_cmd_verify)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
