# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Meld codecs and filters (recon-spec CLARIFICATIONS.md section 7): gzip and bzip2 blocks, the
shuffle filter, and codecs or filters a reader does not know.
"""
import gzip
import os
import struct

import msgpack
import pytest

from recon import MeldReader, MeldWriter, UnsupportedCodec, UnsupportedFilter, dump
from recon.cli import main
from recon.meld import MELD_ID
from recon.serial import shuffle, unshuffle
from recon.wall import WallWriter


def write(path, columns, single=False, aliases=(), **options):
    """A meld of one table T with the given columns (and aliases of them), and an object o."""
    with MeldWriter(path, single=single, **options) as meld:
        t = meld.add_table("T")
        for name in columns:
            t.add_signal(name)
        for alias, of, transform in aliases:
            t.add_alias(alias, of, transform)
        obj = meld.add_object("o")
        meld.finalize()
        for name, values in columns.items():
            t.write(name, values)
        obj.write(a=1.5, b="text")


def header(path):
    with MeldReader(path) as meld:
        return meld.header


def block(path, name):
    """The raw bytes of a variable's block."""
    off = header(path)["tabs"]["T"]["toff"][name]
    with open(path, "rb") as fp:
        fp.seek(off["i"])
        return fp.read(off["l"])


def values(path, name):
    with MeldReader(path) as meld:
        return meld.read_table("T").data(name)


def craft(path, head, blocks):
    """
    A meld written by hand: in head, each variable's entry has "b", the index in blocks of its
    block, in place of "i" and "l".
    """
    entries = [e for tab in head.get("tabs", {}).values() for e in tab["toff"].values()]
    # Offsets packed as uint32 placeholders first, so the header's size is known
    for e in entries:
        e["i"] = e["l"] = 0xFFFFFFFF
    size = len(msgpack.packb(head))
    start = len(MELD_ID) + 4 + size
    for e in entries:
        k = e.pop("b")
        e["i"] = start + sum(len(b) for b in blocks[:k])
        e["l"] = len(blocks[k])
    packed = msgpack.packb(head)  # no longer than size: padding follows (6.2)
    with open(path, "wb") as fp:
        fp.write(MELD_ID + struct.pack(">I", len(packed)) + packed
                 + b"\0" * (size - len(packed)) + b"".join(blocks))


F64 = [0.0, 1.5, -2.25, 1e300, float("inf")]
F32 = [0.0, 1.5, -2.25, 3.0e38, 0.1]


# -- gzip --------------------------------------------------------------------------------

def test_gzip_is_the_default_codec(out):
    path = os.path.join(out, "g.mld")
    write(path, {"x": F64, "i": [1, 2, 3, 4, 5]}, compression=True)
    h = header(path)
    assert h["comp"] == "gzip"
    assert block(path, "x")[:2] == b"\x1f\x8b" and block(path, "i")[:2] == b"\x1f\x8b"
    with MeldReader(path) as meld:
        assert meld.compression is True and meld.codec == "gzip"
        assert meld.read_table("T").data("x") == F64
        assert meld.read_table("T").data("i") == [1, 2, 3, 4, 5]
        assert meld.read_object("o").data == {"a": 1.5, "b": "text"}


def test_gzip_blocks_are_independent_members(out):
    path = os.path.join(out, "g.mld")
    write(path, {"i": [1, 2, 3]}, compression="gzip", shuffle=False)
    assert msgpack.unpackb(gzip.decompress(block(path, "i"))) == [1, 2, 3]


def test_bzip2_when_asked(out):
    path = os.path.join(out, "b.mld")
    write(path, {"x": F64}, aliases=[("y", "x", "inv")], compression="bzip2")
    h = header(path)
    assert h["comp"] is True
    assert block(path, "x")[:3] == b"BZh"
    # Filters are only allowed with a string comp (7.7)
    assert all("f" not in e for e in h["tabs"]["T"]["toff"].values())
    with MeldReader(path) as meld:
        assert meld.codec == "bzip2"
        assert meld.read_table("T").data("y") == [-x for x in F64]


def test_uncompressed_has_no_filter(out):
    path = os.path.join(out, "u.mld")
    write(path, {"x": F64})
    h = header(path)
    assert h["comp"] is False
    assert "f" not in h["tabs"]["T"]["toff"]["x"]
    with MeldReader(path) as meld:
        assert meld.compression is False and meld.codec is None


