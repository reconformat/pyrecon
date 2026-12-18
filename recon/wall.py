from __future__ import annotations

import io
import os
import struct
import warnings
from typing import IO, Any

from .serial import MsgPackSerializer

import msgpack

from .remote import HttpRangeFile, open_input
from .util import (FileArg, ReconWarning, Transform, as_map, parse_transform,
                   reader_transform, to_numpy, write_len)

# This is a unique ID that every wall file starts with so
# it can be identified/verified.
WALL_ID = b"recon:wall:v01"

DEFSER = MsgPackSerializer

# Header
H_METADATA = "fmeta"
H_TABLES = "tabs"
H_OBJECTS = "objs"

# Table
T_METADATA = "tmeta"
T_VMETADATA = "vmeta"
T_SIGNALS = "sigs"
T_ALIASES = "als"

# Aliases
A_OF = "s"
V_TRANS = "t"


class FinalizedWall(Exception):
    """
    Thrown when an attempt is made to change structural definitions
    of a wall file after it has been finalized."
    """
    pass

class NotFinalized(Exception):
    """
    This exception is thrown if an attempt is made to write to the wall
    before it is finalized.
    """

class WallWriter(object):
    """
    This class is responsible for writing wall files.  It provides a
    largely pythonic API for doing so.
    """

    def __init__(self, file: FileArg, metadata: dict[str, Any] | None = None,
                 verbose: bool = False) -> None:
        """
        Constructor for a WallWriter.  The file-like object fp only
        needs to support the 'write' method.

        Note: all metadata must be supplied at the time the wall
        file is created.
        """

        # If a file name is passed, open the file...in *binary* mode
        if isinstance(file, (str, os.PathLike)):
            fp = open(file, "wb")
            self.shouldClose = True
        else:
            fp = file # Assume this is a file
            self.shouldClose = False

        self.fp = fp
        self.verbose = verbose
        self.defined = False
        self.tables = {}
        self.objects = {}
        self._metadata = metadata
        self.buffered_rows = []
        self.buffered_fields = [] # [{objname -> {field -> value}}]
        self.ser = DEFSER()

    def __enter__(self) -> WallWriter:
        return self

    def __exit__(self, type: Any, value: Any, traceback: Any) -> None:
        self.close()

    def _check_name(self, name):
        """
        This checks any new name introduced (for either a table or an
        object) to make sure it is unique across the wall.
        """
        if name in self.tables:
            raise KeyError("Wall already contains a table named "+name)
        if name in self.objects:
            raise KeyError("Wall already contains an object named "+name)

    def add_table(self, name: str, metadata: dict[str, Any] | None = None) -> WallTableWriter:
        """
        This adds a new table to the wall.  If the wall has been
        finalized, this will generated a FinalizedWall exception.  If
        the name is already used by either a table or object, a
        KeyError exception will be raised.  Otherwise, a
        WallTableWriter object will be returned by this method that
        can be used to populate the table.

        Note: All metadata must be supplied at the time when the table
        is created.
        """
        if self.defined:
            raise FinalizedWall()
        self._check_name(name)
        table = WallTableWriter(self, name, metadata)
        self.tables[name] = table
        return table

    def add_object(self, name: str, metadata: dict[str, Any] | None = None) -> WallObjectWriter:
        """
        This adds a new object to the wall.  If the wall has been
        finalized, this will generated a FinalizedWall exception.  If
        the name is already used by either a table or object, a
        KeyError exception will be raised.  Otherwise, a
        WallObjectWriter object will be returned by this method that
        can be used to populate the fields of the object.

        Note: All metadata must be supplied at the time the object
        is created.
        """
        if self.defined:
            raise FinalizedWall()
        self._check_name(name)
        obj = WallObjectWriter(self, name, metadata)
        self.objects[name] = obj
        return obj

    def _add_row(self, name, row):
        """
        This is an internal method called by the WallTableWriter
        object to add a new row to the wall.
        """
        if not self.defined:
            raise NotFinalized("Must finalize the wall before adding rows")
        self.buffered_rows.append((name, row))

    def _add_fields(self, name, kwargs):
        """
        This is an internal method called by the WallObjectWriter
        object to add a new field value to the wall.
        """
        if not self.defined:
            raise NotFinalized("Must finalize the wall before adding fields")
        self.buffered_fields.append((name, kwargs))

    def finalize(self) -> None:
        """
        This method is called when all tables and objects have been
        defined.  Once called, it is not possible to add new tables or
        objects.  Furthermore, it is not possible to add rows or
        fields until the wall has been finalized.
        """
        if self.defined:
            raise FinalizedWall()
        tables = {}
        objects = {}
        if self.verbose:
            print("Tables:")
        for table in self.tables:
            t = self.tables[table]
            for alias, spec in t.aliases.items():
                if spec[A_OF] not in t.signals:
                    # An alias must refer to a signal, never to another alias (5.2.1)
                    raise KeyError("Alias '%s' in table %s refers to '%s', which is not a signal"
                                   % (alias, table, spec[A_OF]))
            # Optional keys are omitted rather than written as nil (3.1)
            tables[table] = {T_SIGNALS: t.signals}
            if t.aliases:
                tables[table][T_ALIASES] = t.aliases
            if t._metadata:
                tables[table][T_METADATA] = t._metadata
            if t._vmd:
                tables[table][T_VMETADATA] = t._vmd
            if self.verbose:
                print(table)
                print("Columns: "+str(self.tables[table].signals))
                print("Aliases: "+str(self.tables[table].aliases))
                print("Metadata: "+str(self.tables[table]._metadata))
                print("Var Metadata: "+str(self.tables[table]._vmd))
        if self.verbose:
            print("Objects:")
        for obj in self.objects:
            if self.objects[obj]._metadata!=None:
                objects[obj] = self.objects[obj]._metadata
            else:
                objects[obj] = {}
            if self.verbose:
                print(obj)
        header = {H_TABLES: tables, H_OBJECTS: objects}
        if self._metadata:
            header[H_METADATA] = self._metadata
        bhead = self.ser.encode_obj(header)
        if self.verbose:
            print("Header = "+str(header))
            print("String header length: "+str(len(str(header))))
            print("Binary header length: "+str(len(bhead)))
            print("Binary header: "+repr(bhead))
        self.fp.write(WALL_ID)
        write_len(self.fp, len(bhead))
        self.fp.write(bhead)
        self.defined = True

    def flush(self) -> None:
        """
        This flushes any pending rows of fields.
        """
        for row in self.buffered_rows:
            if self.verbose:
                print(row)
            rowdata = self.ser.encode_obj({row[0]: row[1]})
            write_len(self.fp, len(rowdata))
            self.fp.write(rowdata)
        for field in self.buffered_fields:
            if self.verbose:
                print(field)
            fielddata = self.ser.encode_obj({field[0]: field[1]})
            write_len(self.fp, len(fielddata))
            self.fp.write(fielddata)
        self.buffered_rows = []
        self.buffered_fields = []

    def close(self) -> None:
        """
        Write any rows and fields still buffered, then close the file if
        this writer opened it.
        """
        if self.defined:
            self.flush()
        if self.shouldClose:
            self.fp.close()

