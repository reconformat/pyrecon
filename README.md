# Recon File Format

The goal of the `recon` file format (or more precisely, suite of file
formats) is to provide a compact format for storing (typically
time-series oriented) simulation data in a network friendly way.
Along the way, we've added support for embedding metadata at the file,
table, object and signal level as well.

Obviously compactness is important to keep the size of files down.
Disk space is less an issue these days than it has been in the past.
Nevertheless, one our requirements was to be competitive in terms of
how much disk space is required to store signals.

In trying to develop a network friendly format, we quickly found
ourselves facing two conflicting goals.  On the one hand, we wanted
the ability to stream data from simulations to files.  This meant,
essentially, having a format that was "append friendly".  On the other
hand, we wanted a format where data for an individual signal could be
accomplished with a "single" read (i.e. single request over the
network).  Note, our definition of "single" has some caveats.

We recognized that we could not accomplish this goal with a single
format (at least not without making the implementation extremely
complicated and involving lots of extra writes).  So we opted to
specify two file formats that could easily be converted.

## Installation

Requires Python 3.10 or later. The only required dependency is
[`msgpack`](https://pypi.org/project/msgpack/) 1.1 or later.

```
pip install pyrecon
pip install "pyrecon[numpy]"    # data(..., as_numpy=True)
pip install "pyrecon[dsres]"    # numpy and DyMat, for dsres2meld
```

Files written by the original Python 2 implementation (pyrecon 0.3) can still be read.

## Command line

```
recon info FILE...                 # tables, variables and objects, without reading data
recon dump FILE                    # the whole file as canonical JSON (the conformance-fixture format)
recon tocsv FILE CSV [--table T] [--variables a,b,...]
recon wall2meld [--compress] [--codec gzip|bzip2] [--no-shuffle] [--large] WALL MELD
recon csv2wall [--auto] [--strip-units] [--delimiter D] [--table T] CSV WALL
recon csv2meld [--auto] [--strip-units] [--delimiter D] [--table T] [--compress] [--codec C] [--no-shuffle] [--single] CSV MELD
recon dsres2meld [--no-compress] [--codec C] [--no-shuffle] [--double] [--large] MAT MELD
recon write SCENARIO OUT           # a recon-spec read/write matrix scenario (exit 3 if not supported)
```

`FILE` may be an `http://` or `https://` URL. `CSV` may be `-` for standard input or output.

`--compress` stores every block of the meld gzip-compressed, and float columns shuffled into byte
planes first (`--no-shuffle` turns that off). `--codec bzip2` writes bzip2 instead, for readers
that predate gzip; `--codec` on its own implies `--compress`. `dsres2meld` compresses unless
given `--no-compress`.

## Library

Write a wall while a simulation runs. Declare everything first, then add rows:

```python
from recon import WallWriter

with WallWriter("run.wll", metadata={"model": "Robot"}) as wall:
    table = wall.add_table("T1")
    table.add_signal("time")
    table.add_signal("x", metadata={"units": "m"})
    table.add_alias("minus_x", "x", transform="inv")      # or "aff(scale,offset)"
    status = wall.add_object("status")
    wall.finalize()
    for i in range(10):
        table.add_row(time=0.1 * i, x=float(i))
        wall.flush()                                       # make the rows durable
    status.add_fields(converged=True)
```

Convert it to a meld, then read single variables. A meld URL is read with HTTP Range requests:
one request opens the file, and each column is one more.

```python
from recon import MeldReader
from recon.trans import wall2meld

wall2meld("run.wll", "run.mld")

with MeldReader("run.mld") as meld:          # or "https://example.com/run.mld"
    t = meld.read_table("T1")
    print(t.signals())                       # ['time', 'x', 'minus_x']
    x = t.data("minus_x")                    # [-0.0, -1.0, ...], transform applied
    x = t.data("x", as_numpy=True)           # numpy array (numpy extra)
    print(meld.read_object("status").data)
```

Write a meld directly, one column at a time. `compression=True` gzip-compresses every block and
shuffles columns of floats into byte planes, which usually makes them much smaller;
`compression="bzip2"` writes bzip2, and `shuffle=False` turns the shuffle off. A meld whose
codec or filter pyrecon does not know opens (names and metadata can be read), but reading its
data raises `recon.UnsupportedCodec`.

```python
from recon import MeldWriter

with MeldWriter("out.mld", compression=True) as meld:   # large=True for files of 4 GiB or more
    t = meld.add_table("T1")
    t.add_signal("time")
    t.add_signal("x")
    meld.finalize()
    t.write("time", [0.0, 0.1, 0.2])
    t.write("x", [1.0, 2.0, 3.0])
```

CSV in and out:

```python
from recon import MeldReader, csv2meld, to_csv
from recon.csvio import strip_units

csv2meld("results.txt", "results.mld", delimiter="\t", header=strip_units)
with MeldReader("results.mld") as meld:
    to_csv(meld, "time_and_w.csv", variables=["time", "J1.w"])
```

See [docs/API.md](https://github.com/reconformat/pyrecon/blob/master/docs/API.md) for the full API and [CHANGELOG.md](https://github.com/reconformat/pyrecon/blob/master/CHANGELOG.md) for changes.

### Damaged files

- A wall whose last entry was cut short (a writer that crashed) is read up to that entry. A
  `recon.util.ReconWarning` is issued and `WallReader.truncated` is set.
- An alias whose transform cannot be parsed reads as its base signal's values, with a
  `ReconWarning`.
- A meld variable whose data was never written raises `recon.meld.MissingData`.

## Development

```
pip install -e ".[test,dsres]"
python -m pytest
python ../recon-spec/tools/check.py recon dump      # conformance fixtures, from a recon-spec checkout
```

Releases are published to PyPI by `.github/workflows/release.yml` when a `v*` tag is pushed (see
[docs/RELEASING.md](https://github.com/reconformat/pyrecon/blob/master/docs/RELEASING.md)).

## The "Wall" Format

The wall format is the "append friendly" format.  You can think of the
wall format as a series of "bricks" being laid down.  Each "brick"
represents some data being added to the file.  One of the nice
advantages of this format is that it allows concurrent writing to
multiple tables of data.  So in a simulation where different results
are reported at different intervals, this file format can be used to
append different results to different tables.  In other words, it
supports appending to multiple tables, not just one.

## The "Meld" Format

The meld format is mainly an archival format.  It rearranges the data
so that individual signals can be easily extracted.  This is what
enables data to be extracted with a minimal number of "reads" from the
data source.  The key issue with reads is the case where the data is
being read over a network.

As simulation moves to cloud based systems, it will be come
increasingly cumbersome to move entire files back and forth between
the cloud and the desktop/browser.  Having a format that supports
"pulling" just the information that is required on demand facilitates
utilizing cloud/remote storage solutions which will lead to more
responsive interfaces and better data management practices and
capacity.  The meld format is designed for this use case.

# Specification

The specification for both formats is in [reconformat/recon-spec](https://github.com/reconformat/recon-spec).

# Licence

pyrecon is released under the [MIT licence](LICENSE.md).

- Copyright (c) 2013 Michael M. Tiller: the original formats and implementation.
- Copyright (c) 2026 CAE Tech Limited: the Python 3 port and later work.

Runtime dependencies, all installed from PyPI under their own licences:

| Package | Needed for | Licence |
|---|---|---|
| [msgpack](https://pypi.org/project/msgpack/) | always | Apache-2.0 |
| [numpy](https://pypi.org/project/numpy/) | the `numpy` and `dsres` extras | BSD-3-Clause |
| [DyMat](https://pypi.org/project/DyMat/) and [scipy](https://pypi.org/project/scipy/) | the `dsres` extra (`dsres2meld`) | BSD (DyMat), BSD-3-Clause (scipy) |

pyrecon bundles no third-party code.
