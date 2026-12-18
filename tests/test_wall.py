from recon.wall import WallWriter, WallReader, FinalizedWall, NotFinalized
import pytest
import os

def write_wall(out, verbose=False):
    wfile = os.path.join(out,"sample.wll")
    with WallWriter(wfile, metadata={"a": "bar"}, verbose=verbose) as wall:
        # Walls can contain tables, here is how we define one
        t = wall.add_table(name="T1", metadata={"model": "Foo"});
        t.add_signal("time", metadata={"units": "s"}, vtype=float)
        t.add_signal("x", vtype=int)
        t.add_signal("y", vtype=str)
        t.add_signal("active")

        # Tables can also have aliases, here is how we define a few
        t.add_alias(alias="a", of="x", transform="aff(-1.0,2.0)", metadata={"ax": "zed"});
        t.add_alias(alias="b", of="y");
        t.add_alias(alias="inactive", of="active", transform="inv");

        # Walls can also have objects.
        obj1 = wall.add_object("obj1", metadata={"xyz": "ABC"});
        obj2 = wall.add_object("obj2");

        # Note, so far we have not specified the values of anything.
        # Once we "define" the wall, we can't change the structure,
        # but we can add rows to tables and fields to objects.
        wall.finalize();

        t.add_row(time=0.0, x=1, y="2.0", active=True)
        wall.flush()  # We can write data out at any time
        t.add_row(time=1.0, x=0, y="3.0", active=False)
        wall.flush()
        t.add_row(2.0, 1, "3.0", True)
        wall.flush()

        # Here we are adding fields to our object
        obj1.add_fields(name="Mike");
        wall.flush();

        # Adding more fields
        obj1.add_fields(nationality="American");
        obj2.add_fields(name="Pete", nationality="UKLander");
        wall.flush();

        # Question, should we be allowed to overwrite fields?
        # If we are really journaling, this should be ok, e.g.,
        obj2.add_fields(nationality="GreatBritisher");
        wall.flush();

def read_wall(out, verbose=False):
    wfile = os.path.join(out,"sample.wll")
    with WallReader(wfile, verbose=verbose) as wall:
        print("Objects:")
        for objname in wall.objects():
            obj = wall.read_object(objname)
            print("  "+objname+" = "+str(obj))
            if objname=="obj1":
                assert obj.metadata == {"xyz": "ABC"}

        print("Tables:")
        for tabname in wall.tables():
            table = wall.read_table(tabname)
            assert table.metadata == {"model": "Foo"}
            print("  "+tabname)

            vs = table.variables() # For coverage

            for signal in table.signals():
                print("    #"+signal+": "+str(table.data(signal)))
                if signal=="time":
                    assert table.var_metadata[signal] == {"units": "s"}
            for alias in table.aliases():
                print("    @"+alias+": "+str(table.data(alias)))
                if alias=="a":
                    assert table.var_metadata[alias] == {"ax": "zed"}

        assert table.signals() == ["time", "x", "y", "active"]
        assert table.data("time") == [0.0, 1.0, 2.0]
        assert table.data("x") == [1, 0, 1]
        assert table.data("y") == ["2.0", "3.0", "3.0"]
        assert table.data("active") == [True, False, True]
        assert table.data("a") == [1.0, 2.0, 1.0]
        assert table.data("b") == ["2.0", "3.0", "3.0"]
        assert table.data("inactive") == [False, True, False]

def testValidFile(out):
    write_wall(out)
    read_wall(out)

