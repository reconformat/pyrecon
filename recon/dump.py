# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Canonical dump of a wall or meld file.

The canonical form is the JSON structure the recon-spec conformance fixtures
use for their ``expected.json`` files (see recon-spec ``fixtures/README.md``)::

    {
      "format": "wall" | "meld",
      "metadata": {...},
      "tables": {
        "<table>": {
          "metadata": {...},
          "variables": {
            "<variable>": {"metadata": {...}, "values": [...]}
          }
        }
      },
      "objects": {
        "<object>": {"metadata": {...}, "fields": {...}}
      }
    }

Variable values are reported after any alias transform has been applied.
Absent or nil metadata is reported as ``{}``.
"""
from __future__ import annotations

import json
from typing import IO, Any

from .remote import open_input
from .util import FileArg
from .wall import WallReader, WALL_ID
from .meld import MeldReader, MELD_ID

def _meta(m: Any) -> dict[str, Any]:
    return {} if m is None else m

def detect_format(file: FileArg) -> str:
    """Return "wall" or "meld" from the file's leading identifier."""
    fp, close = open_input(file)
    try:
        pos = fp.tell()
        lead = fp.read(len(WALL_ID))
        fp.seek(pos)
    finally:
        if close:
            fp.close()
    if lead == WALL_ID:
        return "wall"
    if lead == MELD_ID:
        return "meld"
    raise IOError("Not a recon file (leading bytes %r)" % (lead,))

def _dump_wall(file: FileArg) -> dict[str, Any]:
    with WallReader(file) as wall:
        return _dump_wall_reader(wall)

def _dump_wall_reader(wall: WallReader) -> dict[str, Any]:
    if True:
        tables = {}
        for tabname in wall.tables():
            tab = wall.read_table(tabname)
            tables[tabname] = {
                "metadata": _meta(tab.metadata),
                "variables": {
                    v: {"metadata": _meta(tab.vmetadata(v)), "values": tab.data(v)}
                    for v in tab.variables()
                },
            }
        objects = {}
        for objname in wall.objects():
            obj = wall.read_object(objname)
            objects[objname] = {"metadata": _meta(obj.metadata), "fields": obj.data}
        return {"format": "wall", "metadata": _meta(wall.metadata),
                "tables": tables, "objects": objects}

def _dump_meld(file: FileArg) -> dict[str, Any]:
    with MeldReader(file) as meld:
        return _dump_meld_reader(meld)

def _dump_meld_reader(meld: MeldReader) -> dict[str, Any]:
    if True:
        tables = {}
        for tabname in meld.tables():
            tab = meld.read_table(tabname)
            vmeta = _meta(tab.var_metadata)
            tables[tabname] = {
                "metadata": _meta(tab.metadata),
                "variables": {
                    v: {"metadata": _meta(vmeta.get(v)), "values": tab.data(v)}
                    for v in tab.signals()
                },
            }
        objects = {}
        for objname in meld.objects():
            obj = meld.read_object(objname)
            objects[objname] = {"metadata": _meta(obj.metadata), "fields": obj.data}
        return {"format": "meld", "metadata": _meta(meld.metadata),
                "tables": tables, "objects": objects}

def dump(file: FileArg) -> dict[str, Any]:
    """Read a wall or meld file (name, path, URL or file object) into the
    canonical structure."""
    fp, close = open_input(file)  # opened once, so a URL is not fetched twice
    try:
        if detect_format(fp) == "wall":
            return _dump_wall(fp)
        return _dump_meld(fp)
    finally:
        if close:
            fp.close()

def write_json(data: dict[str, Any], fp: IO[str]) -> None:
    """Write a canonical structure as JSON (sorted keys, UTF-8 text)."""
    json.dump(data, fp, indent=1, sort_keys=True, ensure_ascii=False)
    fp.write("\n")