class WallTableWriter(object):
    """
    This class is used to add rows to a given wall.
    """
    def __init__(self, writer, name, metadata):
        """
        This constructor is only called by the WallWriter class.
        """
        self.writer = writer
        self.signals = []
        self.aliases = {}
        self._metadata = metadata
        self._vmd = {}
        self._vtypes = {}
        self.name = name

    def _check_name(self, name):
        if name in self.aliases:
            raise KeyError("'"+name+"' is already the name of an alias in table "+self.name)
        if name in self.signals:
            raise KeyError("'"+name+"' is already the name of a signal in table "+self.name)

    def add_signal(self, signal: str, metadata: dict[str, Any] | None = None,
                   vtype: type | None = None) -> None:
        """
        Used to add a signal to a table.

        Note: All metadata must be supplied at the time the signal
        is added.
        """
        if self.writer.defined:
            raise FinalizedWall()
        self._check_name(signal)
        self.signals.append(signal)
        if metadata!=None:
            self._vmd[signal]=metadata
        if vtype!=None:
            if type(vtype)!=type:
                raise TypeError("Type specifier '"+str(vtype)+"' is not a type")
            self._vtypes[signal] = vtype

    def add_alias(self, alias: str, of: str, transform: str | None = None,
                  metadata: dict[str, Any] | None = None) -> None:
        """
        Defines an alias associated with a specific table.  The
        arguments are the name of the alias, the variable it is an
        alias of (cannot be an alias itself), the transform variable
        defines the transform between the alias and base variable.
        The value of the alias variable will be computed by
        applying the transform (as defined in the specification).

        Note: All metadata must be supplied at the time the alias
        is added.

        """
        if self.writer.defined:
            raise FinalizedWall()
        self._check_name(alias)

        self.aliases[alias] = {A_OF: of}
        # Raises ValueError for an invalid transform; "" means none (8.1.4)
        if parse_transform(transform) is not None:
            self.aliases[alias][V_TRANS] = transform
        if metadata!=None:
            self._vmd[alias]=metadata

    def add_row(self, *args: Any, **kwargs: Any) -> None:
        """
        This method transforms its arguments (in either positional or
        keyword form) into a row which it then passes back to the
        TableWriter object to be buffered.
        """
        if len(args)!=0 and len(kwargs)!=0:
            raise ValueError("add_row must be called with either"+\
                                 " positional or keyword args")
        if len(args)==0:
            # If they specified keyword arguments, make sure they line
            # up exactly with the existing signals.
            aset = set(kwargs.keys())
            cset = set(self.signals)
            if len(aset-cset)>0:
                raise KeyError("Values provided for undefined columns: "+\
                                   str(aset-cset))
            if len(cset-aset)>0:
                raise KeyError("Missing values for columns: "+str(cset-aset))
            row = [kwargs[x] for x in self.signals]

            # Enforce any type constraints
            for signal in self._vtypes:
                if type(kwargs[signal])!=self._vtypes[signal]:
                    raise TypeError("Value of '%s' (%s) doesn't match expected type %s" % \
                                    (signal, str(kwargs[signal]), str(self._vtypes[signal])))
            self.writer._add_row(self.name, row)
        else:
            # For positional arguments, just make sure we have the
            # correct number.

            if len(args)!=len(self.signals):
                raise ValueError("Expected %d values, got %d" % \
                                     (len(self.signals), len(args)))
            
            for idx in range(0,len(self.signals)):
                signal = self.signals[idx]
                if signal in self._vtypes:
                    val = args[idx]
                    if type(val)!=self._vtypes[signal]:
                        raise TypeError("Value of '%s' (%s) doesn't match expected type %s" % \
                                        (signal, str(val), str(self._vtypes[signal])))

            self.writer._add_row(self.name, args)

