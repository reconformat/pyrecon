# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""P5: the wall is read once, numpy output, transform fast paths."""
import io
import os

import pytest

from recon import MeldReader, MeldWriter, WallReader, WallWriter
from recon.trans import wall2meld
from recon.util import parse_transform


class CountingFile(io.BytesIO):
    reads = 0

    def read(self, *args):
        self.reads += 1
        return super().read(*args)


def make_wall(rows=50):
    fp = io.BytesIO()
    wall = WallWriter(fp)
    t = wall.add_table("T")
    for s in ("a", "b", "c"):
        t.add_signal(s)
    t.add_alias("neg_a", "a", "inv")
    o = wall.add_object("o")
    wall.finalize()
    for i in range(rows):
        t.add_row(a=float(i), b=i, c=i % 2 == 0)
        if i % 10 == 0:
            o.add_fields(step=i)
    wall.flush()
    return fp.getvalue()


def test_wall_is_read_once():
    fp = CountingFile(make_wall())
    reader = WallReader(fp)
    before = fp.reads
    t = reader.read_table("T")
    for v in t.variables():
        t.data(v)
    assert reader.read_object("o").data == {"step": 40}
    entries = 50 + 5  # rows, and field entries every 10 rows
    assert fp.reads - before == 2 * entries  # one pass: a length and a body per entry


def test_columns_are_independent_copies():
    t = WallReader(io.BytesIO(make_wall())).read_table("T")
    first = t.data("a")
    first.append("changed")
    assert t.data("a") == [float(i) for i in range(50)]


def test_empty_table_columns():
    fp = io.BytesIO()
    wall = WallWriter(fp)
    t = wall.add_table("T")
    t.add_signal("a")
    t.add_signal("b")
    wall.finalize()
    r = WallReader(io.BytesIO(fp.getvalue())).read_table("T")
    assert r.data("a") == [] and r.data("b") == []


def test_as_numpy(out):
    np = pytest.importorskip("numpy")
    t = WallReader(io.BytesIO(make_wall())).read_table("T")
    a = t.data("neg_a", as_numpy=True)
    assert isinstance(a, np.ndarray) and a.dtype == np.float64
    assert a[3] == -3.0
    assert t.data("c", as_numpy=True).dtype == np.bool_

    path = os.path.join(out, "x.mld")
    with MeldWriter(path) as meld:
        mt = meld.add_table("T")
        mt.add_signal("x")
        meld.finalize()
        mt.write("x", [1, 2, 3])
    with MeldReader(path) as meld:
        x = meld.read_table("T").data("x", as_numpy=True)
        assert x.dtype.kind == "i" and list(x) == [1, 2, 3]


def test_wall2meld_reads_the_wall_once(out, monkeypatch):
    wall_path = os.path.join(out, "w.wll")
    with open(wall_path, "wb") as fp:
        fp.write(make_wall())
    loads = []
    original = WallReader._load

    def counting_load(self):
        if self._rows is None:
            loads.append(1)
        original(self)

    monkeypatch.setattr(WallReader, "_load", counting_load)
    meld_path = os.path.join(out, "w.mld")
    wall2meld(wall_path, meld_path)
    assert loads == [1]
    with MeldReader(meld_path) as meld:
        assert meld.read_table("T").data("neg_a")[:3] == [-0.0, -1.0, -2.0]


@pytest.mark.parametrize("text,data,expected", [
    ("aff(2,1)", [1.0, 2.5], [3.0, 6.0]),
    ("aff(2,1)", [1, 2], [3.0, 5.0]),          # ints give floats (8.2.2)
    ("aff(2,1)", [1, 2.5], [3.0, 6.0]),
    ("aff(2,1)", [True, 1.0], [True, 3.0]),    # booleans unchanged
    ("inv", [1, 2.5], [-1, -2.5]),
    ("inv", [True, 1], [False, -1]),
    ("inv", [], []),
])
def test_transform_fast_and_slow_paths(text, data, expected):
    result = parse_transform(text).apply(data)
    assert result == expected
    assert [type(x) for x in result] == [type(x) for x in expected]

