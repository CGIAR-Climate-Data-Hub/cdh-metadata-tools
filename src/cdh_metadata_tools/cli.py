"""Command-line interface for ``metadata-tools``.

Subcommands (pygeometa-style):

    metadata-tools schemas                       list output schemas
    metadata-tools validate  RECORD.yaml         parse (+ optional JSON Schema)
    metadata-tools generate  RECORD.yaml --schema stac [--output out.json]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from cdh_metadata_tools import __version__
from cdh_metadata_tools.errors import RecordError
from cdh_metadata_tools.io import read_mcf
from cdh_metadata_tools.model import CDHRecord
from cdh_metadata_tools.schemas import SCHEMAS, get_schema
from cdh_metadata_tools.validation import validate_record


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="metadata-tools",
        description="Convert CDH authoring metadata to STAC / OGC API - Records.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("schemas", help="list available output schemas")

    p_info = sub.add_parser("info", help="sanity report on an authoring record")
    p_info.add_argument("record", type=Path)

    p_val = sub.add_parser("validate", help="validate an authoring record")
    p_val.add_argument("record", type=Path)
    p_val.add_argument(
        "--schema-file",
        type=Path,
        default=None,
        help="local CDH JSON Schema to validate against; defaults to the "
        "published bundled profile, which needs network",
    )

    p_gen = sub.add_parser("generate", help="convert a record to a target format")
    p_gen.add_argument("record", type=Path)
    p_gen.add_argument(
        "--schema",
        required=True,
        choices=sorted(SCHEMAS),
        help="output schema",
    )
    p_gen.add_argument(
        "--no-validate",
        action="store_true",
        help="skip STAC schema validation (which needs network to fetch extensions)",
    )
    p_gen.add_argument(
        "--output",
        type=Path,
        default=None,
        help=(
            "write to a .json file, or to a directory for the full catalog "
            "(collection + items); omit for stdout"
        ),
    )
    return parser


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _dispatch(args)
    except (RecordError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _dispatch(args: argparse.Namespace) -> int:

    if args.command == "schemas":
        for name in sorted(SCHEMAS):
            print(f"{name:14} {SCHEMAS[name].description}")
        return 0

    if args.command == "info":
        from cdh_metadata_tools.report import build_report, format_report

        record = CDHRecord.from_mcf(read_mcf(args.record))
        print(format_report(build_report(record)))
        return 0

    if args.command == "validate":
        mcf = read_mcf(args.record)
        errors = validate_record(mcf, args.schema_file)
        CDHRecord.from_mcf(mcf)  # structural parse; raises on bad shape
        if errors:
            print(f"INVALID: {len(errors)} error(s)", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        print("OK")
        return 0

    if args.command == "generate":
        record = CDHRecord.from_mcf(read_mcf(args.record))
        schema = get_schema(args.schema)
        if args.output:
            schema.save(record, args.output, validate=not args.no_validate)
            print(f"wrote {args.output}", file=sys.stderr)
        else:
            print(schema.write(record))
        return 0

    return 2
