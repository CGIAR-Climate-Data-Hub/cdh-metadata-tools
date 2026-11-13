"""Command-line interface for ``metadata-tools``.

Subcommands (pygeometa-style):

    metadata-tools info      RECORD.yaml         what a record holds and produces
    metadata-tools validate  RECORD.yaml         check against the CDH JSON Schema
    metadata-tools generate  RECORD.yaml [--target stac] [--output out.json]
    metadata-tools build     RECORDS_DIR OUT_DIR [--base-url URL]
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from cdh_metadata_tools import __version__
from cdh_metadata_tools.io import load, read_record
from cdh_metadata_tools.report import build_report, format_report
from cdh_metadata_tools.targets import TARGETS, convert
from cdh_metadata_tools.targets.stac.catalog import build
from cdh_metadata_tools.validation import FetchError, validate_record


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="metadata-tools",
        description="Convert CDH authoring metadata to STAC.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="sanity report on an authoring record")
    p_info.add_argument("record", type=Path)

    p_val = sub.add_parser("validate", help="validate an authoring record")
    p_val.add_argument("record", type=Path)
    p_val.add_argument(
        "--schema-file",
        type=Path,
        default=None,
        help="local CDH JSON Schema to validate against; defaults to the "
        "published schema for the record's version, which needs network",
    )

    p_gen = sub.add_parser("generate", help="convert a record for a target")
    p_gen.add_argument("record", type=Path)
    p_gen.add_argument(
        "--target", default="stac", choices=TARGETS, help="what to convert to"
    )
    p_gen.add_argument(
        "--output",
        type=Path,
        default=None,
        help="write to file instead of stdout",
    )

    p_build = sub.add_parser(
        "build", help="build a static STAC catalog from a folder of records"
    )
    p_build.add_argument("records_dir", type=Path)
    p_build.add_argument("out_dir", type=Path)
    p_build.add_argument(
        "--base-url",
        help="URL the catalog is published at, stated on the root; omit for a "
        "catalog that names no address",
    )
    p_build.add_argument(
        "--catalog",
        type=Path,
        default=None,
        help="a STAC Catalog JSON file to use as the root",
    )
    p_build.add_argument(
        "--absolute",
        action="store_true",
        help="write full URLs in every link; needs --base-url. The default is "
        "relative links",
    )
    p_build.add_argument(
        "--validate", action="store_true", help="check output against STAC schemas"
    )
    return parser


def run(argv: list[str] | None = None) -> int:
    """Run the CLI. A bad record or failed download is one line, not a traceback."""
    args = build_parser().parse_args(argv)
    # Warnings only. At INFO, rustac logs every Item it writes to a parquet file
    logging.basicConfig(format="%(message)s")
    try:
        return _dispatch(args)
    except (ValueError, FetchError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "info":
        report = build_report(load(args.record), args.record.parent)
        print(format_report(report))
        return 0

    if args.command == "validate":
        errors = validate_record(read_record(args.record), args.schema_file)
        if errors:
            print(f"INVALID: {len(errors)} error(s)", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1
        print("OK")
        return 0

    if args.command == "generate":
        out = json.dumps(convert(load(args.record), args.target), indent=2)
        if args.output:
            args.output.write_text(out + "\n", encoding="utf-8")
            print(f"wrote {args.output}", file=sys.stderr)
        else:
            print(out)
        return 0

    built = build(
        args.records_dir,
        args.out_dir,
        args.base_url,
        catalog=args.catalog,
        absolute=args.absolute,
        validate=args.validate,
    )
    print(f"built {len(built)}: {', '.join(built)}")
    return 0
