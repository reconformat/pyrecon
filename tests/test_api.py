# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""The public API: everything README.md and docs/API.md show."""
import os

import pytest

import recon
from recon import MeldReader, MeldWriter


def test_meld_table_reader_accessors(out):
    path = os.path.join(out, "acc.mld")
    with MeldWriter(path) as meld:
        t = meld.add_table("T")
        t.add_signal("x", metadata={"units": "m"})
        t.add_alias("y", "x", "aff(2,1)")
        meld.finalize()
        t.write("x", [1.0])
    with MeldReader(path) as meld:
        t = meld.read_table("T")
        assert t.variables() == t.signals() == ["x", "y"]
        assert t.vmetadata("x") == {"units": "m"} and t.vmetadata("y") == {}
        assert t.transform_string("y") == "aff(2,1)" and t.transform_string("x") is None
        with pytest.raises(NameError):
            t.transform_string("z")


def test_exports():
    for name in ("WallReader", "WallWriter", "MeldReader", "MeldWriter", "HttpRangeFile",
                 "dump", "csv2wall", "csv2meld", "to_csv", "__version__"):
        assert hasattr(recon, name)
