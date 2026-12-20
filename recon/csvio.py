# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
CSV import and export.

``csv2wall`` and ``csv2meld`` turn a CSV file whose first row names the
columns into one table (named ``csv`` by default, as in jrecon) with a signal
per column. ``to_csv`` writes one table of a wall or meld as CSV, with a
column per variable (aliases included, transformed).

Values are parsed with ``value`` (default ``float``, as in jrecon); an empty
cell becomes nil. Pass ``value=auto_value`` to keep integers, booleans and
text as such. ``header`` maps each column heading to a variable name, for
example to drop a unit suffix (``strip_units``).

Floats are written with ``repr``, so a table written by ``to_csv`` and read
back by ``csv2meld`` has the same values.
"""
from __future__ import annotations

import csv
import io
import sys
from typing import Any, Callable, Iterable, TextIO

from .meld import MeldReader, MeldWriter
from .util import FileArg
from .wall import WallReader, WallWriter

DEFAULT_TABLE = "csv"


def auto_value(text: str) -> Any:
    """Parse a cell as int, float, true/false (any case), or keep it as text."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    lower = text.lower()
    if lower in ("true", "false"):
        return lower == "true"
    return text


def strip_units(heading: str) -> str:
    """``"x [m/s]"`` -> ``"x"``: drop a trailing bracketed unit, as jrecon's tests do."""
    heading = heading.strip()
    if heading.endswith("]") and "[" in heading:
        return heading[:heading.rindex("[")].strip()
    return heading


def _open_text(f: Any, mode: str) -> tuple[TextIO, bool]:
    if f == "-":
        return (sys.stdin if mode == "r" else sys.stdout), False
    if isinstance(f, (str, bytes)) or hasattr(f, "__fspath__"):
        return open(f, mode, newline="", encoding="utf-8-sig" if mode == "r" else "utf-8"), True
    return f, False


def _rows(reader: Iterable[list[str]], header: Callable[[str], str],
          value: Callable[[str], Any]) -> tuple[list[str], Iterable[list[Any]]]:
    it = iter(reader)
    try:
        headings = next(it)
    except StopIteration:
        raise ValueError("The CSV file is empty: it needs a header row") from None
    names = [header(h) for h in headings]
    seen: set[str] = set()
    for n in names:
        if n in seen:
            raise ValueError("Two CSV columns are both named %r" % (n,))
        seen.add(n)

    def parse(line: int, row: list[str]) -> list[Any]:
        if len(row) != len(names):
            raise ValueError("CSV line %d has %d cells; the header has %d"
                             % (line, len(row), len(names)))
        out = []
        for name, cell in zip(names, row):
            if cell == "":
                out.append(None)
                continue
            try:
                out.append(value(cell))
            except ValueError as e:
                raise ValueError("CSV line %d, column %r: cannot read %r (%s)"
                                 % (line, name, cell, e)) from None
        return out

    rows = (parse(i, row) for i, row in enumerate(it, start=2) if row)
    return names, rows


def csv2wall(csvfile: Any, wallfile: FileArg, table: str = DEFAULT_TABLE,
             header: Callable[[str], str] = str, value: Callable[[str], Any] = float,
             metadata: dict[str, Any] | None = None, flush_every: int = 1000,
             **csv_options: Any) -> None:
    """Convert CSV (path, "-" for stdin, or text file) to a wall, streaming rows."""
    fp, close = _open_text(csvfile, "r")
    try:
        names, rows = _rows(csv.reader(fp, **csv_options), header, value)
        with WallWriter(wallfile, metadata=metadata) as wall:
            t = wall.add_table(table)
            for n in names:
                t.add_signal(n)
            wall.finalize()
            for i, row in enumerate(rows, start=1):
                t.add_row(*row)
                if i % flush_every == 0:
                    wall.flush()
    finally:
        if close:
            fp.close()


def csv2meld(csvfile: Any, meldfile: FileArg, table: str = DEFAULT_TABLE,
             header: Callable[[str], str] = str, value: Callable[[str], Any] = float,
             metadata: dict[str, Any] | None = None, compression: bool | str = False,
             single: bool = False, large: bool = False, shuffle: bool = True,
             **csv_options: Any) -> None:
    """
    Convert CSV to a meld. The whole file is read before columns are written. compression and
    shuffle are as for MeldWriter.
    """
    fp, close = _open_text(csvfile, "r")
    try:
        names, rows = _rows(csv.reader(fp, **csv_options), header, value)
        columns: list[list[Any]] = [[] for _ in names]
        for row in rows:
            for col, v in zip(columns, row):
                col.append(v)
    finally:
        if close:
            fp.close()
    with MeldWriter(meldfile, metadata=metadata, compression=compression,
                    single=single, large=large, shuffle=shuffle) as meld:
        t = meld.add_table(table)
        for n in names:
            t.add_signal(n)
        meld.finalize()
        for n, col in zip(names, columns):
            t.write(n, col)


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, (bytes, bytearray, list, dict)):
        raise ValueError("Cannot write a %s value as a CSV cell" % (type(v).__name__,))
    return str(v)


def to_csv(reader: WallReader | MeldReader, csvfile: Any, table: str | None = None,
           variables: list[str] | None = None, **csv_options: Any) -> None:
    """
    Write one table of an open wall or meld as CSV (path, "-" for stdout, or
    text file). ``table`` may be omitted when the file has exactly one.
    ``variables`` picks and orders the columns (default: all, signals first).
    """
    tables = reader.tables()
    if table is None:
        if len(tables) != 1:
            raise ValueError("The file has %d tables (%s); name one"
                             % (len(tables), ", ".join(tables)))
        table = tables[0]
    t = reader.read_table(table)
    if variables is None:
        variables = t.variables() if hasattr(t, "variables") else t.signals()
    columns = [t.data(v) for v in variables]
    lengths = {len(c) for c in columns}
    if len(lengths) > 1:
        raise ValueError("The columns of table %r have different lengths %s"
                         % (table, sorted(lengths)))
    fp, close = _open_text(csvfile, "w")
    try:
        w = csv.writer(fp, lineterminator="\n", **csv_options)
        w.writerow(variables)
        for row in zip(*columns):
            w.writerow([_cell(v) for v in row])
    finally:
        if close:
            fp.close()
        elif isinstance(fp, io.TextIOBase):
            fp.flush()
