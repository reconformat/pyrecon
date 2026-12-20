# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
The ``recon`` command line tool.

    recon info FILE...          summary of tables, variables and objects
    recon dump FILE             canonical JSON of the whole file
    recon tocsv FILE CSV        one table as CSV
    recon wall2meld WALL MELD   convert a wall to a meld
    recon csv2wall CSV WALL     convert CSV to a wall
    recon csv2meld CSV MELD     convert CSV to a meld
    recon dsres2meld MAT MELD   convert a Dymola result file (needs the dsres extra)

FILE may be an http:// or https:// URL; a meld is then read with Range requests.
CSV may be "-" for standard input or output.
"""
from __future__ import annotations

import argparse
import sys
from typing import Sequence

from .dump import detect_format, dump, write_json
from .meld import MeldReader
from .remote import open_input
from .serial import UnsupportedCodec
from .wall import WallReader

def _info(paths: Sequence[str]) -> int:
    """Print the structure of each file without reading any data."""
    for path in paths:
        fp, close = open_input(path)
        fmt = detect_format(fp)
        print("%s (%s)" % (path, fmt))
        reader = WallReader(fp) if fmt == "wall" else MeldReader(fp)
        with reader:
            if reader.metadata:
                print("  metadata: %s" % (reader.metadata,))
            if fmt == "meld" and reader.compression:
                print("  compression: %s" % (reader.codec,))
            tables = reader.tables()
            if not tables:
                print("  no tables")
            for tabname in tables:
                tab = reader.read_table(tabname)
                if fmt == "wall":
                    print("  table %s: %d signals, %d aliases" %
                          (tabname, len(tab.signals()), len(tab.aliases())))
                    for als in tab.aliases():
                        print("    %s = %s(%s)" % (als, tab.alias_transform_string(als) or "",
                                                  tab.alias_of(als)))
                else:
                    print("  table %s: %d variables" % (tabname, len(tab.signals())))
                if tab.metadata:
                    print("    metadata: %s" % (tab.metadata,))
            objects = reader.objects()
            if not objects:
                print("  no objects")
            for objname in objects:
                print("  object %s" % (objname,))
        if close:
            fp.close()
    return 0

def _compression_options(p: argparse.ArgumentParser, default: bool = False) -> None:
    """Options choosing how a written meld's blocks are compressed (CLARIFICATIONS.md 7)."""
    if default:
        p.add_argument("--no-compress", action="store_true",
                       help="store the blocks uncompressed (default: compressed)")
    else:
        p.add_argument("--compress", action="store_true",
                       help="compress the meld's blocks (gzip unless --codec says otherwise)")
    p.add_argument("--codec", choices=["gzip", "bzip2"],
                   help="the compression codec (default gzip; implies compression; "
                        "bzip2 is for readers that predate gzip)")
    p.add_argument("--no-shuffle", action="store_true",
                   help="do not shuffle float columns into byte planes before gzip")

def _compression(args: argparse.Namespace) -> bool | str:
    """The MeldWriter compression argument the options ask for."""
    if getattr(args, "no_compress", False):
        return False
    if args.codec or getattr(args, "compress", True):
        return args.codec or "gzip"
    return False

def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except UnsupportedCodec as e:  # also UnsupportedFilter
        print("recon: %s" % (e,), file=sys.stderr)
        return 1

