# Changelog

## Unreleased

- **gzip and the shuffle filter** (recon-spec CLARIFICATIONS 7.1, 7.6, 7.7). Readers read
  `comp: "gzip"` melds and the `"shuffle"` filter on float columns; bzip2 (`comp: true`) is still
  read. Writers that compress now write gzip by default: `MeldWriter(compression=True)` or
  `"gzip"`, with `"bzip2"` still available for older readers. With gzip, columns of all float 64
  or all float 32 values are shuffled into byte planes first (`shuffle=True`, the default).
  `wall2meld`, `csv2meld` and `dsres2meld` take `shuffle` too, and the command line has
  `--codec gzip|bzip2` and `--no-shuffle`. **`dsres2meld` now writes gzip** (it wrote bzip2):
  use `compression="bzip2"` or `--codec bzip2` for readers that only know bzip2.
- **Unknown codecs are refused** (7.5). A meld whose `comp` is neither absent, `false`, `true`
  nor `"gzip"` was read as uncompressed; reading its data now raises `recon.UnsupportedCodec`
  naming the codec, while its header can still be read. An unknown filter raises
  `recon.UnsupportedFilter`. `recon dump` reports either and exits 1. `recon info` shows a meld's
  codec. `MeldReader.codec` names it.

- **`recon write SCENARIO OUT`** writes a scenario of recon-spec's read/write matrix
  (`matrix/README.md`), so the matrix can check that every implementation reads what pyrecon
  writes. It exits 3 for float 32 in a wall, or float 32 for only some floats of a meld: pyrecon's
  `single` narrows a whole meld.

## 0.4.0

The first release since 0.3.0 (Python 2). Files from 0.3.0 can still be read.

- **Python 3.10+**, packaged with `pyproject.toml`; `msgpack` 1.1 is the only required dependency,
  with `numpy` and `dsres` extras. Type hints (`py.typed`).
- **`recon` command**: `info`, `dump`, `tocsv`, `wall2meld`, `csv2wall`, `csv2meld`, `dsres2meld`.
  It replaces the old scripts.
- **Follows the v01 clarifications** in [recon-spec](https://github.com/reconformat/recon-spec) and
  passes its conformance fixtures:
  - Optional maps are omitted.
  - Readers accept absent, nil or empty maps and ignore unknown keys.
  - The transform grammar is strict for writers; readers warn and return the base values.
  - Damaged walls are read up to the damage.
- **Fixes**:
  - `single=True` melds were written as float64.
  - Freed header space now reads as zeros.
  - `dsres2meld` gave some aliases the wrong sign.
  - `close()` didn't flush.
  - Unicode handling.
  - Several writer state checks.
- **Faster wall reading**: a wall is read once instead of once per column. Reading every variable
  of a 100,000-row, 200-variable wall takes about 9 s instead of about 270 s.
  `data(..., as_numpy=True)`.
- **Large files**: `MeldWriter(large=True)` for melds of 4 GiB or more; converters choose it
  automatically.
- **Remote melds**: readers accept `http(s)://` URLs and read a meld with Range requests (one per
  column).
- **CSV**: `csv2wall`, `csv2meld`, `to_csv`.
- The `dsres` extra installs scipy, which DyMat needs but doesn't declare.
- `MeldTableReader.variables()`, `vmetadata()` and `transform_string()`.
- The specification moved to [reconformat/recon-spec](https://github.com/reconformat/recon-spec).
