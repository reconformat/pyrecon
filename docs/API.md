# pyrecon API

Everything below is importable from `recon` unless another module is named. Files are
given as a path, an open binary file object, or (for readers) an `http://`/`https://` URL.
Writers and readers are context managers; leaving the `with` block closes them.

## Walls (`recon.wall`)

### `WallWriter(file, metadata=None, verbose=False)`

| Method | |
|---|---|
| `add_table(name, metadata=None)` | Returns a `WallTableWriter`. Before `finalize()` only. |
| `add_object(name, metadata=None)` | Returns a `WallObjectWriter`. Before `finalize()` only. |
| `finalize()` | Writes the header. Structure can't change after this (`FinalizedWall`). |
| `flush()` | Writes buffered rows and fields to the file. |
| `close()` | Flushes and closes (if it opened the file). |

`WallTableWriter`:

| Method | |
|---|---|
| `add_signal(name, metadata=None, vtype=None)` | `vtype` makes `add_row` check the value's type. |
| `add_alias(alias, of, transform=None, metadata=None)` | `transform` is `"inv"` or `"aff(scale,offset)"`; anything else raises `ValueError`. |
| `add_row(*values)` / `add_row(**values)` | One value per signal, in declaration order or by name. |

`WallObjectWriter.add_fields(**fields)` adds or overwrites an object's fields.

### `WallReader(file, verbose=False)`

| Member | |
|---|---|
| `metadata` | File metadata (`{}` if none). |
| `tables()`, `objects()` | Names. |
| `read_table(name)` | Returns a `WallTableReader`. |
| `read_object(name)` | Returns a `WallObjectReader`: `.data` (the fields' last values) and `.metadata`. |
| `truncated` | `True` once reading stopped at a damaged entry (a `ReconWarning` was issued). |

The first request for data reads the whole wall once and keeps it. `WallTableReader`:

| Method | |
|---|---|
| `signals()`, `aliases()`, `variables()` | Names; `variables()` is signals then aliases. |
| `data(name, as_numpy=False)` | A column, with an alias's transform applied. |
| `metadata`, `vmetadata(name)` | Table and variable metadata. |
| `alias_of(name)`, `alias_transform_string(name)`, `alias_transform(name)` | An alias's base signal and transform. |

## Melds (`recon.meld`)

### `MeldWriter(file, metadata=None, compression=False, verbose=False, single=False, large=False, shuffle=True)`

- `compression`: how every block is stored (recon-spec CLARIFICATIONS section 7). `True` or
  `"gzip"`: gzip (`comp: "gzip"`). `"bzip2"`: bzip2 (`comp: true`), for readers that predate
  gzip. `False`: uncompressed.
- `shuffle=True`: with gzip, a column whose values are all float 64 or all float 32 is split into
  byte planes before it is compressed (the `"shuffle"` filter, CLARIFICATIONS 7.7); an alias
  carries its base signal's filter. Other columns, objects, bzip2 and uncompressed melds are
  never shuffled. `shuffle=False` turns it off.
- `single=True`: floats are stored as float32 (the header stays full precision).
- `large=True`: reserves room for offsets of 4 GiB or more. Without it, a write that would put data
  past 4 GiB raises `ValueError` before writing anything.

| Method | |
|---|---|
| `add_table(name, metadata=None)` | Returns a `MeldTableWriter` (`add_signal`, `add_alias` as for walls). |
| `add_object(name, metadata=None)` | Returns a `MeldObjectWriter`. |
| `finalize()` | Writes the header with placeholder offsets. |
| `MeldTableWriter.write(signal, values)` | Writes a whole column, after `finalize()`. Every column of a table has the same length. |
| `MeldObjectWriter.write(**fields)` | Writes an object's fields, once. |
| `close()` | Rewrites the header with the real offsets. |

### `MeldReader(file, verbose=False)`

| Member | |
|---|---|
| `metadata`, `tables()`, `objects()`, `read_table(name)`, `read_object(name)` | As for walls. |
| `MeldTableReader.signals()` / `variables()` | Every variable, aliases included. |
| `MeldTableReader.data(name, as_numpy=False)` | Reads one column (one ranged request over HTTP). |
| `MeldTableReader.metadata`, `vmetadata(name)`, `transform_string(name)` | Metadata, and the transform applied to a variable. |
| `compression`, `codec` | Whether the blocks are compressed, and how: `None`, `"gzip"` or `"bzip2"` (or, for a codec pyrecon does not know, the header's `comp` value). |

`recon.meld.MissingData` is raised for a variable or object whose data was never written.

`recon.UnsupportedCodec` is raised when data is read from a meld whose `comp` names a codec pyrecon
does not know (CLARIFICATIONS 7.5): such a meld still opens, and its names and metadata can be
read. Its subclass `recon.UnsupportedFilter` is raised for a variable whose filter (`f`) is not
`"shuffle"`, or that has a filter in a meld without a string `comp` (7.7). `recon dump` reports
either and exits 1.

## Conversion

| Function | |
|---|---|
| `recon.trans.wall2meld(wall, meld, compression=False, large=None, shuffle=True)` | `large` defaults to on for walls of 2 GiB or more. `compression` and `shuffle` as for `MeldWriter`. |
| `recon.trans.dsres2meld(mat, meld, verbose=False, compression=True, single=True, large=None, shuffle=True)` | A Dymola `.mat` result file (needs the `dsres` extra). Gzip with shuffled columns by default. |
| `csv2wall(csv, wall, table="csv", header=str, value=float, metadata=None, flush_every=1000, **csv_options)` | Streams rows. |
| `csv2meld(csv, meld, table="csv", header=str, value=float, metadata=None, compression=False, single=False, large=False, shuffle=True, **csv_options)` | Reads the CSV, then writes the columns. |
| `to_csv(reader, csv, table=None, variables=None, **csv_options)` | One table of an open `WallReader` or `MeldReader`. |
| `recon.csvio.auto_value`, `recon.csvio.strip_units` | `value=` and `header=` helpers: keep int/bool/text; drop a trailing `[unit]`. |
| `dump(file)` | The canonical structure the conformance fixtures use (JSON-ready). |

For CSV, a `csv` argument is a path, `"-"` (standard input or output) or a text file object.
Empty cells are nil, and floats are written with `repr`, so a round trip keeps every value.

## Remote files (`recon.remote`)

`HttpRangeFile(url, headers=None, prefetch=65536, session=None, timeout=30.0)` is a read-only,
seekable binary file over HTTP Range requests. It can be passed to `MeldReader` when you need
headers (authentication) or a `session` with `get(url, headers=)` (httpx, requests). Its
`requests` attribute counts the HTTP requests made.

## Warnings and errors (`recon.util`)

- `ReconWarning`: a truncated or undecodable wall entry, or a transform a reader can't parse (the
  values are returned untransformed).
- `parse_transform(text)`: returns a transform object with `.apply(values)`, or `None` for `""`.
  Raises `ValueError` for anything outside the grammar in recon-spec CLARIFICATIONS 8.1.
