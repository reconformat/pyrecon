# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""P6: melds with offsets beyond 4 GiB, using a sparse in-memory file."""
import io
import os
import struct

import msgpack
import pytest

from recon import MeldReader, MeldWriter
from recon.meld import MissingData
from recon.trans import wall2meld
from test_wall import write_wall

GIB4 = 2**32


class SparseFile(io.RawIOBase):
    """A seekable binary file that stores only the bytes written to it."""

    def __init__(self):
        self.segments = {}  # start -> bytes
        self.pos = 0
        self.size = 0

    def readable(self):
        return True

    def writable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, pos, whence=io.SEEK_SET):
        self.pos = {io.SEEK_SET: pos, io.SEEK_CUR: self.pos + pos,
                    io.SEEK_END: self.size + pos}[whence]
        return self.pos

    def write(self, b):
        b = bytes(b)
        for start, data in list(self.segments.items()):
            if start < self.pos + len(b) and self.pos < start + len(data):
                # Overwrite in place within an existing segment (header rewrites)
                assert start <= self.pos and self.pos + len(b) <= start + len(data)
                off = self.pos - start
                self.segments[start] = data[:off] + b + data[off + len(b):]
                break
        else:
            if self.pos in self.segments or not any(
                    s + len(d) == self.pos for s, d in self.segments.items()):
                self.segments[self.pos] = b
            else:
                start = next(s for s, d in self.segments.items() if s + len(d) == self.pos)
                self.segments[start] += b
        self.pos += len(b)
        self.size = max(self.size, self.pos)
        return len(b)

    def read(self, n=-1):
        if n < 0:
            n = self.size - self.pos
        n = max(0, min(n, self.size - self.pos))
        out = bytearray(n)
        for start, data in self.segments.items():
            lo, hi = max(start, self.pos), min(start + len(data), self.pos + n)
            if lo < hi:
                out[lo - self.pos:hi - self.pos] = data[lo - start:hi - start]
        self.pos += n
        return bytes(out)


def header_of(fp):
    fp.seek(0)
    lead = fp.read(18)
    (n,) = struct.unpack(">I", lead[14:])
    return msgpack.unpackb(fp.read(n), raw=False), n


def write_beyond_4gib(fp, large):
    meld = MeldWriter(fp, large=large)
    t = meld.add_table("T")
    t.add_signal("time")
    t.add_signal("x")
    t.add_alias("neg_x", "x", "inv")
    o = meld.add_object("o", metadata={"m": 1})
    meld.finalize()
    t.write("time", [0.0, 1.0])
    fp.seek(GIB4 + 1000)  # as if 4 GiB of other data had been written
    t.write("x", [2.0, 3.0])
    o.write(k="v")
    meld.close()


def test_large_meld_round_trip():
    fp = SparseFile()
    write_beyond_4gib(fp, large=True)
    header, n = header_of(fp)
    assert header["tabs"]["T"]["toff"]["x"]["i"] == GIB4 + 1000
    assert header["objs"]["o"]["i"] > GIB4
    fp.seek(0)
    meld = MeldReader(fp)
    t = meld.read_table("T")
    assert t.data("time") == [0.0, 1.0]
    assert t.data("x") == [2.0, 3.0]
    assert t.data("neg_x") == [-2.0, -3.0]
    assert meld.read_object("o").data == {"k": "v"}
    assert meld.read_object("o").metadata == {"m": 1}


def test_large_reservation_is_9_bytes_per_offset():
    small, large = io.BytesIO(), io.BytesIO()
    for fp, flag in ((small, False), (large, True)):
        meld = MeldWriter(fp, large=flag)
        t = meld.add_table("T")
        t.add_signal("a")
        meld.finalize()
    # Two offsets (i and l) for one variable: 4 extra bytes each
    assert len(large.getvalue()) - len(small.getvalue()) == 8


def test_small_meld_refuses_data_beyond_4gib():
    fp = SparseFile()
    meld = MeldWriter(fp)
    t = meld.add_table("T")
    t.add_signal("x")
    meld.finalize()
    size = fp.size
    fp.seek(GIB4 + 1000)
    with pytest.raises(ValueError, match="large=True"):
        t.write("x", [1.0])
    assert fp.size == size  # it refused before writing anything


def test_unwritten_large_placeholder_is_missing_data():
    fp = io.BytesIO()
    meld = MeldWriter(fp, large=True)
    t = meld.add_table("T")
    t.add_signal("a")
    meld.finalize()
    meld._write_header()  # as an interrupted writer leaves it
    fp.seek(0)
    r = MeldReader(fp)
    with pytest.raises(MissingData):
        r.read_table("T").data("a")


def test_converters_choose_large_from_source_size(out, monkeypatch):
    import recon.trans as trans
    write_wall(out)
    wall = os.path.join(out, "sample.wll")
    sizes = {}
    for threshold, name in ((1, "big.mld"), (2**31, "small.mld")):
        monkeypatch.setattr(trans, "LARGE_SOURCE", threshold)
        wall2meld(wall, os.path.join(out, name))
        sizes[name] = os.path.getsize(os.path.join(out, name))
    assert sizes["big.mld"] > sizes["small.mld"]
    with MeldReader(os.path.join(out, "big.mld")) as m:
        assert m.read_table("T1").data("time") == [0.0, 1.0, 2.0]
