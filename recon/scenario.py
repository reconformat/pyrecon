# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Writing a recon-spec matrix scenario (recon-spec matrix/README.md): ``recon write``.

A scenario is a msgpack map of file metadata, tables (signals with a type, aliases and rows)
and objects (field entries). This module writes one with pyrecon's writers, so the matrix can
check that every reader reads what pyrecon writes.
"""
from __future__ import annotations

from typing import Any

from .meld import MeldWriter
from .util import FileArg
from .wall import WallWriter


class Unsupported(Exception):
    """The scenario needs something pyrecon's writers cannot do."""


def _meta(m: Any) -> dict | None:
    return m or None


def _has_float(value: Any) -> bool:
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_has_float(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_float(v) for v in value)
    return False


def _single(s: dict, fmt: str) -> bool:
    """pyrecon narrows a whole meld to float 32 or nothing, and never a wall."""
    floats = [v["type"] for t in s["tables"] for v in t["signals"]
              if v["type"] in ("float64", "float32")]
    if "float32" not in floats:
        return False
    if fmt == "wall":
        raise Unsupported("pyrecon writes float 32 only in melds")
    if "float64" in floats or any(_has_float(f) for o in s["objects"] for f in o["fields"]):
        raise Unsupported("pyrecon writes float 32 only for every float of a meld")
    return True


def _declare(writer: Any, s: dict) -> tuple[list, list]:
    tables = []
    for t in s["tables"]:
        tw = writer.add_table(t["name"], metadata=_meta(t.get("metadata")))
        for v in t["signals"]:
            tw.add_signal(v["name"], metadata=_meta(v.get("metadata")))
        for a in t.get("aliases", []):
            tw.add_alias(a["name"], a["of"], transform=a.get("transform"),
                         metadata=_meta(a.get("metadata")))
        tables.append(tw)
    objects = [writer.add_object(o["name"], metadata=_meta(o.get("metadata")))
               for o in s.get("objects", [])]
    return tables, objects


def write_scenario(s: dict, file: FileArg, fmt: str) -> None:
    """Write scenario S to FILE as a "wall" or a "meld"."""
    s = {"metadata": {}, "tables": [], "objects": [], **s}
    single = _single(s, fmt)
    if fmt == "wall":
        with WallWriter(file, metadata=_meta(s["metadata"])) as w:
            tables, objects = _declare(w, s)
            w.finalize()
            for tw, t in zip(tables, s["tables"]):
                for row in t.get("rows", []):
                    tw.add_row(*row)
            for ow, o in zip(objects, s["objects"]):
                for entry in o.get("fields", []):
                    ow.add_fields(**entry)
    else:
        with MeldWriter(file, metadata=_meta(s["metadata"]), single=single) as m:
            tables, objects = _declare(m, s)
            m.finalize()
            for tw, t in zip(tables, s["tables"]):
                rows = t.get("rows", [])
                for k, v in enumerate(t["signals"]):
                    tw.write(v["name"], [row[k] for row in rows])
            for ow, o in zip(objects, s["objects"]):
                fields: dict = {}
                for entry in o.get("fields", []):
                    fields.update(entry)
                ow.write(**fields)