def testDuplicate1(out):
    with pytest.raises(KeyError):
        with open(os.path.join(out,"sample_1.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)

            # Walls can contain tables, here is how we define one
            t = wall.add_table(name="T1");
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")
            t = wall.add_table(name="T1");
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")


def testDuplicate2(out):
    with pytest.raises(KeyError):
        with open(os.path.join(out,"sample_2.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)

            # Walls can contain tables, here is how we define one
            t = wall.add_table(name="T1");
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")
            t = wall.add_object(name="T1")


def testDuplicate3(out):
    with pytest.raises(KeyError):
        with open(os.path.join(out,"sample_3.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)

            # Walls can contain tables, here is how we define one
            t = wall.add_object(name="T1")
            t = wall.add_table(name="T1")
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")


def testDuplicate4(out):
    with pytest.raises(KeyError):
        with open(os.path.join(out,"sample_4.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)

            # Walls can contain tables, here is how we define one
            t = wall.add_object(name="T1")
            t = wall.add_object(name="T1")


def testDuplicate5(out):
    with pytest.raises(FinalizedWall):
        with open(os.path.join(out,"sample_5.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)

            # Walls can contain tables, here is how we define one
            t = wall.add_object(name="T1")
            wall.finalize()
            t = wall.add_object(name="T2")


def testDuplicate6(out):
    with pytest.raises(FinalizedWall):
        with open(os.path.join(out,"sample_6.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)

            # Walls can contain tables, here is how we define one
            t = wall.add_table(name="T1");
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")

            wall.finalize()
            t = wall.add_table(name="T2");
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")


def testDuplicate7(out):
    with pytest.raises(KeyError):
        with open(os.path.join(out,"sample_7.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)

            # Walls can contain tables, here is how we define one
            t = wall.add_table(name="T1");
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")

            t.add_alias("time", of="x")
            wall.finalize()


def testEmpty(out):
    with open(os.path.join(out,"sample_8.wll"), "wb+") as fp:
        # Create the wall object with a file-like object to write to
        wall = WallWriter(fp, verbose=True)
        t = wall.add_table(name="T1");
        t.add_signal("time")
        t.add_signal("x")
        t.add_signal("y")
        wall.finalize()

    with open(os.path.join(out,"sample_8.wll"), "rb") as fp:
        wall = WallReader(fp)
        t = wall.read_table("T1")
        assert t.data("x") == []

def testMissingSignal(out):
    with pytest.raises(NameError):
        with open(os.path.join(out,"sample_9.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            t = wall.add_table(name="T1")
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")
            wall.finalize()
            t.add_row(time=0.0, x=1.0, y=2.0)

        with open(os.path.join(out,"sample_9.wll"), "rb") as fp:
            wall = WallReader(fp)
            t = wall.read_table("T1")
            t.data("z")


def testBadArgs(out):
    with pytest.raises(ValueError):
        with open(os.path.join(out,"sample_10.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            t = wall.add_table(name="T1")
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")
            wall.finalize()
            t.add_row(time=0.0, x=1.0, y=2.0)
            t.add_row(0.0, 1.0, 2.0)
            t.add_row(0.0, 1.0, y=2.0)


def testNotFinalRow(out):
    with pytest.raises(NotFinalized):
        with open(os.path.join(out,"sample_11.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            t = wall.add_table(name="T1")
            t.add_signal("time")
            t.add_signal("x")
            t.add_signal("y")
            t.add_row(time=0.0, x=1.0, y=2.0)
            t.add_row(0.0, 1.0, 2.0)
            t.add_row(0.0, 1.0, y=2.0)


def testNotAType(out):
    with pytest.raises(TypeError):
        with open(os.path.join(out,"sample_12.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            t = wall.add_table(name="T1")
            t.add_signal("time", vtype="float")
            t.add_row(time=0.0)


def testTypeMismatch1(out):
    with pytest.raises(TypeError):
        with open(os.path.join(out,"sample_13.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            t = wall.add_table(name="T1")
            t.add_signal("time", vtype=float)
            t.add_row(time=1)


def testTypeMismatch2(out):
    with pytest.raises(TypeError):
        with open(os.path.join(out,"sample_14.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            t = wall.add_table(name="T1")
            t.add_signal("time", vtype=float)
            t.add_row(1)


def testTypeMismatch3(out):
    with pytest.raises(TypeError):
        with open(os.path.join(out,"sample_15.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            t = wall.add_table(name="T1")
            t.add_signal("time", vtype=bool)
            t.add_row(1)


def testNotFinalField(out):
    with pytest.raises(NotFinalized):
        with open(os.path.join(out,"sample_16.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, verbose=True)
            o = wall.add_object(name="O1");
            o.add_fields(x=12.0)


def testMetadata1(out):
    with open(os.path.join(out,"sample_17.wll"), "wb+") as fp:
        # Create the wall object with a file-like object to write to
        wall = WallWriter(fp, metadata={"a": "bar"}, verbose=True)
        t = wall.add_table(name="T1", metadata={"b": "foo"});
        t.add_signal("time", metadata={"units": "s"})
        t.add_signal("x")
        t.add_signal("y")
        wall.finalize()
        t.add_row(time=0.0, x=1.0, y=2.0)

    with open(os.path.join(out,"sample_17.wll"), "rb") as fp:
        wall = WallReader(fp)
        assert wall.metadata == {"a": "bar"}
        t = wall.read_table("T1")
        assert t.metadata == {"b": "foo"}
        assert t.var_metadata["time"] == {"units": "s"}

def testBadTransform1(out):
    with pytest.raises(ValueError):
        with open(os.path.join(out,"sample_18.wll"), "wb+") as fp:
            # Create the wall object with a file-like object to write to
            wall = WallWriter(fp, metadata={"a": "bar"}, verbose=True)
            t = wall.add_table(name="T1", metadata={"b": "foo"});
            t.add_signal("time", metadata={"units": "s"})
            t.add_alias("a", of="time", transform=1.0)
            wall.finalize()
            t.add_row(time=0.0)