def test_unknown_compression_argument():
    with pytest.raises(ValueError):
        MeldWriter(os.devnull, compression="lzma")


# -- shuffle ---------------------------------------------------------------------------

@pytest.mark.parametrize("single,data,marker", [(False, F64, 0xCB), (True, F32, 0xCA)])
def test_shuffle_round_trip(out, single, data, marker):
    path = os.path.join(out, "s.mld")
    write(path, {"x": data, "n": [7.0] * 5}, single=single, compression=True,
          aliases=[("y", "x", "aff(2,1)")])
    toff = header(path)["tabs"]["T"]["toff"]
    # An alias carries the same filter as its base, as it shares its block (7.7)
    assert toff["x"]["f"] == toff["y"]["f"] == toff["n"]["f"] == "shuffle"
    raw = gzip.decompress(block(path, "x"))
    # The first byte plane is every record's type byte
    assert raw[0] == 0x95 and raw[1:6] == bytes([marker]) * 5
    got = values(path, "x")
    if single:
        assert got == [struct.unpack(">f", struct.pack(">f", v))[0] for v in data]
    else:
        assert got == data
    assert values(path, "y") == [v * 2 + 1 for v in got]


@pytest.mark.parametrize("single", [False, True])
@pytest.mark.parametrize("n", [0, 1, 15, 16, 65535, 65536])
def test_shuffle_lengths(out, single, n):
    path = os.path.join(out, "s.mld")
    data = [k * 0.25 - 3 for k in range(n)]
    write(path, {"x": data}, single=single, compression=True)
    entry = header(path)["tabs"]["T"]["toff"]["x"]
    # An empty column has nothing to shuffle and is stored unfiltered
    assert entry.get("f") == ("shuffle" if n else None)
    assert values(path, "x") == data


def test_mixed_columns_are_not_shuffled(out):
    path = os.path.join(out, "m.mld")
    cols = {"mixed": [1.5, 2, 3.5], "ints": [1, 2, 3], "bools": [True, False, True],
            "text": ["a", "b", "c"], "nil": [1.5, None, 2.5], "f": [1.0, 2.0, 3.0]}
    write(path, cols, compression=True)
    toff = header(path)["tabs"]["T"]["toff"]
    assert {k for k, e in toff.items() if "f" in e} == {"f"}
    for name, data in cols.items():
        assert values(path, name) == data


def test_no_shuffle(out):
    path = os.path.join(out, "n.mld")
    write(path, {"x": F64}, compression=True, shuffle=False)
    assert "f" not in header(path)["tabs"]["T"]["toff"]["x"]
    assert values(path, "x") == F64


def test_shuffle_compresses_better(out):
    data = [1000.0 + k * 0.001 for k in range(20000)]
    sizes = {}
    for flag in (False, True):
        path = os.path.join(out, "c%d.mld" % flag)
        write(path, {"x": data}, compression=True, shuffle=flag)
        sizes[flag] = header(path)["tabs"]["T"]["toff"]["x"]["l"]
        assert values(path, "x") == data
    assert sizes[True] < sizes[False]


def test_unwritten_column_keeps_its_placeholder(out):
    from recon.meld import MissingData
    path = os.path.join(out, "p.mld")
    with pytest.raises(MissingData):
        with MeldWriter(path, compression=True) as meld:
            t = meld.add_table("T")
            t.add_signal("x")
            t.add_signal("y")
            meld.finalize()
            t.write("x", [1, 2])
    with MeldReader(path) as meld:
        assert meld.read_table("T").data("x") == [1, 2]
        with pytest.raises(MissingData):
            meld.read_table("T").data("y")


@pytest.mark.parametrize("data", [[], [1.5], [1.5] * 16, [-0.5] * 70000])
@pytest.mark.parametrize("single", [False, True])
def test_shuffle_functions(data, single):
    packed = msgpack.packb(data, use_single_float=single)
    s = shuffle(packed)
    if not data:
        assert s is None
        assert unshuffle(packed) == packed  # n = 0: just the array header
    else:
        assert len(s) == len(packed) and unshuffle(s) == packed


def test_unshuffle_refuses_what_is_not_a_float_column():
    for bad in (msgpack.packb([1, 2, 3]), msgpack.packb({"a": 1.5}), b"",
                msgpack.packb([1.5, 2.5])[:-1]):
        with pytest.raises(UnsupportedFilter):
            unshuffle(bad)
    assert shuffle(msgpack.packb([1.5, 2])) is None


