# Changelog

## Unreleased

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
