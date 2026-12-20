# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`pyrecon` is the **reference implementation** of the recon file formats (`wall` and `meld`) for
storing simulation results in network-friendly, msgpack-based files. The format specification
lives in `../recon-spec` (github.com/reconformat/recon-spec): `SPEC.md` plus the normative
`CLARIFICATIONS.md`. Sibling implementations live in `../jrecon` (Java) and `../crecon` (C); all
must stay byte-compatible with the spec.

## State of the code (read before changing anything)

- Python 3.10+, `msgpack>=1.1`. Ported from Python 2 (P1); it still reads files written by the
  Python 2 version (their strings use the legacy msgpack `raw` type, decoded with `raw=False`).
- Packaged with `pyproject.toml` (hatchling); extras `numpy`, `dsres` (numpy + DyMat), `test`.
  The `recon` console command (`recon/cli.py`) replaced the old `scripts/`.
- Tests are pytest (`tests/test_*.py`); each test writes into its own `tmp_path` via the `out`
  fixture in `tests/conftest.py`. The dsres tests skip without DyMat. CI
  (`.github/workflows/ci.yml`) runs Python 3.10-3.14 on Linux and Windows (no macOS: free-plan runners never start), plus a run
  without optional dependencies and an sdist/wheel build.
- `recon/trans.py::dsres2meld` needs `numpy` and `DyMat` (Dymola `.mat` reader). DyMat imports
  scipy without declaring it, so the `dsres` extra lists scipy; CI checks `import DyMat` so the
  dsres tests can't skip silently.
- Releases: `.github/workflows/release.yml` on a `v*` tag (tag must equal `pyproject.toml`'s
  version) builds, tests the installed wheel, publishes to PyPI by trusted publishing (environment
  `pypi`) and creates a GitHub release from the `CHANGELOG.md` section. Steps and the one-time PyPI
  setup are in `docs/RELEASING.md`. User docs: `README.md` (usage) and `docs/API.md`; keep them in
  step with the code (`tests/test_api.py`). The PyPI project `pyrecon` (0.3.0) is this project's
  Python 2 release.
  The one-time setup, not done yet: an owner of `pyrecon` on PyPI adds the trusted publisher
  `reconformat/pyrecon`, workflow `release.yml`, environment `pypi`. After that, `git tag v0.4.0`
  and pushing it releases 0.4.0. `CHANGELOG.md` headings are `## X.Y.Z` with no date, because
  release.yml takes the notes from the exact heading.
- Licence: MIT. LICENSE.md lists "Copyright (c) 2013 Michael M. Tiller" (keep it exactly as it is)
  and "Copyright (c) 2026 CAE Tech Limited". New source files start with
  `# SPDX-License-Identifier: MIT` and `# Copyright (c) 2026 CAE Tech Limited`. Files ported from
  the 2013 code (wall, meld, trans, util, serial, and tests test_wall, test_meld, test_trans) have
  no header and are covered by LICENSE.md.
- `benchmarks/read.py FILE` times reading every variable of a wall or meld.

## Commands

```
pip install -e ".[test,dsres]"
python -m pytest                                   # all tests
python -m pytest --cov                             # with coverage
python -m pytest tests/test_meld.py -k testCompressedValidMeld1
```

`recon info|dump|tocsv|wall2meld|csv2wall|csv2meld|dsres2meld` is the CLI. `recon dump` prints the canonical JSON
(`recon/dump.py`) that recon-spec's conformance fixtures use for `expected.json`.

## Architecture

- `recon/wall.py` - `WallWriter`/`WallReader`. Write-optimised journal: 14-byte ID
  `recon:wall:v01`, 4-byte big-endian header length, msgpack header (`fmeta`, `tabs`, `objs`),
  then length-prefixed entries, each a one-key map: `{table: [row values]}` or
  `{object: {field: value}}`. Writers buffer rows/fields until `flush()`. Structure (tables,
  signals, aliases, objects, all metadata) must be declared before `finalize()`.
  `WallReader` rescans every entry from the start of the file for each `data()`/`read_object()` call.
