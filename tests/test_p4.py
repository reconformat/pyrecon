# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Writer and reader behaviour required by recon-spec CLARIFICATIONS.md, and
regressions for the bugs fixed with it.
"""
import io
import os
import struct
import warnings

import msgpack
import pytest

from recon.meld import FinalizedMeld, MeldReader, MeldWriter, MissingData
from recon.util import ReconWarning, parse_transform
from recon.wall import FinalizedWall, WallReader, WallWriter

DATA = os.path.dirname(__file__)


def header_of(path):
    with open(path, "rb") as fp:
        data = fp.read()
    (n,) = struct.unpack(">I", data[14:18])
    return msgpack.unpackb(data[18:18 + n], raw=False, strict_map_key=False), data


# ---------------------------------------------------------------- writers

def test_meld_floats_are_double_by_default(out):
    path = os.path.join(out, "d.mld")
    with MeldWriter(path) as meld:
        t = meld.add_table("T")
        t.add_signal("x")
        meld.finalize()
        t.write("x", [0.1, 0.2])
    with MeldReader(path) as meld:
        assert meld.read_table("T").data("x") == [0.1, 0.2]


def test_meld_single_precision_data_full_precision_header(out):
    path = os.path.join(out, "s.mld")
    with MeldWriter(path, metadata={"tol": 0.1}, single=True) as meld:
        t = meld.add_table("T")
        t.add_signal("x")
        meld.finalize()
        t.write("x", [0.1])
    with MeldReader(path) as meld:
        assert meld.read_table("T").data("x") == [struct.unpack(">f", struct.pack(">f", 0.1))[0]]
        assert meld.metadata == {"tol": 0.1}


def test_writers_omit_nil_and_empty_optional_maps(out):
    wpath, mpath = os.path.join(out, "w.wll"), os.path.join(out, "m.mld")
    with WallWriter(wpath) as wall:
        t = wall.add_table("T")
        t.add_signal("a")
        wall.add_object("o")
        wall.finalize()
    header, _ = header_of(wpath)
    assert header == {"tabs": {"T": {"sigs": ["a"]}}, "objs": {"o": {}}}

    with MeldWriter(mpath) as meld:
        t = meld.add_table("T")
        t.add_signal("a")
        t.add_alias("b", "a", transform="")
        o = meld.add_object("o")
        meld.finalize()
        t.write("a", [1])
        o.write(k=1)
    header, _ = header_of(mpath)
    assert header["comp"] is False
    assert set(header) == {"tabs", "objs", "comp"}
    assert set(header["tabs"]["T"]) == {"vars", "toff"}
    assert "t" not in header["tabs"]["T"]["toff"]["b"]
    assert set(header["objs"]["o"]) == {"i", "l"}


def test_meld_padding_is_zeroed(out):
    path = os.path.join(out, "p.mld")
    with MeldWriter(path) as meld:
        t = meld.add_table("T")
        t.add_signal("a")
        meld.finalize()
        t.write("a", [1, 2, 3])
    header, data = header_of(path)
    n = struct.unpack(">I", data[14:18])[0]
    first = header["tabs"]["T"]["toff"]["a"]["i"]
    assert first > 18 + n
    assert data[18 + n:first] == b"\0" * (first - 18 - n)


def test_meld_close_without_finalize(out):
    path = os.path.join(out, "c.mld")
    meld = MeldWriter(path)
    meld.add_table("T")
    meld.close()
    with MeldReader(path) as r:
        assert r.tables() == ["T"]


def test_meld_close_reports_missing_object(out):
    path = os.path.join(out, "mo.mld")
    meld = MeldWriter(path)
    meld.add_object("o")
    meld.finalize()
    with pytest.raises(MissingData, match="'o'"):
        meld.close()
    # The file is still complete apart from the missing object (6.4)
    with MeldReader(path) as r:
        with pytest.raises(MissingData):
            r.read_object("o")


def test_meld_alias_after_finalize(out):
    meld = MeldWriter(io.BytesIO())
    t = meld.add_table("T")
    t.add_signal("a")
    meld.finalize()
    with pytest.raises(FinalizedMeld):
        t.add_alias("b", "a")


def test_meld_column_lengths_must_match(out):
    meld = MeldWriter(io.BytesIO())
    t = meld.add_table("T")
    t.add_signal("a")
    t.add_signal("b")
    meld.finalize()
    t.write("a", [1, 2])
    with pytest.raises(ValueError, match="rows"):
        t.write("b", [1])


def test_wall_signal_after_finalize():
    wall = WallWriter(io.BytesIO())
    t = wall.add_table("T")
    wall.finalize()
    with pytest.raises(FinalizedWall):
        t.add_signal("a")


@pytest.mark.parametrize("of", ["b", "nothing"])
def test_wall_alias_must_refer_to_a_signal(of):
    wall = WallWriter(io.BytesIO())
    t = wall.add_table("T")
    t.add_signal("a")
    t.add_alias("b", "a")
    t.add_alias("c", of)
    with pytest.raises(KeyError, match="not a signal"):
        wall.finalize()


def test_wall_missing_column_message():
    wall = WallWriter(io.BytesIO())
    t = wall.add_table("T")
    t.add_signal("a")
    t.add_signal("b")
    wall.finalize()
    with pytest.raises(KeyError, match="Missing values for columns"):
        t.add_row(a=1)


def test_wall_close_flushes(out):
    path = os.path.join(out, "f.wll")
    with WallWriter(path) as wall:
        t = wall.add_table("T")
        t.add_signal("a")
        wall.finalize()
        t.add_row(a=1)
    with WallReader(path) as r:
        assert r.read_table("T").data("a") == [1]


# ---------------------------------------------------------------- transforms

@pytest.mark.parametrize("text,values", [
    ("inv", [-1, -2.5, False, "s"]),
    (" inv ", [-1, -2.5, False, "s"]),
    ("aff(2,1)", [3.0, 6.0, True, "s"]),
    ("aff( 2e0 , +1. )", [3.0, 6.0, True, "s"]),
    ("aff(.5,-1E1)", [-9.5, -8.75, True, "s"]),
])
def test_transforms(text, values):
    result = parse_transform(text).apply([1, 2.5, True, "s"])
    assert result == values
    assert [type(x) for x in result] == [type(x) for x in values]


@pytest.mark.parametrize("text", [None, "", "   "])
def test_no_transform(text):
    assert parse_transform(text) is None


@pytest.mark.parametrize("text", ["neg", "aff(1)", "aff(1,2,3)", "aff(inf,0)",
                                  "aff(nan,0)", "aff(1_0,0)", "aff(1,0)x", "aff(1;0)", 3])
def test_invalid_transforms(text):
    with pytest.raises(ValueError):
        parse_transform(text)


def test_writers_reject_invalid_transforms():
    t = WallWriter(io.BytesIO()).add_table("T")
    t.add_signal("a")
    with pytest.raises(ValueError):
        t.add_alias("b", "a", transform="aff(1,0")


def _raw_wall(header, entries, tail=b""):
    h = msgpack.packb(header)
    out = [b"recon:wall:v01", struct.pack(">I", len(h)), h]
    for e in entries:
        b = msgpack.packb(e)
        out += [struct.pack(">I", len(b)), b]
    return io.BytesIO(b"".join(out) + tail)


def test_reader_invalid_transform_warns_and_returns_base_values():
    fp = _raw_wall({"tabs": {"T": {"sigs": ["a"], "als": {"b": {"s": "a", "t": "sqrt"}}}},
                    "objs": {}}, [{"T": [4.0]}])
    t = WallReader(fp).read_table("T")
    with pytest.warns(ReconWarning, match="sqrt"):
        assert t.data("b") == [4.0]


# ---------------------------------------------------------------- readers

def test_wall_reader_absent_and_nil_keys():
    fp = _raw_wall({"tabs": {"T": {"sigs": ["a"], "tmeta": None, "vmeta": None, "als": None}},
                    "objs": {"o": None}, "fmeta": None, "extra": 1},
                   [{"T": [1]}, {"ghost": 1}, {"o": {"k": 1}}])
    r = WallReader(fp)
    assert r.metadata == {}
    t = r.read_table("T")
    assert (t.metadata, t.var_metadata, t.aliases(), t.data("a")) == ({}, {}, [], [1])
    o = r.read_object("o")
    assert (o.metadata, o.data) == ({}, {"k": 1})


@pytest.mark.parametrize("tail", [struct.pack(">I", 100) + b"\x91\x01", b"\0\0", b"\0\0\0\0"])
def test_wall_reader_stops_at_truncated_or_bad_tail(tail):
    fp = _raw_wall({"tabs": {"T": {"sigs": ["a"]}}, "objs": {}}, [{"T": [1]}, {"T": [2]}], tail)
    r = WallReader(fp)
    with pytest.warns(ReconWarning):
        assert r.read_table("T").data("a") == [1, 2]
    assert r.truncated


def test_wall_reader_clean_file_is_not_truncated():
    fp = _raw_wall({"tabs": {"T": {"sigs": ["a"]}}, "objs": {}}, [{"T": [1]}])
    r = WallReader(fp)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert r.read_table("T").data("a") == [1]
    assert not r.truncated


def test_meld_reader_without_comp_and_with_nil_maps():
    block = msgpack.packb([1.5, 2.5])
    header = {"tabs": {"T": {"vars": ["a"], "toff": {"a": {"i": 0, "l": len(block), "t": ""}},
                             "tmeta": None}}, "objs": {}, "fmeta": None}
    h = msgpack.packb(header)
    start = 18 + len(h)
    header["tabs"]["T"]["toff"]["a"]["i"] = start
    h2 = msgpack.packb(header)
    h2 += b"\0" * (len(h) - len(h2))
    assert len(h2) == len(h)
    fp = io.BytesIO(b"recon:meld:v01" + struct.pack(">I", len(h)) + h2 + block)
    r = MeldReader(fp)
    assert r.compression is False and r.metadata == {}
    t = r.read_table("T")
    assert (t.metadata, t.data("a")) == ({}, [1.5, 2.5])


def test_meld_reader_no_such_object(out):
    meld = MeldWriter(io.BytesIO())
    meld.finalize()
    fp = meld.fp
    meld.close()
    fp.seek(0)
    with pytest.raises(NameError, match="No object named nope"):
        MeldReader(fp).read_object("nope")


# ---------------------------------------------------------------- dsres2meld

def test_dsres2meld_alias_signs(out):
    """Every variable, alias or not, must read back as DyMat gives it."""
    DyMat = pytest.importorskip("DyMat")
    from recon.trans import dsres2meld
    src = os.path.join(DATA, "fullRobot.mat")
    path = os.path.join(out, "robot.mld")
    dsres2meld(src, path, compression=False, single=False)
    mf = DyMat.DyMatFile(src)
    wrong = []
    with MeldReader(path) as meld:
        for block in mf.blocks():
            table = meld.read_table("T%d" % block)
            for name in mf.names(block):
                if list(mf.data(name).astype(float)) != table.data(name):
                    wrong.append(name)
    assert wrong == []