# -- what a reader cannot read --------------------------------------------------------------

def _shuffled_head(comp, f="shuffle"):
    head = {"tabs": {"T": {"vars": ["x"], "toff": {"x": {"b": 0}}}}, "objs": {}}
    if comp is not None:
        head["comp"] = comp
    if f is not None:
        head["tabs"]["T"]["toff"]["x"]["f"] = f
    return head


def test_hand_built_empty_shuffled_column(out):
    path = os.path.join(out, "e.mld")
    craft(path, _shuffled_head("gzip"), [gzip.compress(b"\x90")])
    assert values(path, "x") == []


@pytest.mark.parametrize("comp", ["lzma", "GZIP", 1, 0, 2.5, [], {}])
def test_unknown_codec_refused(out, comp):
    path = os.path.join(out, "u.mld")
    craft(path, _shuffled_head(comp, f=None), [msgpack.packb([1.5, 2.5])])
    with MeldReader(path) as meld:
        # The header (names, metadata) can still be read (7.4)
        assert meld.tables() == ["T"] and meld.read_table("T").signals() == ["x"]
        assert meld.compression is True and meld.codec == comp
        with pytest.raises(UnsupportedCodec, match=repr(comp).replace("[", r"\[")):
            meld.read_table("T").data("x")
    with pytest.raises(UnsupportedCodec):
        dump(path)
    assert main(["dump", path]) == 1
    assert main(["info", path]) == 0


@pytest.mark.parametrize("comp,f", [("gzip", "lz4"), ("gzip", 1), ("gzip", ""),
                                    (None, "shuffle"), (False, "shuffle"), (True, "shuffle")])
def test_unknown_filter_refused(out, comp, f):
    path = os.path.join(out, "f.mld")
    raw = shuffle(msgpack.packb([1.5, 2.5]))
    data = gzip.compress(raw) if comp == "gzip" else raw
    if comp is True:
        import bz2
        data = bz2.compress(raw)
    craft(path, _shuffled_head(comp, f), [data])
    with MeldReader(path) as meld:
        with pytest.raises(UnsupportedFilter):
            meld.read_table("T").data("x")
    assert main(["dump", path]) == 1


def test_nil_filter_is_no_filter(out):
    path = os.path.join(out, "n.mld")
    head = _shuffled_head("gzip", f=None)
    head["tabs"]["T"]["toff"]["x"]["f"] = None
    craft(path, head, [gzip.compress(msgpack.packb([1.5, 2.5]))])
    assert values(path, "x") == [1.5, 2.5]


# -- converters and command line -------------------------------------------------------------

def _wall(path):
    with WallWriter(path) as wall:
        t = wall.add_table("T")
        t.add_signal("x")
        t.add_signal("i")
        wall.finalize()
        for k in range(10):
            t.add_row(k * 0.5, k)


@pytest.mark.parametrize("args,comp,shuffled", [
    ([], False, False),
    (["--compress"], "gzip", True),
    (["--compress", "--no-shuffle"], "gzip", False),
    (["--codec", "gzip"], "gzip", True),
    (["--compress", "--codec", "bzip2"], True, False),
    (["--codec", "bzip2"], True, False),
])
def test_wall2meld_codec_options(out, args, comp, shuffled):
    wall, meld = os.path.join(out, "w.wll"), os.path.join(out, "m.mld")
    _wall(wall)
    assert main(["wall2meld", wall, meld] + args) == 0
    h = header(meld)
    assert h["comp"] == comp
    assert ("f" in h["tabs"]["T"]["toff"]["x"]) == shuffled
    assert "f" not in h["tabs"]["T"]["toff"]["i"]
    assert values(meld, "x") == [k * 0.5 for k in range(10)]


def test_csv2meld_codec_options(out):
    src, meld = os.path.join(out, "a.csv"), os.path.join(out, "m.mld")
    with open(src, "w") as fp:
        fp.write("t,v\n0,1\n1,2\n")
    assert main(["csv2meld", src, meld, "--codec", "bzip2"]) == 0
    assert header(meld)["comp"] is True
    assert main(["csv2meld", src, meld, "--compress"]) == 0
    assert header(meld)["comp"] == "gzip"
    assert header(meld)["tabs"]["csv"]["toff"]["v"]["f"] == "shuffle"
    assert values_of(meld, "csv", "v") == [1.0, 2.0]


def values_of(path, table, name):
    with MeldReader(path) as meld:
        return meld.read_table(table).data(name)
