from recon.trans import wall2meld, dsres2meld

from recon.wall import WallReader, WallWriter
from recon.meld import MeldReader, MeldWriter

from test_wall import write_wall

import pytest
import os

DATA = os.path.dirname(__file__)

def testWall2Meld(out):
    write_wall(out, verbose=True);

    wfile = os.path.join(out,"sample.wll")
    mfile =  os.path.join(out,"sample.mld")
    wall2meld(wfile, mfile)

    with open(os.path.join(out,"sample.mld"), "rb") as fp:
        meld = MeldReader(fp, verbose=True)

        print("Objects:")
        for objname in meld.objects():
            obj = meld.read_object(objname)
            print("  "+objname+" = "+str(obj))

        print("Tables:")
        for tabname in meld.tables():
            table = meld.read_table(tabname)
            print("  "+tabname)
            for signal in table.signals():
                print("    #"+signal+": "+str(table.data(signal)))

        print("table.metadata = "+str(table.metadata))
        print("table.var_metadata = "+str(table.var_metadata))

        assert meld.metadata == {"a": "bar"}
        assert table.signals() == ["time", "x", "y", "active", "a", "b", "inactive"]
        assert table.data("time") == [0.0, 1.0, 2.0]
        assert table.metadata == {"model": "Foo"}
        assert table.var_metadata["time"] == {"units": "s"}
        assert table.data("x") == [1.0, 0.0, 1.0]
        assert table.data("y") == ["2.0", "3.0", "3.0"]
        assert table.data("a") == [1.0, 2.0, 1.0]
        assert table.data("b") == ["2.0", "3.0", "3.0"]

def _check_dsres_meld(path, compressed):
    with MeldReader(path) as meld:
        assert meld.compression == compressed
        assert meld.tables()
        for tabname in meld.tables():
            table = meld.read_table(tabname)
            lengths = {len(table.data(v)) for v in table.signals()[:20]}
            assert len(lengths) == 1


@pytest.mark.parametrize("source", ["dsres.mat", "fullRobot.mat"])
@pytest.mark.parametrize("compression", [False, True, "bzip2"])
def testDsres2Meld(out, source, compression):
    pytest.importorskip("DyMat")
    mfile = os.path.join(out, "dsres.mld")
    with open(mfile, "wb") as fp:
        dsres2meld(os.path.join(DATA, source), fp, compression=compression)
    _check_dsres_meld(mfile, bool(compression))
    with MeldReader(mfile) as meld:
        assert meld.codec == {False: None, True: "gzip", "bzip2": "bzip2"}[compression]


def testDsres2MeldDefaultsToGzipShuffled(out):
    pytest.importorskip("DyMat")
    mfile = os.path.join(out, "dsres.mld")
    dsres2meld(os.path.join(DATA, "dsres.mat"), mfile)
    with MeldReader(mfile) as meld:
        assert meld.header["comp"] == "gzip"
        toff = meld.header["tabs"]["T2"]["toff"]
        assert any(e.get("f") == "shuffle" for e in toff.values())
    _check_dsres_meld(mfile, True)
