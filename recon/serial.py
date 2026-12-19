"""
Encoding of meld blocks: msgpack, then optionally the shuffle filter and a codec
(CLARIFICATIONS.md section 7).

A codec is named here by ``"gzip"`` or ``"bzip2"`` (None for none). In a meld header, gzip is
``comp: "gzip"`` and bzip2 is ``comp: true`` (7.1).
"""
from __future__ import annotations

import bz2
import gzip
import struct
from typing import Any

import msgpack

GZIP = "gzip"
BZIP2 = "bzip2"
CODECS = (GZIP, BZIP2)
SHUFFLE = "shuffle"

# zlib's usual default: level 9 costs much more time for little gain on numeric data.
GZIP_LEVEL = 6


class UnsupportedCodec(Exception):
    """
    A meld's blocks are stored with a codec this reader cannot decompress (7.4, 7.5). The
    header (names, metadata) can still be read; the data cannot.
    """


class UnsupportedFilter(UnsupportedCodec):
    """A meld variable carries a filter this reader cannot undo (7.7)."""


def compress(data, codec=BZIP2):
    """
    Compress one block: a complete, independent bzip2 stream or gzip member (7.1).
    """
    if codec == GZIP:
        # mtime=0, so the same data always gives the same bytes
        return gzip.compress(data, compresslevel=GZIP_LEVEL, mtime=0)
    if codec == BZIP2:
        return bz2.compress(data)
    raise ValueError("Unknown codec %r (use %r or %r)" % (codec, GZIP, BZIP2))


def decompress(data, codec=BZIP2):
    """
    Decompress one block (see compress).
    """
    if codec == GZIP:
        return gzip.decompress(data)
    if codec == BZIP2:
        return bz2.decompress(data)
    raise UnsupportedCodec("Unknown codec %r" % (codec,))


def comp_codec(comp: Any) -> str | None:
    """
    The codec a meld header's comp value names: None (absent, false or nil), "bzip2" (true) or
    "gzip". Any other value is a codec no reader knows: UnsupportedCodec (7.5).
    """
    if comp is None or comp is False:
        return None
    if comp is True:
        return BZIP2
    if comp == GZIP:
        return GZIP
    raise UnsupportedCodec("The meld's blocks use the codec %r, which this reader cannot "
                           "decompress (CLARIFICATIONS.md 7.5)" % (comp,))


def header_comp(codec: str | None) -> Any:
    """The comp value a meld header stores for a codec (the inverse of comp_codec)."""
    return {None: False, BZIP2: True, GZIP: GZIP}[codec]


def _array_head(data) -> tuple[int, int]:
    """The length n of the msgpack array data starts with, and the size of its header."""
    first = data[0] if data else None
    if first is not None and 0x90 <= first <= 0x9F:
        return first & 0x0F, 1
    if first == 0xDC and len(data) >= 3:
        return struct.unpack(">H", data[1:3])[0], 3
    if first == 0xDD and len(data) >= 5:
        return struct.unpack(">I", data[1:5])[0], 5
    raise UnsupportedFilter("A shuffled block is not an array (CLARIFICATIONS.md 7.7)")


def _record_size(data, n: int, head: int) -> int:
    """
    The size of each record (5 or 9) if data, an array of n values after a head-byte array
    header, holds only float 32 or only float 64 values in their records' byte order; else 0.
    """
    if n == 0:
        return 0
    size, rest = divmod(len(data) - head, n)
    return size if rest == 0 and size in (5, 9) else 0


def shuffle(data):
    """
    Split a packed column of n float 32 or n float 64 values into byte planes (7.7): the array
    header, then the first byte of every record, the second byte of every record, and so on.
    Returns None if the column is not such a column (or is empty), so it is stored unfiltered.
    """
    n, head = _array_head(data)
    size = _record_size(data, n, head)
    if size == 0:
        return None
    records = data[head:]
    if records[::size] != (b"\xca" if size == 5 else b"\xcb") * n:
        return None  # not every value is a float of the same width
    return data[:head] + b"".join(records[p::size] for p in range(size))


def unshuffle(data):
    """
    Put the records of a shuffled column back together (7.7, the inverse of shuffle).
    """
    n, head = _array_head(data)
    if n == 0 and len(data) == head:
        return data
    size = _record_size(data, n, head)
    planes = data[head:]
    if size == 0 or planes[:n] != (b"\xca" if size == 5 else b"\xcb") * n:
        raise UnsupportedFilter("A shuffled block is not a column of floats of one width "
                                "(CLARIFICATIONS.md 7.7)")
    out = bytearray(len(data))
    out[:head] = data[:head]
    for p in range(size):
        out[head + p::size] = planes[p * n:(p + 1) * n]
    return bytes(out)


class MsgPackSerializer(object):
    def __init__(self, compress=False, single=False):
        """
        compress is the codec of the blocks: False or None for none, True or "bzip2" for
        bzip2, "gzip" for gzip. single=True packs floats as float 32.
        """
        if compress is True:
            compress = BZIP2
        self.codec = compress or None
        self.compress = self.codec is not None
        self.single = single

    def pack(self, x):
        """Pack a value as msgpack, uncompressed."""
        return msgpack.packb(x, use_single_float=self.single)

    def seal(self, data):
        """Compress packed (and possibly shuffled) data with this serializer's codec."""
        return compress(data, self.codec) if self.codec else data

    def encode_obj(self, x, verbose=False, uncomp=False):
        """
        Encode an object (uncomp=True means suppress compression)
        """
        try:
            data = self.pack(x)
        except Exception as e: # pragma: no cover
            print("Exception thrown while trying to pack '"+str(x)+"'")
            if type(x)==list:
                print("  List contains: "+str(type(x[0])))
            raise e
        return data if uncomp else self.seal(data)

    def encode_vec(self, x, verbose=False, uncomp=False):
        """
        Encode a vector (uncomp=True means suppress compression)
        """
        return self.encode_obj(x, verbose=verbose, uncomp=uncomp)

    def unpack(self, data):
        """Unpack msgpack bytes."""
        # Files written by the Python 2 implementation encode strings
        # with the legacy msgpack "raw" type, which decodes as str here.
        # Map keys are not restricted to strings by the format.  Invalid
        # UTF-8 in old files must not stop them opening (2.1.4).
        return msgpack.unpackb(data, raw=False, strict_map_key=False,
                               unicode_errors="replace")

    def decode_obj(self, fp, length, verbose=False, uncomp=False, filter=None):
        """
        Decode an object (uncomp=True means suppress decompression). filter is a variable's
        filter (7.7): None or "shuffle".
        """
        data = fp.read(length)
        if self.codec and not uncomp:
            data = decompress(data, self.codec)
        if filter is not None:
            if filter != SHUFFLE:
                raise UnsupportedFilter("Unknown filter %r (CLARIFICATIONS.md 7.7)" % (filter,))
            data = unshuffle(data)
        return self.unpack(data)

    def decode_vec(self, fp, length, verbose=False, uncomp=False, filter=None):
        """
        Decode a vector (uncomp=True means suppress decompression)
        """
        return self.decode_obj(fp, length=length, verbose=verbose, uncomp=uncomp,
                               filter=filter)
