"""
pyrecon: reference implementation of the recon ``wall`` and ``meld`` formats.

The specification is at https://github.com/reconformat/recon-spec.
"""
from importlib.metadata import PackageNotFoundError, version as _version

from .wall import WallReader, WallWriter
from .meld import MeldReader, MeldWriter
from .serial import UnsupportedCodec, UnsupportedFilter
from .dump import dump
from .remote import HttpRangeFile
from .csvio import csv2meld, csv2wall, to_csv

try:
    __version__ = _version("pyrecon")
except PackageNotFoundError:  # running from a source tree
    __version__ = "0.0.0"

__all__ = ["WallReader", "WallWriter", "MeldReader", "MeldWriter", "HttpRangeFile", "dump",
           "csv2wall", "csv2meld", "to_csv", "UnsupportedCodec", "UnsupportedFilter",
           "__version__"]
