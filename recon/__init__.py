"""
pyrecon: reference implementation of the recon ``wall`` and ``meld`` formats.

The specification is at https://github.com/reconformat/recon-spec.
"""
from importlib.metadata import PackageNotFoundError, version as _version

from .wall import WallReader, WallWriter
from .meld import MeldReader, MeldWriter
from .dump import dump
from .remote import HttpRangeFile

try:
    __version__ = _version("pyrecon")
except PackageNotFoundError:  # running from a source tree
    __version__ = "0.0.0"

__all__ = ["WallReader", "WallWriter", "MeldReader", "MeldWriter", "HttpRangeFile", "dump",
           "__version__"]
