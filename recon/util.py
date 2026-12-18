from __future__ import annotations

import os
import re
import struct
import warnings
from typing import IO, Any, Union

#: A file name, a path, or an open binary file object.
FileArg = Union[str, "os.PathLike[str]", IO[bytes]]

def write_len(fp, l):
    """
    A frequently used utility function to write an integer
    to a given stream.
    """
    fp.write(struct.pack('!L', l))

def conv_len(bytes):
    """
    This takes some bytes and converts them to an integer following
    the same conventions used by the other routines in this file.
    """
    up = struct.unpack('!L', bytes)
    return up[0]

def read_len(fp, ignoreEOF=False, verbose=False):
    """
    This reads a length from the stream.  If the ignoreEOF flag
    is set, a failure to read the length simple results in
    a None being returned (vs. an exception being thrown)
    """
    lbytes = fp.read(4)
    #if verbose:
    #    print("Raw length bytes: "+str(repr(lbytes)))
    if len(lbytes)!=4:
        if ignoreEOF:
            return None
        else: # pragma no cover
            raise IOError("Failed to read length data")
    up = struct.unpack('!L', lbytes)
    return up[0]

# Transforms (CLARIFICATIONS.md section 8)

T_INV = "inv"
T_AFF = "aff"

_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_AFFINE = re.compile(r"aff\((" + _NUMBER + r"),(" + _NUMBER + r")\)")


class ReconWarning(UserWarning):
    """
    A problem in a file that a reader works around rather than failing
    on: a truncated wall, an undecodable entry, an invalid transform.
    """


_NUMBERS = {int, float}  # exact types: bool is not a number here (8.2.3)


class InvTransform:
    """inv: logical not for booleans, negation for numbers (8.2)."""
    @staticmethod
    def _one(x):
        # bool is a subclass of int, so it must be checked first
        if isinstance(x, bool):
            return not x
        if isinstance(x, (int, float)):
            return -x
        return x

    def apply(self, data):
        # Columns of plain numbers (the usual case) in one comprehension;
        # a per-value type check would cost several times more.
        if set(map(type, data)) <= _NUMBERS:
            return [-x for x in data]
        one = self._one
        return [one(x) for x in data]


class AffineTransform:
    """aff(s,o): x*s + o in double precision; a float even for ints (8.2)."""
    def __init__(self, scale: float, offset: float):
        self.scale = scale
        self.offset = offset

    def _one(self, x):
        if isinstance(x, (int, float)) and not isinstance(x, bool):
            return float(x)*self.scale+self.offset
        return x

    def apply(self, data):
        s, o = self.scale, self.offset
        types = set(map(type, data))
        if types <= {float}:
            return [x*s+o for x in data]
        if types <= _NUMBERS:
            return [float(x)*s+o for x in data]
        one = self._one
        return [one(x) for x in data]


Transform = Union[InvTransform, AffineTransform]


def parse_transform(t: object) -> Transform | None:
    """
    Parse a transform string. Returns None for no transform (absent or
    empty, 8.1.4) and raises ValueError for anything outside the grammar
    of 8.1.
    """
    if t is None:
        return None
    if isinstance(t, bytes):
        t = t.decode("utf-8", "replace")
    if not isinstance(t, str):
        raise ValueError("Transform %r is not a string" % (t,))
    trans = t.replace(" ", "")
    if trans == "":
        return None
    if trans == T_INV:
        return InvTransform()
    m = _AFFINE.fullmatch(trans)
    if m:
        return AffineTransform(float(m.group(1)), float(m.group(2)))
    raise ValueError("Transform %r could not be parsed" % (t,))


def reader_transform(t: object, name: str) -> Transform | None:
    """
    For readers: parse a transform, but on an invalid one warn and
    return None, so the base values are returned untransformed (8.3).
    """
    try:
        return parse_transform(t)
    except ValueError as e:
        warnings.warn("%s; returning %s untransformed" % (e, name), ReconWarning,
                      stacklevel=3)
        return None


def to_numpy(values: list) -> Any:
    """Convert a column to a numpy array (needs the numpy extra)."""
    try:
        import numpy
    except ImportError as e:  # pragma: no cover
        raise ImportError("as_numpy=True needs numpy (pip install 'pyrecon[numpy]')") from e
    return numpy.asarray(values)


def as_map(value: Any) -> dict:
    """Absent, nil and {} are the same for optional maps (3.3)."""
    return {} if value is None else value
