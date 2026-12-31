"""python -m parser.cli run --year 2023 --output ./dist/ors_data.db"""
import argparse
import hashlib
import os
import tempfile
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import sqlite3

from .cache import Cache, atomic_write
from .database import export_parquet
from .discovery import discover, load_manifest, pin_manifest
from .pipeline import build


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    explorer = commands.add_parser('explorer', help='export a static searchable law explorer')
    explorer.add_argument('--database', type=Path, required=True)
    explorer.add_argument('--output', type=Path, required=True)
    run = commands.add_parser("run", help="acquire, parse and atomically publish SQLite")
    run.add_argument("--year", type=int, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--manifest", type=Path, help="pinned source list; local paths are relative to this file")
    run.add_argument("--cache", type=Path, default=Path(".ors-cache"))
    run.add_argument("--offline", action="store_true")
    run.add_argument("--refresh", action="store_true")
    run.add_argument("--chapters", help="comma-separated chapter selection (marks output as selected)")
    run.add_argument("--session-limit", type=int, help="limit session documents (marks output as selected)")
    run.add_argument("--parquet-dir", type=Path)
    run.add_argument("--quiet", action="store_true")
    validate = commands.add_parser("validate", help="resumable document-level validation; no dataset publication")
    validate.add_argument("--manifest", type=Path, action="append", default=[])
    validate.add_argument("--session-plan", type=Path, action="append", default=[])
    validate.add_argument("--gold-manifest", type=Path, action="append", default=[])
    validate.add_argument("--from-year", type=int)
    validate.add_argument("--to-year", type=int)
    validate.add_argument("--plan-dir", type=Path, default=Path("operations"))
    validate.add_argument("--output", type=Path, required=True)
    validate.add_argument("--cache", type=Path, default=Path(".ors-cache"))
    validate.add_argument("--offline", action="store_true")
    validate.add_argument("--refresh", action="store_true")
    validate.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if args.command == 'explorer':
        from .explorer import export_explorer
        print(json.dumps(export_explorer(args.database, args.output), sort_keys=True))
        return 0
    if args.command == "validate":
        from .validation import validate_many, session_plan_manifest, plans_for_years, gold_manifests
        try:
            manifests = [load_manifest(p) for p in args.manifest]
            manifests += [session_plan_manifest(p) for p in args.session_plan]
            for path in args.gold_manifest:
                manifests += gold_manifests(path)
            if args.from_year is not None or args.to_year is not None:
                if args.from_year is None or args.to_year is None:
                    raise ValueError("--from-year and --to-year must be supplied together")
                manifests += plans_for_years(args.plan_dir, args.from_year, args.to_year)
            if not manifests:
                raise ValueError("provide a manifest, operational plan, gold manifest or year range")
            cache = Cache(args.cache, args.offline, args.refresh)
            log = (lambda text: print(text, file=sys.stderr, flush=True)) if not args.quiet else (lambda _: None)
            report = validate_many(manifests, cache, args.output, log)
            print(json.dumps(report, sort_keys=True))
            return 0 if report["review_gate_passed"] else 1
        except (ValueError, OSError, KeyError, TypeError, ImportError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
    if not 1800 <= args.year <= 2199:
        parser.error('--year must be a publication year between 1800 and 2199')
    chapter_selection = [n.strip().upper() for n in args.chapters.split(',')] if args.chapters else None
    if chapter_selection:
        import re
        if any(not re.fullmatch(r'[1-9]\d{0,2}[A-Z]?', n) for n in chapter_selection):
            parser.error('--chapters must contain chapter numbers such as 1,161,279A')
    if args.manifest and (args.chapters or args.session_limit):
        parser.error("--chapters/--session-limit cannot be combined with --manifest")
    if args.session_limit is not None and args.session_limit < 1:
        parser.error("--session-limit must be positive")
    log = (lambda text: print(text, file=sys.stderr, flush=True)) if not args.quiet else (lambda _: None)
    try:
        cache = Cache(args.cache, args.offline, args.refresh)
        if args.parquet_dir:
            import duckdb  # fail before publishing SQLite if optional dependency is absent
        manifest = load_manifest(args.manifest) if args.manifest else discover(
            cache, args.year, chapter_selection, args.session_limit, log)
        if manifest.get("edition_year") != args.year:
            raise ValueError("manifest edition does not match --year")
        manifest = pin_manifest(manifest, cache)
        # Acquisition is useful evidence even when a later parser gate fails.
        # Retain it so a corrected parser can resume with pinned offline inputs.
        atomic_write(args.output.with_suffix(".acquired.json"), json.dumps(manifest, indent=2, sort_keys=True).encode())
        # Finish all costly operations before touching the published dataset.
        # Individual replacements are atomic; cross-directory promotion is not
        # a filesystem transaction, so the report also pins the database hash.
        with ExitStack() as staging:
            work = Path(staging.enter_context(tempfile.TemporaryDirectory(dir=args.output.parent)))
            database = work / "staged.db"
            report = build(manifest, cache, database, log)
            checksum = hashlib.sha256()
            with database.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    checksum.update(chunk)
            report["database_sha256"] = checksum.hexdigest()
            parquet = None
            if args.parquet_dir:
                args.parquet_dir.parent.mkdir(parents=True, exist_ok=True)
                parquet = Path(staging.enter_context(tempfile.TemporaryDirectory(dir=args.parquet_dir.parent)))
                export_parquet(database, parquet)
            manifest_file, report_file = work / "manifest.json", work / "report.json"
            atomic_write(manifest_file, json.dumps(manifest, indent=2, sort_keys=True).encode())
            atomic_write(report_file, json.dumps(report, indent=2, sort_keys=True).encode())
            if parquet:
                args.parquet_dir.mkdir(parents=True, exist_ok=True)
                for item in sorted(parquet.glob("*.parquet")):
                    os.replace(item, args.parquet_dir / item.name)
            os.replace(manifest_file, args.output.with_suffix(".manifest.json"))
            os.replace(report_file, args.output.with_suffix(".report.json"))
            os.replace(database, args.output)
        print(json.dumps(report, sort_keys=True))
        return 0
    except (ValueError, OSError, ImportError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