def _main(argv: Sequence[str] | None) -> int:
    parser = argparse.ArgumentParser(prog="recon",
                                     description="Inspect and convert recon wall and meld files.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="summarise wall or meld files")
    p.add_argument("files", nargs="+")

    p = sub.add_parser("dump", help="print a file as canonical JSON")
    p.add_argument("file")

    p = sub.add_parser("write", help="write a recon-spec matrix scenario (exit 3 if not supported)")
    p.add_argument("scenario", help="the scenario, as msgpack")
    p.add_argument("out", help="the file to write: a wall if it ends in .wll, else a meld")

    p = sub.add_parser("wall2meld", help="convert a wall file to a meld file")
    p.add_argument("wall")
    p.add_argument("meld")
    _compression_options(p)
    p.add_argument("--large", action="store_true", default=None,
                   help="reserve 64-bit offsets (automatic for sources of 2 GiB or more)")

    p = sub.add_parser("tocsv", help="write one table of a wall or meld as CSV")
    p.add_argument("file")
    p.add_argument("csv", help='output file, or "-" for standard output')
    p.add_argument("--table", help="table to write (needed when there is more than one)")
    p.add_argument("--variables", help="comma-separated variables, in order (default: all)")

    for name, target in (("csv2wall", "wall"), ("csv2meld", "meld")):
        p = sub.add_parser(name, help="convert a CSV file (header row first) to a %s" % target)
        p.add_argument("csv", help='input file, or "-" for standard input')
        p.add_argument(target)
        p.add_argument("--table", default="csv", help="table name (default: csv)")
        p.add_argument("--auto", action="store_true",
                       help="keep integers, true/false and text (default: every cell is a float)")
        p.add_argument("--strip-units", action="store_true",
                       help='drop a trailing "[unit]" from column headings')
        p.add_argument("--delimiter", default=",")
        if target == "meld":
            _compression_options(p)
            p.add_argument("--single", action="store_true", help="store floats as float32")

    p = sub.add_parser("dsres2meld", help="convert a Dymola .mat result file to a meld file")
    p.add_argument("mat")
    p.add_argument("meld")
    _compression_options(p, default=True)
    p.add_argument("--double", action="store_true", help="store floats as float64")
    p.add_argument("--large", action="store_true", default=None,
                   help="reserve 64-bit offsets (automatic for sources of 2 GiB or more)")
    p.add_argument("-v", "--verbose", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "info":
        return _info(args.files)
    if args.command == "dump":
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")  # names may be any Unicode
        write_json(dump(args.file), sys.stdout)
        return 0
    if args.command == "write":
        import msgpack
        from .scenario import Unsupported, write_scenario
        with open(args.scenario, "rb") as fp:
            scenario = msgpack.unpackb(fp.read(), raw=False, strict_map_key=False)
        try:
            write_scenario(scenario, args.out, "wall" if args.out.endswith(".wll") else "meld")
        except Unsupported as e:
            print("not supported: %s" % e, file=sys.stderr)
            return 3
        return 0
    if args.command == "wall2meld":
        from .trans import wall2meld
        wall2meld(args.wall, args.meld, compression=_compression(args), large=args.large,
                  shuffle=not args.no_shuffle)
        return 0
    if args.command == "tocsv":
        from .csvio import to_csv
        fp, close = open_input(args.file)
        try:
            reader = WallReader(fp) if detect_format(fp) == "wall" else MeldReader(fp)
            variables = args.variables.split(",") if args.variables else None
            if args.csv == "-" and hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            to_csv(reader, args.csv, table=args.table, variables=variables)
        finally:
            if close:
                fp.close()
        return 0
    if args.command in ("csv2wall", "csv2meld"):
        from . import csvio
        options = dict(table=args.table, delimiter=args.delimiter,
                       value=csvio.auto_value if args.auto else float,
                       header=csvio.strip_units if args.strip_units else str)
        if args.command == "csv2wall":
            csvio.csv2wall(args.csv, args.wall, **options)
        else:
            csvio.csv2meld(args.csv, args.meld, compression=_compression(args),
                           single=args.single, shuffle=not args.no_shuffle, **options)
        return 0
    if args.command == "dsres2meld":
        try:
            from .trans import dsres2meld
            dsres2meld(args.mat, args.meld, verbose=args.verbose,
                       compression=_compression(args), single=not args.double,
                       large=args.large, shuffle=not args.no_shuffle)
        except ImportError as e:
            parser.exit(2, "dsres2meld needs the dsres extra "
                           "(pip install 'pyrecon[dsres]'): %s\n" % (e,))
        return 0
    return 2

if __name__ == "__main__":
    sys.exit(main())
