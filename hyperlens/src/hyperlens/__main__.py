import argparse
from datetime import date
from itertools import chain
import json
import os
from pathlib import Path
import sys
import yaml

from .catalog import load_catalog
from .embed import Encoder, REVISION
from .exemplars import merge_references, oa_references, proposals, s2_references
from .resolve import coauthor_ids, journal_ids, resolve_anchors, verify_profiles
from .transport import Client, save


def run():
    parser = argparse.ArgumentParser(description="Resolve the public homepage research catalog")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="hyperlens directory or parent checkout")
    parser.add_argument("--state", type=Path, help="HTTP cache, embeddings and resolved catalog")
    parser.add_argument("--offline", action="store_true", help="read cached metadata only")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    ex = sub.add_parser("exemplars")
    ex.add_argument("--propose", action="store_true", required=True)
    ex.add_argument("--output", type=Path, help="new output path for a fresh proposal")
    window = sub.add_parser("window", help="build the seven complete UTC days ending on --until")
    window.add_argument("--until", type=date.fromisoformat)
    window.add_argument("--min-points", type=int, default=0)
    daily = sub.add_parser("daily", help="extend the last public snapshot through yesterday UTC")
    daily.add_argument("--previous", type=Path, required=True)
    daily.add_argument("--output", type=Path, required=True)
    daily.add_argument("--until", type=date.fromisoformat)
    daily.set_defaults(min_points=1)
    backfill = sub.add_parser("backfill", help="prepend a contiguous historical slice to a staging snapshot")
    backfill.add_argument("--previous", type=Path, required=True)
    backfill.add_argument("--output", type=Path, required=True)
    backfill.add_argument("--from", dest="since", type=date.fromisoformat)
    backfill.set_defaults(min_points=1, until=None)
    directions = sub.add_parser("directions", help="refresh research directions in a staging snapshot")
    directions.add_argument("--data", type=Path, required=True)
    directions.add_argument("--force", action="store_true")
    audit = sub.add_parser("audit", help="estimate recall from a seven-day sample of excluded records")
    audit.add_argument("--data", type=Path, required=True)
    audit.add_argument("--until", type=date.fromisoformat)
    validation = sub.add_parser("validate-site")
    validation.add_argument("site", type=Path)
    validation.add_argument("--min-points", type=int, default=0)
    args = parser.parse_args()
    if args.command == "validate-site":
        from .build import validate
        print(json.dumps(validate(args.site, args.min_points), indent=2))
        return
    root = args.root.resolve()
    if not (root / "lens.yaml").exists():
        root = root / "hyperlens"
    if args.command == "directions":
        from .directions import refresh
        cfg = yaml.safe_load((root / "lens.yaml").read_bytes())
        refresh(root, args.data, cfg, force=args.force)
        return
    if args.command == "audit":
        from .audit import refresh
        cfg = yaml.safe_load((root / "lens.yaml").read_bytes())
        refresh(root, args.data, cfg, until=args.until)
        return
    state = args.state or root / ".state"
    cfg, themes, anchors = load_catalog(root)
    out = getattr(args, "output", None) or root / "exemplars.yaml"
    if args.command == "exemplars" and out.exists():
        parser.error(f"{out} already exists; use --output with a new filename")
    client = Client(state / "http", cfg["sources"]["contact_email"], args.offline)
    if args.command in ("daily", "backfill"):
        from .daily import restore_vectors
        restore_vectors(args.previous, state / "embeddings")
    encoder = Encoder(state / "embeddings", cfg["embedding"]["model"], offline=args.offline)
    cache = None
    if args.command == "daily":
        from .catalog_cache import resolve_daily
        from .transport import Unavailable
        if not args.offline and os.getenv("OPENALEX_API_KEY"):
            try:
                probe = client.json("https://api.openalex.org/rate-limit")
                if probe.get("api_key") and probe.get("rate_limit"):
                    print("OpenAlex authenticated quota check succeeded.", flush=True)
                else:
                    print("OpenAlex quota check did not confirm authentication.", flush=True)
            except Unavailable as exc:
                print(f"OpenAlex quota check unavailable: {exc}", flush=True)
        examples = yaml.safe_load((root / cfg["exemplars"]["file"]).read_bytes())
        cache = resolve_daily(client, root, anchors, cfg, examples, args.previous, encoder)
        owner, people, journals = cache["owner"], cache["people"], cache["journals"]
    else:
        owner, evidence = resolve_anchors(client, root, anchors, cfg)
        people = coauthor_ids(client, evidence, cfg["people_always_screened"])
        journals = journal_ids(client, cfg["sources"]["journals"])
        verify_profiles(cfg, owner, people, journals)
        encoder.encode(anchors)
    catalog = dict(model=cfg["embedding"]["model"], revision=REVISION, owner=owner, people=people,
                   journals=journals, anchors=anchors)
    save(state / "catalog.json", json.dumps(catalog, ensure_ascii=False, indent=2).encode())
    if cache:
        catalog["cache"] = cache
    for a in anchors:
        print(f'{a["key"]}: {a["status"]}, abstract={a["abstract_source"]}')
    print(f"{len(anchors)} resolved anchors; {len(themes)} themes; {len(people)} co-authors; {len(journals)} journals")
    if args.command in ("window", "daily", "backfill"):
        from .window import bootstrap
        result = bootstrap(args, root, state, cfg, themes, catalog, client, encoder)
        if args.command in ("daily", "backfill"):
            from .daily import export
            export(Path(result["site"]).parent, state / "embeddings", args.output)
        print(json.dumps(result, indent=2))
    if args.command == "exemplars":
        warnings = []
        papers = merge_references(chain(oa_references(client, anchors), s2_references(client, anchors, warnings)), anchors)
        result = proposals(anchors, themes, papers, encoder, cfg["exemplars"]["auto_per_theme"])
        for msg in warnings:
            print(msg, file=sys.stderr)
        print("Eligible exemplars:", {key: len(v) for key, v in result.items()})
        content = yaml.safe_dump(result, allow_unicode=True, sort_keys=False, width=105)
        save(out, content.encode(), exclusive=True)


if __name__ == "__main__":
    run()