class WallObjectWriter(object):
    """
    This class is used to write object fields back to a wall.
    """
    def __init__(self, writer, name, metadata):
        """
        This constructor is only called by the TableWriter class.
        """
        self.writer = writer
        self.name = name
        self._metadata = metadata
    def add_fields(self, **kwargs: Any) -> None:
        """
        This calls the TableWriter and instructs it to add a field.
        """
        self.writer._add_fields(self.name, kwargs)

class WallReader(object):
    """
    This class is used to read a wall file.

    The first request for data reads every entry once and keeps each
    table's rows and each object's fields in memory, so reading further
    columns costs no further I/O.

    A wall that ends in an incomplete entry (an interrupted writer), or
    in an entry that cannot be decoded, is read up to its last complete
    entry with a ReconWarning (CLARIFICATIONS.md section 9); the
    ``truncated`` attribute is then True.
    """
    def __init__(self, file: FileArg, verbose: bool = False) -> None:
        """
        This is the constructor for the wall reader.  The file like
        'fp' object must support the read, tell and seek methods.
        """

        # A file name, path or URL is opened (and closed by close())
        fp, self.shouldClose = open_input(file)
        if isinstance(fp, HttpRangeFile):
            # Walls are not laid out for ranged reads: fetch it whole
            data = fp.readall()
            fp.close()
            fp, self.shouldClose = io.BytesIO(data), True

        self.fp = fp
        self.verbose = verbose
        self.truncated = False

        self.ser = DEFSER()

        # Read the first few bytes to make sure they contain the expected
        # string.
        id = self.fp.read(len(WALL_ID))
        if id!=WALL_ID:
            raise IOError("Invalid format: File is not a wall file ("+repr(id)+")")

        # Now read the length of the header object
        # and then the header object itself
        lbytes = self.fp.read(4)
        if len(lbytes) != 4:
            raise IOError("Wall file ends inside its header")
        self.headlen = struct.unpack("!L", lbytes)[0]
        if verbose:
            print("Header length: "+str(self.headlen))
        self.header = self.ser.decode_obj(self.fp, length=self.headlen,
                                          verbose=verbose)
        # Optional maps: absent, nil and {} are the same (3.3)
        self.metadata = as_map(self.header.get(H_METADATA))
        self._tables = as_map(self.header.get(H_TABLES))
        self._objects = as_map(self.header.get(H_OBJECTS))
        if self.verbose:
            print("header = "+str(self.header))

        # Record where the end of the header is.
        self.start = self.fp.tell()
        # Filled by _load() on the first request for data
        self._rows = None    # table name -> list of rows
        self._fields = None  # object name -> fields, entries applied in order

    def __enter__(self) -> WallReader:
        return self

    def __exit__(self, type: Any, value: Any, traceback: Any) -> None:
        self.close()

    def asJSON(self, fp: IO[str]) -> None:
        """
        Write the file as canonical JSON (see recon.dump).
        """
        from .dump import _dump_wall_reader, write_json
        write_json(_dump_wall_reader(self), fp)

    def objects(self) -> list[str]:
        """
        Returns the names of the objects in this file.
        """
        return list(self._objects.keys())

    def tables(self) -> list[str]:
        """
        Returns the names of the tables in this file.
        """
        return list(self._tables.keys())

    def _stop(self, pos, why):
        self.truncated = True
        warnings.warn("Wall file %s at byte %d; reading it up to its last complete entry"
                      % (why, pos), ReconWarning, stacklevel=5)

    def _load(self):
        """
        Read every entry once: rows by table, fields by object.  Entries for
        names the header does not declare are ignored (5.1.4).
        """
        if self._rows is not None:
            return
        rows = {name: [] for name in self._tables}
        width = {name: len(t[T_SIGNALS]) for name, t in self._tables.items()}
        fields = {name: {} for name in self._objects}
        fp = self.fp
        end = fp.seek(0, os.SEEK_END) - self.start
        fp.seek(self.start)
        unpack = msgpack.unpackb
        pos = 0
        # Entry by entry (the file object buffers), so the raw bytes of a
        # large wall are never all in memory at once.
        while pos < end:
            if end - pos < 4:
                self._stop(self.start + pos, "ends inside an entry length")
                break
            rowlen = int.from_bytes(fp.read(4), "big")
            if rowlen > end - pos - 4:
                self._stop(self.start + pos, "ends inside an entry (%d bytes declared, %d left)"
                           % (rowlen, end - pos - 4))
                break
            try:
                entry = unpack(fp.read(rowlen), raw=False,
                               strict_map_key=False, unicode_errors="replace")
            except ValueError as e:
                self._stop(self.start + pos, "has an entry that cannot be decoded (%s)" % (e,))
                break
            if not isinstance(entry, dict):
                self._stop(self.start + pos, "has an entry that is not a map")
                break
            for name, value in entry.items():
                if name in rows:
                    if not isinstance(value, list) or len(value) != width[name]:
                        raise IOError("Row for table %s at byte %d has %s values, expected %d"
                                      % (name, self.start + pos,
                                         len(value) if isinstance(value, list) else "no",
                                         width[name]))
                    rows[name].append(value)
                elif name in fields and isinstance(value, dict):
                    # A later value for a field replaces an earlier one (5.1.5)
                    fields[name].update(value)
            pos += 4 + rowlen
        self._rows, self._fields = rows, fields

    def _forget(self, table):
        """Drop a table's data from memory (used by wall2meld)."""
        if self._rows is not None:
            self._rows[table] = []

    def _column(self, table, index):
        """
        One column of a table.  The first call transposes the table's rows
        into columns (replacing them, so memory does not double).
        """
        self._load()
        rows = self._rows[table]
        if not isinstance(rows, tuple):
            width = len(self._tables[table][T_SIGNALS])
            rows = tuple(zip(*rows)) if rows else ((),) * width
            self._rows[table] = rows
        return list(rows[index])

    def _read_entries(self, name):
        """The field entries of an object (applied in order)."""
        self._load()
        return [self._fields[name]] if name in self._fields else []

    def read_object(self, name: str) -> WallObjectReader:
        """
        This method extracts the named object.
        """
        if not name in self._objects:
            raise KeyError("No object named %s present, options are: %s"
                           % (name, self.objects()))
        return WallObjectReader(self, name, self._objects[name])

    def read_table(self, name: str) -> WallTableReader:
        """
        This method extracts the named table
        """
        if not name in self._tables:
            raise KeyError("No table named %s present, options are: %s"
                           % (name, self.tables()))
        return WallTableReader(self, name, self._tables[name])

    def close(self) -> None:
        # We close the file pointer IF we created it.  Otherwise,
        # we do nothing
        if self.shouldClose:
            self.fp.close()

