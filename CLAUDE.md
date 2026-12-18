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
- Tests are still nose-style (`@raises`, `assert_equals`) via the `tests/nose_compat.py` shim and
  run under pytest; idiomatic pytest + CI is P3. They write into `test_output/`, which must exist,
  and some tests read files other tests wrote, so run whole files, not single tests in isolation.
- `recon/trans.py::dsres2meld` needs `numpy` and `DyMat` (Dymola `.mat` reader).

## Commands

```
pip install -e ".[test,dsres]"
mkdir -p test_output
python -m pytest -o python_files="Test*.py" tests                     # all tests
python -m pytest -o python_files="Test*.py" tests/TestMeld.py         # one file
python -m pytest -o python_files="Test*.py" tests/TestMeld.py -k testCompressedValidMeld1
```

`recon info|dump|wall2meld|dsres2meld` is the CLI. `recon dump` prints the canonical JSON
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
  `comp: true` means every block after the header is independently bz2-compressed.
  Aliases share the base signal's `i`/`l` and carry a transform string.
- `recon/util.py` - length framing and transforms (`inv`, `aff(s,o)` = `x*s + o`).
- `recon/serial.py` - serializer classes; `MsgPackSerializer` is the one used.
- `recon/trans.py` - `wall2meld` and `dsres2meld` converters.

## Format gotchas

- Spec rule: optional keys are **omitted**, never written as `nil` - but this code writes `None`
  metadata as nil in places. Readers in all implementations should tolerate both.
- `MeldWriter` hardcodes `single=True`, so every float in a Python-written meld is **float32**
  regardless of the `single` argument.
- Meld offset placeholders are a 4-character string (packs to 5 bytes, like a uint32) replaced by
  an integer later; offsets are effectively limited to uint32 (4 GiB files).
- `dsres2meld` gets alias signs wrong when the base signal is itself negated in the `.mat` file
  (it compares the alias sign with the column, not with the base signal). Which variables are hit
  depends on iteration order, so the committed `tests/fullRobot.mld` (Python 2) and a Python 3
  rerun are wrong for different variables. Tracked in P4.
- Test fixtures `tests/fullRobot.mat` / `tests/fullRobot.mld` are also used by `jrecon`; treat
  them as cross-implementation compatibility fixtures, do not regenerate casually.

The work plan for modernising all implementations is in `../PLAN.md`.