- `recon/meld.py` - `MeldWriter`/`MeldReader`. Read-optimised: header has per-variable
  `toff: {var: {i, l, t?}}` offsets so one column = one ranged read. `finalize()` writes the header
  with placeholder offsets; each `write()` appends a column/object and patches the in-memory
  header; `close()` rewrites the header in place (it must not grow - see "Header Size" in the spec).
  `comp: true` means every block after the header is an independent bzip2 stream, `comp: "gzip"`
  an independent gzip member; any other `comp` makes the data unreadable (`UnsupportedCodec`) but
  the header readable. With gzip, `MeldWriter` shuffles all-float columns into byte planes
  (`"f": "shuffle"` in `toff`, 7.7): `finalize()` reserves `f` on every variable and `write()`
  drops it from columns that were not shuffled, so the header only shrinks.
  `recon/serial.py` holds the codecs, `shuffle`/`unshuffle` (pure Python, slice assignment).
  Aliases share the base signal's `i`/`l` and carry a transform string.
- `recon/util.py` - length framing and transforms (`inv`, `aff(s,o)` = `x*s + o`).
- `recon/serial.py` - serializer classes; `MsgPackSerializer` is the one used.
- `recon/trans.py` - `wall2meld` and `dsres2meld` converters.
- `recon/remote.py` - `HttpRangeFile`: seekable read-only file over HTTP Range requests (stdlib
  urllib, or any `session` with `get(url, headers=)` such as httpx/requests). The first read
  prefetches 64 KiB (usually the whole meld header); later reads fetch exactly the bytes asked for;
  a server that ignores Range (200) is handled by keeping the body. `open_input` makes readers,
  `dump` and the CLI accept `http(s)://` URLs; a wall URL is downloaded whole.
  `tests/test_remote.py` runs an in-process Range server and counts requests.
- `recon/csvio.py` - `csv2wall` (streams rows), `csv2meld` (reads all, writes columns) and
  `to_csv` (one table of an open wall or meld; aliases transformed). Table name `csv` and
  float cells by default, as in jrecon; `auto_value` keeps int/bool/text, empty cells are nil,
  `strip_units` drops a trailing `[unit]`. Floats are written with `repr`, so CSV round trips
  exactly. `tests/CoupledClutches.txt` is jrecon's tab-separated CSV sample.

## Format behaviour (follows ../recon-spec/CLARIFICATIONS.md)

- Writers omit nil and empty optional maps (`fmeta`, `tmeta`, `vmeta`, `als`, `ometa`) and an
  empty transform; meld headers always carry `comp`. Readers treat absent, nil and `{}` alike,
  ignore unknown keys. `MeldWriter(compression=True)` writes gzip (`"bzip2"` selectable).
- `MeldWriter` stores float 64 unless `single=True` (data only; the header is always full
  precision). `dsres2meld` defaults to `single=True`.
- Transforms: `util.parse_transform` follows the 8.1 grammar exactly and raises ValueError on
  anything else (writers refuse); readers go through `util.reader_transform`, which warns
  (`ReconWarning`) and returns the base values untransformed (8.3).
- `WallReader` stops at a truncated or undecodable entry with a `ReconWarning` and sets
  `truncated` (section 9). It reads all entries in one pass on the first data request and keeps
  them (each table transposed into columns on first use), so memory is about the decoded data's size (raw bytes are read entry by entry);
  `wall2meld` drops each table after writing it. `data(..., as_numpy=True)` on both readers.
- Transforms check a column's set of types once and use a plain comprehension for numbers;
  booleans and other values take the per-value path.
- Meld offset placeholders are strings: 4 characters (5 bytes, offsets below 4 GiB) or, with
  `MeldWriter(large=True)`, 8 characters (9 bytes, uint64). Without `large`, a write that would
  start beyond 4 GiB raises ValueError before writing. `wall2meld`/`dsres2meld` set `large`
  automatically for sources of 2 GiB or more (`trans.LARGE_SOURCE`). The space a rewritten header
  no longer uses is zeroed; a placeholder still present raises `MissingData` on read (6.4).
  `tests/test_large.py` exercises >4 GiB offsets with a sparse in-memory file.
- Conformance: `python ../recon-spec/tools/check.py recon dump` must pass every fixture.
- `tests/fullRobot.mld` was written by the Python 2 implementation, whose `dsres2meld` gave some
  aliases the wrong sign (273 of 5901 variables); the current converter is verified against DyMat
  in `tests/test_p4.py`. It is a cross-implementation fixture: do not regenerate it.

The work plan for modernising all implementations is in `../PLAN.md`.
