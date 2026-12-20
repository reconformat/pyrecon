# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
import json
import os

import pytest

from recon import dump
from recon.cli import main
from recon.dump import detect_format
from test_wall import write_wall

DATA = os.path.dirname(__file__)


def test_dump_wall(out, capsys):
    write_wall(out)
    path = os.path.join(out, "sample.wll")
    assert main(["dump", path]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == dump(path)
    assert data["format"] == "wall"
    assert data["metadata"] == {"a": "bar"}
    t1 = data["tables"]["T1"]
    assert t1["metadata"] == {"model": "Foo"}
    assert t1["variables"]["a"] == {"metadata": {"ax": "zed"}, "values": [1.0, 2.0, 1.0]}
    assert t1["variables"]["inactive"]["values"] == [False, True, False]
    assert data["objects"]["obj2"]["fields"] == {"name": "Pete", "nationality": "GreatBritisher"}
    assert data["objects"]["obj2"]["metadata"] == {}


@pytest.mark.parametrize("compress", [False, True])
def test_wall2meld_round_trip(out, compress):
    write_wall(out)
    wall = os.path.join(out, "sample.wll")
    meld = os.path.join(out, "sample.mld")
    args = ["wall2meld", wall, meld] + (["--compress"] if compress else [])
    assert main(args) == 0
    assert detect_format(meld) == "meld"
    w, m = dump(wall), dump(meld)
    assert m["format"] == "meld"
    for d in (w, m):
        del d["format"]
    # wall2meld keeps values, metadata and objects; it does not keep which
    # variables were aliases, which the canonical form does not record either.
    assert m == w


def test_info(out, capsys):
    write_wall(out)
    assert main(["info", os.path.join(out, "sample.wll"), os.path.join(DATA, "fullRobot.mld")]) == 0
    text = capsys.readouterr().out
    assert "table T1: 4 signals, 3 aliases" in text
    assert "a = aff(-1.0,2.0)(x)" in text
    assert "table T1: 2766 variables" in text


def test_legacy_python2_meld():
    """fullRobot.mld was written by the Python 2 implementation (legacy raw strings)."""
    with open(os.path.join(DATA, "fullRobot.mld"), "rb") as fp:
        from recon.meld import MeldReader
        meld = MeldReader(fp)
        assert sorted(meld.tables()) == ["T1", "T2"]
        t2 = meld.read_table("T2")
        assert len(t2.signals()) == 3135
        time = t2.data("Time")
        assert len(time) == 557 and time[0] == 0.0


def test_not_a_recon_file(out):
    path = os.path.join(out, "x.bin")
    with open(path, "wb") as fp:
        fp.write(b"hello world, not recon")
    with pytest.raises(IOError):
        detect_format(path)


SCENARIO = {
    "metadata": {"title": "s"},
    "tables": [{
        "name": "T",
        "metadata": {"solver": "x"},
        "signals": [{"name": "time", "type": "float64", "metadata": {"units": "s"}},
                    {"name": "n", "type": "int"},
                    {"name": "b", "type": "bool"},
                    {"name": "s", "type": "string"}],
        "aliases": [{"name": "m", "of": "n", "transform": "inv", "metadata": {}}],
        "rows": [[0.0, 1, True, "a"], [0.5, 2**63 + 1, False, "é"]],
    }],
    "objects": [{"name": "O", "metadata": {}, "fields": [{"a": 1}, {"a": 2, "b": "x"}]}],
}


@pytest.mark.parametrize("ext", ["wll", "mld"])
def test_write_scenario(out, capsys, ext):
    import msgpack
    spath = os.path.join(out, "s.msgpack")
    with open(spath, "wb") as f:
        f.write(msgpack.packb(SCENARIO))
    path = os.path.join(out, "s." + ext)
    assert main(["write", spath, path]) == 0
    data = dump(path)
    assert data["metadata"] == {"title": "s"}
    t = data["tables"]["T"]
    assert t["metadata"] == {"solver": "x"}
    assert t["variables"]["time"] == {"metadata": {"units": "s"}, "values": [0.0, 0.5]}
    assert t["variables"]["n"]["values"] == [1, 2**63 + 1]
    assert t["variables"]["b"]["values"] == [True, False]
    assert t["variables"]["s"]["values"] == ["a", "é"]
    assert data["objects"]["O"]["fields"] == {"a": 2, "b": "x"}


def test_write_unsupported(out, capsys):
    import msgpack
    s = {"tables": [{"name": "T", "signals": [{"name": "x", "type": "float32"}], "rows": [[1.5]]}]}
    spath = os.path.join(out, "s.msgpack")
    with open(spath, "wb") as f:
        f.write(msgpack.packb(s))
    assert main(["write", spath, os.path.join(out, "s.wll")]) == 3
    assert "float 32" in capsys.readouterr().err
    assert main(["write", spath, os.path.join(out, "s.mld")]) == 0
    assert dump(os.path.join(out, "s.mld"))["tables"]["T"]["variables"]["x"]["values"] == [1.5]
