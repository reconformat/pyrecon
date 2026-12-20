# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""P8: CSV import and export."""
import io
import os

import pytest

from recon import MeldReader, MeldWriter, WallReader, WallWriter, csv2meld, csv2wall, to_csv
from recon.cli import main
from recon.csvio import auto_value, strip_units

CLUTCHES = os.path.join(os.path.dirname(__file__), "CoupledClutches.txt")


def test_jrecon_sample_to_meld_and_wall(out):
    # The tab-separated Dymola export jrecon's CSVTest converts
    meld, wall = os.path.join(out, "c.mld"), os.path.join(out, "c.wll")
    csv2meld(CLUTCHES, meld, header=strip_units, delimiter="\t")
    csv2wall(CLUTCHES, wall, header=strip_units, delimiter="\t", flush_every=7)
    with MeldReader(meld) as m, WallReader(wall) as w:
        assert m.tables() == ["csv"] and w.tables() == ["csv"]
        mt, wt = m.read_table("csv"), w.read_table("csv")
        names = mt.signals()
        assert names[:3] == ["time", "J1.flange_a.phi", "J1.flange_a.tau"]
        assert names == wt.signals()
        assert len(mt.data("time")) == 499 and mt.data("time")[0] == 0.0
        for n in names:
            assert mt.data(n) == wt.data(n)


def test_round_trip_through_csv(out):
    path = os.path.join(out, "x.mld")
    with MeldWriter(path) as meld:
        t = meld.add_table("T")
        t.add_signal("time")
        t.add_signal("x, y")          # needs quoting
        t.add_alias("neg", "time", "inv")
        meld.finalize()
        t.write("time", [0.0, 0.1, 1e-300, -2.5])
        t.write("x, y", [1.0, None, float("inf"), 3.0])
    text = io.StringIO()
    with MeldReader(path) as meld:
        to_csv(meld, text)
    assert text.getvalue().splitlines()[0] == 'time,"x, y",neg'
    back = os.path.join(out, "back.mld")
    csv2meld(io.StringIO(text.getvalue()), back, table="T")
    with MeldReader(path) as a, MeldReader(back) as b:
        ta, tb = a.read_table("T"), b.read_table("T")
        for v in ("time", "x, y", "neg"):
            assert ta.data(v) == tb.data(v)


def test_auto_values_and_wall_export(out):
    src = io.StringIO("n,flag,label,x\n1,true,a,1.5\n2,FALSE,,2\n")
    wall = os.path.join(out, "w.wll")
    csv2wall(src, wall, value=auto_value)
    with WallReader(wall) as w:
        t = w.read_table("csv")
        assert t.data("n") == [1, 2]
        assert t.data("flag") == [True, False]
        assert t.data("label") == ["a", None]
        assert t.data("x") == [1.5, 2]
        text = io.StringIO()
        to_csv(w, text, variables=["x", "flag"])
    assert text.getvalue() == "x,flag\n1.5,true\n2,false\n"


def test_errors(out):
    with pytest.raises(ValueError, match="line 3, column 'b'"):
        csv2meld(io.StringIO("a,b\n1,2\n3,oops\n"), os.path.join(out, "e.mld"))
    with pytest.raises(ValueError, match="line 2 has 1 cells"):
        csv2meld(io.StringIO("a,b\n1\n"), os.path.join(out, "e.mld"))
    with pytest.raises(ValueError, match="both named 'a'"):
        csv2meld(io.StringIO("a [m],a [s]\n1,2\n"), os.path.join(out, "e.mld"), header=strip_units)
    with pytest.raises(ValueError, match="empty"):
        csv2meld(io.StringIO(""), os.path.join(out, "e.mld"))
    path = os.path.join(out, "two.wll")
    with WallWriter(path) as wall:
        wall.add_table("A").add_signal("a")
        wall.add_table("B").add_signal("b")
        wall.finalize()
    with WallReader(path) as w:
        with pytest.raises(ValueError, match="2 tables"):
            to_csv(w, io.StringIO())


def test_strip_units():
    assert strip_units(" J1.a [rad/s2] ") == "J1.a"
    assert strip_units("x") == "x"
    assert strip_units("a[1]") == "a"


def test_cli(out, capsys):
    meld = os.path.join(out, "c.mld")
    assert main(["csv2meld", CLUTCHES, meld, "--delimiter", "\t", "--strip-units",
                 "--table", "run", "--compress"]) == 0
    assert main(["tocsv", meld, "-", "--variables", "time,J1.w"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "time,J1.w" and len(lines) == 500
    csv_path = os.path.join(out, "c.csv")
    assert main(["tocsv", meld, csv_path, "--table", "run"]) == 0
    wall = os.path.join(out, "c.wll")
    assert main(["csv2wall", csv_path, wall, "--auto"]) == 0
    with WallReader(wall) as w, MeldReader(meld) as m:
        assert w.read_table("csv").data("J1.w") == m.read_table("run").data("J1.w")