class WallTableReader(object):
    """
    This class is responsible for reading tables in wall files.
    """
    def __init__(self, reader, name, header):
        """
        Initialize this object with information from
        the reader (which is who creates this)
        """
        self.reader = reader
        self.name = name
        self.header = header
        self._signals = header[T_SIGNALS]
        self._aliases = as_map(header.get(T_ALIASES))
        self.metadata = as_map(header.get(T_METADATA))
        self.var_metadata = as_map(header.get(T_VMETADATA))

    def signals(self) -> list[str]:
        """
        Signals in this table
        """
        return self._signals

    def aliases(self) -> list[str]:
        """
        Aliases in this table
        """
        return list(self._aliases.keys())

    def variables(self) -> list[str]:
        """
        Variables in this table (signals + aliases)
        """
        return self.signals()+self.aliases()

    def alias_of(self, name: str) -> str:
        """
        Indicate what a given alias is an alias of
        """
        return self._aliases[name][A_OF]

    def alias_transform(self, name: str) -> Transform | None:
        """
        Transformation **object** between alias and base signal (None for
        no transform, and with a warning for an invalid one)
        """
        return reader_transform(self._aliases[name].get(V_TRANS), name)

    def alias_transform_string(self, name: str) -> str | None:
        """
        Transformation string between alias and base signal
        """
        return self._aliases[name].get(V_TRANS) or None

    def vmetadata(self, name: str) -> dict[str, Any] | None:
        return self.var_metadata.get(name, None)

    def data(self, name: str, as_numpy: bool = False) -> Any:
        """
        Get the data for a given variable (signal or alias), as a list or,
        with as_numpy=True, a numpy array.
        """
        if name in self._signals:
            signal = name
            trans = None
        elif name in self._aliases:
            signal = self._aliases[name][A_OF]
            if signal not in self._signals:
                raise NameError("Alias %s refers to %s, which is not a signal" % (name, signal))
            trans = self.alias_transform(name)
        else:
            raise NameError("No signal or alias named "+name)
        index = self._signals.index(signal)
        ret = self.reader._column(self.name, index)
        if trans is not None:
            ret = trans.apply(ret)
        return to_numpy(ret) if as_numpy else ret

class WallObjectReader(object):
    def __init__(self, reader, name, header):
        self.name = name
        self.reader = reader
        self.metadata = as_map(header)
        self.data = {}
        for ent in self.reader._read_entries(name):
            self.data.update(ent)
