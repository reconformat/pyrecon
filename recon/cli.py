"""
The ``recon`` command line tool.

    recon info FILE...          summary of tables, variables and objects
    recon dump FILE             canonical JSON of the whole file

FILE may be an http:// or https:// URL; a meld is then read with Range requests.
    recon wall2meld WALL MELD   convert a wall to a meld
    recon dsres2meld MAT MELD   convert a Dymola result file (needs the dsres extra)
"""
from __future__ import annotations

import argparse
import sys
from typing import Sequence

from .dump import detect_format, dump, write_json
from .meld import MeldReader
from .remote import open_input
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

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="recon",
                                     description="Inspect and convert recon wall and meld files.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("info", help="summarise wall or meld files")
    p.add_argument("files", nargs="+")

    p = sub.add_parser("dump", help="print a file as canonical JSON")
    p.add_argument("file")

    p = sub.add_parser("wall2meld", help="convert a wall file to a meld file")
    p.add_argument("wall")
    p.add_argument("meld")
    p.add_argument("--compress", action="store_true", help="bz2-compress the meld's blocks")
    p.add_argument("--large", action="store_true", default=None,
                   help="reserve 64-bit offsets (automatic for sources of 2 GiB or more)")

    p = sub.add_parser("dsres2meld", help="convert a Dymola .mat result file to a meld file")
    p.add_argument("mat")
    p.add_argument("meld")
    p.add_argument("--no-compress", action="store_true")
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
    if args.command == "wall2meld":
        from .trans import wall2meld
        wall2meld(args.wall, args.meld, compression=args.compress, large=args.large)
        return 0
    if args.command == "dsres2meld":
        try:
            from .trans import dsres2meld
            dsres2meld(args.mat, args.meld, verbose=args.verbose,
                       compression=not args.no_compress, single=not args.double,
                       large=args.large)
        except ImportError as e:
            parser.exit(2, "dsres2meld needs the dsres extra "
                           "(pip install 'pyrecon[dsres]'): %s\n" % (e,))
        return 0
    return 2

if __name__ == "__main__":
    sys.exit(main())
