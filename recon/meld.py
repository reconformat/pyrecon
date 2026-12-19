from __future__ import annotations

import io
import os
from typing import IO, Any

from .remote import open_input
from .serial import (BZIP2, CODECS, GZIP, SHUFFLE, MsgPackSerializer, UnsupportedCodec,
                     UnsupportedFilter, comp_codec, header_comp, shuffle as shuffle_block)

from .util import (FileArg, as_map, conv_len, parse_transform, reader_transform, to_numpy,
                   write_len)

DEFSER = MsgPackSerializer

# This is a unique ID that every meld file starts with so
# it can be identified/verified.
MELD_ID = b"recon:meld:v01"

# Meld
H_METADATA = "fmeta"
H_TABLES = "tabs"
H_OBJECTS = "objs"
H_COMP = "comp"

# Tables
T_INDICES = "toff"
T_VARIABLES = "vars"
T_METADATA = "tmeta"
T_VMETADATA = "vmeta"

# Variables
V_INDEX = "i"
# Placeholders for offsets/lengths until the data is written (6.1).  A
# 4-character string packs to 5 bytes (fixstr), the size of any integer
# below 2**32; an 8-character string packs to 9 bytes, the size of a
# uint64, for files that may reach 4 GiB.  Strings rather than integers, so
# a reader of an interrupted file sees missing data, not an offset (6.4).
V_INDHOLD = '\x00' * 4
V_INDHOLD_LARGE = '\x00' * 8
_PLACEHOLDERS = (V_INDHOLD, V_INDHOLD_LARGE)
_UINT32_MAX = 2**32 - 1
V_LENGTH = "l"
V_TRANS = "t"
V_FILTER = "f"

# Alias
A_OF = "s"

# Object
O_METADATA = "ometa"

def _writer_codec(compression):
    """The codec a MeldWriter's compression argument names (None for none)."""
    if compression is None or compression is False:
        return None
    if compression is True:
        return GZIP
    if compression in CODECS:
        return compression
    raise ValueError("Unknown compression %r: use True, %r or %r"
                     % (compression, GZIP, BZIP2))

class MeldNotFinalized(Exception):
    """
    Thrown when data is written to a meld that hasn't been finalized.
    """
    pass
    
class FinalizedMeld(Exception):
    """
    Thrown when an attempt is made to change structural definitions
    of a meld file after it has been finalized."
    """
    pass

class FinalizedTable(Exception):
    """
    Thrown when an attempt is made to change structural definitions
    of a meld file after it has been finalized."
    """
    pass

class FinalizedObject(Exception):
    """
    Thrown when an attempt is made to change structural definitions
    of a meld file after it has been finalized."
    """
    pass

class MissingData(Exception):
    """
    Thrown when a Meld file is closed and table or object data is missing
    """
    pass

class WriteAfterClose(Exception):
    """
    Thrown when there is an attempt to write to a closed meld
    """
    pass

class MeldWriter(object):
    def __init__(self, file: FileArg, metadata: dict[str, Any] | None = None,
                 compression: bool | str = False, verbose: bool = False,
                 single: bool = False, large: bool = False, shuffle: bool = True) -> None:
        """
        This is the constructor for the meld writer.

        compression stores every block compressed (CLARIFICATIONS.md 7):
        True or "gzip" for gzip (comp "gzip"), "bzip2" for bzip2 (comp
        true, for readers that predate gzip), False for none.

        With gzip, shuffle=True (the default) stores each column whose
        values are all float 64 or all float 32 split into byte planes
        (the "shuffle" filter, 7.7), which usually compresses better.  It
        is never used with bzip2 or without compression.

        Floats are stored as float 64 unless single=True, which stores
        the data (columns and objects) as float 32.  The header, which
        holds the metadata, is always written at full precision.

        large=True reserves room in the header for offsets of 4 GiB and
        more (9 bytes each instead of 5, CLARIFICATIONS.md 6.1).  Without
        it, writing data that would start beyond 4 GiB raises ValueError
        before anything is written.

        Note: All metadata must be supplied at the time when the meld
        is created.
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
        self.codec = _writer_codec(compression)
        self.compression = self.codec is not None
        self.shuffle = bool(shuffle) and self.codec == GZIP
        self.tables = {} # table name -> MeldTableWriter
        self.objects = {} # object name -> MeldObjectWriter
        self._metadata = metadata
        self.ser = DEFSER(compress=self.codec, single=single)
        self.hser = DEFSER()  # header: never compressed, never narrowed
        self.large = large
        self.placeholder = V_INDHOLD_LARGE if large else V_INDHOLD

        # Everything after here is set when finalized
        self.defined = False
        self.header = None
        self.start = None
        self.headlen = None
        self.closed = False

    def __enter__(self) -> MeldWriter:
        return self

    def __exit__(self, type: Any, value: Any, traceback: Any) -> None:
        self.close()

    def _check_names(self, name):
        """
        This checks any new name introduced (for either a table or an object)
        to make sure it is unique across the wall.
        """
        if name in self.tables:
            raise NameError("Meld already contains a table named "+name)
        if name in self.objects:
            raise NameError("Meld already contains an object named "+name)

    def add_table(self, name: str, metadata: dict[str, Any] | None = None) -> MeldTableWriter:
        """
        Method for adding a new table to the meld.

        Note: All metadata must be supplied at the time the meld is created.
        """
        if self.defined:
            raise FinalizedMeld()
        self._check_names(name)
        table = MeldTableWriter(self, name, metadata)
        self.tables[name] = table
        return table

    def add_object(self, name: str, metadata: dict[str, Any] | None = None) -> MeldObjectWriter:
        """
        Method for adding a new object to the meld

        Note: All metadata must be supplied at the time the object
        is created.
        """
        if self.defined:
            raise FinalizedMeld()
        self._check_names(name)
        obj = MeldObjectWriter(self, name, metadata)
        self.objects[name] = metadata
        return obj

    def _signal_header(self, table, signal):
        """
        Extracts header information about a given signal
        in a given table.
        """
        t = self.header[H_TABLES][table][T_INDICES]
        s = t[signal]
        return s

    def _object_header(self, objname):
        """
        Extracts header information about a given object
        """
        return self.header[H_OBJECTS][objname]

    def _write_header(self):
        """
        This method writes the header to the file.  If this is the first
        time that the header is being written then some additional
        state is set (offset of data section, etc).
        """

        # Binary encoding of header
        if self.verbose:
            print("Header = "+str(self.header))

        # Header can never be compressed because it cannot
        # grow in size on subsequent rewrites
        bhead = self.hser.encode_obj(self.header)
        blen = len(bhead)
        if self.verbose:
            print("len(bhead) = "+str(blen))

        if self.start==None:
            # If we have not written the header previously...
            if self.verbose:
                print("Writing header for the first time")
            self.fp.write(MELD_ID)
            write_len(self.fp, blen)
            self.fp.write(bhead)
            self.start = self.fp.tell()
            self.headlen = blen
        else:
            # If this is a rewrite of the header...
            if self.verbose:
                print("Rewriting header")
            if blen>self.headlen: # pragma: no cover
                raise IOError("Header length increased on rewrite")
            # Save where we are
            save = self.fp.tell()
            # Jump back to the start of the file
            self.fp.seek(0)
            # Rewrite the header, and zero what it no longer uses (6.3)
            self.fp.write(MELD_ID)
            write_len(self.fp, blen)
            self.fp.write(bhead)
            self.fp.write(b"\0" * (self.headlen - blen))
            # Jump back to where we were when this function was called
            self.fp.seek(save)

    def _check_size(self, base, blen, what):
        if not self.large and (base > _UINT32_MAX or blen > _UINT32_MAX):
            raise ValueError("Writing %s would put data beyond 4 GiB, which this meld's "
                             "header has no room for; create the MeldWriter with large=True"
                             % (what,))

    def _write_object(self, obj, what="an object"):
        """
        Code to write an object to the stream
        """
        base = self.fp.tell()
        bdata = self.ser.encode_obj(obj)
        blen = len(bdata)
        self._check_size(base, blen, what)
        if self.verbose:
            print("Binary data: "+str(repr(bdata)))
            print("Binary len: "+str(blen))
        self.fp.write(bdata)
        return (base, blen)

    def _write_vector(self, vec, what="a column"):
        """
        Code to write a vector of data to the stream.  Returns its offset,
        its length and whether it was shuffled (7.7).
        """
        base = self.fp.tell()
        packed = self.ser.pack(vec)
        shuffled = shuffle_block(packed) if self.shuffle else None
        bdata = self.ser.seal(packed if shuffled is None else shuffled)
        blen = len(bdata)
        self._check_size(base, blen, what)
        if self.verbose:
            print("Binary data: "+str(repr(bdata)))
            print("Binary len: "+str(blen))
        self.fp.write(bdata)
        return (base, blen, shuffled is not None)

    def finalize(self) -> None:
        """
        Finalize the meld (i.e. the header structure).  We may change
        values in the header in the future (in fact, we almost certainly
        will), but the size and structure of the header cannot change.
        """
        if self.defined:
            raise FinalizedMeld()
        # Optional keys are omitted rather than written as nil (3.1)
        self.header = {H_TABLES: {}, H_OBJECTS: {}}
        if self._metadata:
            self.header[H_METADATA] = self._metadata
        for tname in self.tables:
            table = self.tables[tname]
            index = {} # var name -> header info
            # With shuffle, every variable starts with "f": a column that
            # is not shuffled drops it, which only shrinks the header.
            for sig in table.signals:
                index[sig] = self._var_entry()
            for alias in table.aliases:
                index[alias] = self._var_entry()
                if V_TRANS in table.aliases[alias]:
                    index[alias][V_TRANS] = table.aliases[alias][V_TRANS]
            theader = {T_VARIABLES: table.variables, T_INDICES: index}
            if table._metadata:
                theader[T_METADATA] = table._metadata
            if table._vmd:
                theader[T_VMETADATA] = table._vmd
            self.header[H_TABLES][tname] = theader
        for oname in self.objects:
            oheader = {V_INDEX: self.placeholder, V_LENGTH: self.placeholder}
            if self.objects[oname]:
                oheader[O_METADATA] = self.objects[oname]
            self.header[H_OBJECTS][oname] = oheader

        self.header[H_COMP] = header_comp(self.codec)

        self._write_header()
        self.defined = True

    def _var_entry(self):
        entry = {V_INDEX: self.placeholder, V_LENGTH: self.placeholder}
        if self.shuffle:
            entry[V_FILTER] = SHUFFLE
        return entry

    def close(self) -> None:
        """
        Close this meld for any more writing.
        """
        if self.closed:
            return # This can happen if explicitly close in combination with "with"
        if not self.defined:
            self.finalize()
        # Rewrite the header with every offset known so far.  Anything not
        # written keeps its placeholder, which readers treat as missing (6.4).
        self._write_header()
        self.closed = True
        if self.shouldClose:
            self.fp.close()
        missing = []
        for table in self.tables:
            for signal in self.tables[table].signals:
                if self._signal_header(table, signal)[V_INDEX] in _PLACEHOLDERS:
                    missing.append(table+"."+signal)
        for obj in self.objects:
            if self._object_header(obj)[V_INDEX] in _PLACEHOLDERS:
                missing.append(obj)
        if len(missing)>0:
            raise MissingData("Data not written for: "+str(missing))

class MeldTableWriter(object):
    """
    This class is used to write tables to a meld
    """
    def __init__(self, writer, name, metadata=None):
        """
        Initialized by MeldWriter with information about
        this particular table.
        """
        self.writer = writer
        self.name = name
        self.variables = []
        self.signals = set() # Big performance gain from this
        self.aliases = {} # alias -> alias info
        self.alias_map = {} # signal -> list(aliases)
        self._metadata = metadata
        self._vmd = {} # signal -> metadata
        self._vtypes = {} # signal -> type
        self._rows = None # length of the first column written

    def _check_name(self, name):
        """
        Checks to make sure any new name is unique.
        """
        if name in self.signals:
            raise NameError("Table already contains a signal named "+name)
        if name in self.aliases:
            raise NameError("Table already contains an alias named "+name)

    def add_signal(self, name: str, metadata: dict[str, Any] | None = None,
                   vtype: type | None = None) -> None:
        """
        Used to add a signal to a table.

        Note: All metadata must be supplied at the time the signal
        is added.
        """
        if self.writer.defined:
            raise FinalizedMeld()

        self._check_name(name)
        self.variables.append(name)
        self.signals.add(name)
        if metadata!=None:
            self._vmd[name] = metadata
        if vtype!=None:
            if type(vtype)!=type:
                raise TypeError("Type specifier '"+str(vtype)+"' is not a type")
            self._vtypes[name] = vtype

    def add_alias(self, alias: str, of: str, transform: str | None = None,
                  metadata: dict[str, Any] | None = None) -> None:
        """
        Code to add an alias to this table.

        Note: All metadata must be supplied at the time the alias
        is added.
        """
        if self.writer.defined:
            raise FinalizedMeld()
        self._check_name(alias)
        if not of in self.signals:
            raise NameError("Alias "+alias+" refers to non-existant signal "+of)
        self.variables.append(alias)

        # Base info data
        self.aliases[alias] = {A_OF: of}

        # Add this alias to the list of aliases associated with the
        # 'of' signal
        if not of in self.alias_map:
            self.alias_map[of] = []
        self.alias_map[of].append(alias)

        # Process any transformation associated with this alias
        # Raises ValueError for an invalid transform; "" means none (8.1.4)
        if parse_transform(transform) is not None:
            self.aliases[alias][V_TRANS] = transform

        # If metadata was supplied, associated it with the alias name
        if metadata!=None:
            self._vmd[alias] = metadata

    def write(self, sig: str, data: list[Any]) -> None:
        """
        Used to write data (i.e. a column) to this table.
        """
        if not self.writer.defined:
            raise MeldNotFinalized("Meld must be finalized before writing data")
        if not sig in self.signals:
            raise NameError("Cannot write unknown signal "+sig+" to table")
        if self.writer._signal_header(self.name, sig)[V_INDEX] not in _PLACEHOLDERS:
            raise WriteAfterClose("Signal "+sig+" has already been written")
        if not type(data)==list:
            raise ValueError("Data for signal "+sig+" must be a list")

        # Every column of a table has the same length (5.3.4)
        if self._rows is None:
            self._rows = len(data)
        elif len(data) != self._rows:
            raise ValueError("Signal %s has %d values but table %s has %d rows"
                             % (sig, len(data), self.name, self._rows))
        if sig in self._vtypes:
            for val in data:
                if type(val)!=self._vtypes[sig]:
                    raise TypeError("Value in '%s' (%s:%s) doesn't match expected type %s" % \
                                    (sig, str(val), str(type(val)), str(self._vtypes[sig])))

        # Write the data to disk and return the index and length
        (base, blen, shuffled) = self.writer._write_vector(
            data, "%s in table %s" % (sig, self.name))

        # Fill in the index, length and filter of this signal and of its
        # aliases, which share its block (7.7)
        for name in [sig] + self.alias_map.get(sig, []):
            head = self.writer._signal_header(self.name, name)
            head[V_INDEX] = int(base)
            head[V_LENGTH] = int(blen)
            if not shuffled:
                head.pop(V_FILTER, None)

class MeldObjectWriter(object):
    """
    Writes objects to a meld
    """
    def __init__(self, writer, name, metadata):
        """
        Initialized by a MeldWriter
        """
        self.writer = writer
        self.name = name
        self.metadata = metadata

    def write(self, **kwargs: Any) -> None:
        """
        Write keyword arguments as fields for the specified object.
        """
        if not self.writer.defined:
            raise MeldNotFinalized("Meld must be finalized before writing data")
        if self.writer._object_header(self.name)[V_INDEX] not in _PLACEHOLDERS:
            raise WriteAfterClose("Object "+self.name+" is closed for writing")

        (base, blen) = self.writer._write_object(kwargs, "object " + self.name)
        self.writer._object_header(self.name)[V_INDEX] = int(base)
        self.writer._object_header(self.name)[V_LENGTH] = int(blen)

class MeldReader(object):
    """
    This class is used for reading melds
    """
    def __init__(self, file: FileArg, verbose: bool = False,
                 inmemory: bool = False) -> None:
        """
        Reads the header information (two reads, one for size and one
        for rest of header).
        """

        # A file name, path or URL is opened (and closed by close()); a URL
        # is read with HTTP Range requests (see recon.remote)
        fp, self.shouldClose = open_input(file)

        # Note, the inmemory option didn't seem to make any difference
        # in my basic benchmarks
        if inmemory:
            self.fp = io.BytesIO(fp.read())
            # If we opened this file pointer, we don't need it anymore.
            if self.shouldClose:
                fp.close()
            self.shouldClose = True
        else:
            self.fp = fp
        self.verbose = verbose

        self.ser = DEFSER(compress=False)

        lead = self.fp.read(len(MELD_ID)+4)

        file_id = lead[:len(MELD_ID)]
        if file_id != MELD_ID:
            raise IOError("File is not a Meld file")
        if len(lead) != len(MELD_ID)+4:
            raise IOError("Meld file ends inside its header")

        blen = conv_len(lead[-4:])
        self.headlen = blen
        self.header = self.ser.decode_obj(self.fp, length=blen)
        # Optional keys: absent, nil and {} are the same (3.3), and comp
        # is false unless it is true (7.1)
        self.metadata = as_map(self.header.get(H_METADATA))
        self._tables = as_map(self.header.get(H_TABLES))
        self._objects = as_map(self.header.get(H_OBJECTS))
        # comp: absent, false or nil, true (bzip2) or "gzip" (7.1).  Any
        # other value is a codec this reader does not know: the header
        # stays readable, the data raises UnsupportedCodec (7.4, 7.5).
        comp = self.header.get(H_COMP)
        self.compression = comp is not None and comp is not False
        self._codec_error = None
        try:
            self.codec = comp_codec(comp)
        except UnsupportedCodec as e:
            self.codec = comp
            self._codec_error = e
        self._filters = isinstance(comp, str)  # filters need a string comp (7.7)
        self.ser = DEFSER(compress=None if self._codec_error else self.codec)
        if self.verbose:
            print("Compression: "+str(self.compression))
            print("Header = "+str(self.header))

    def __enter__(self) -> MeldReader:
        return self

    def __exit__(self, type: Any, value: Any, traceback: Any) -> None:
        self.close()

    def asJSON(self, fp: IO[str]) -> None:
        """
        Write the file as canonical JSON (see recon.dump).
        """
        from .dump import _dump_meld_reader, write_json
        write_json(_dump_meld_reader(self), fp)

    def report(self) -> dict[str, Any]:
        """
        A little helper routine to write out some basic information about
        how size is allocated.  Not polished and not really for public
        consumption (and not totally accurate or helpful either).
        """
        ret = {}
        ret["header"] = self.headlen

        for table in self.tables():
            indices = self._tables[table][T_INDICES]
            signal_map = {}
            for signal, off in indices.items():
                ind = off[V_INDEX]
                blen = off[V_LENGTH]
                if not ind in signal_map:
                    signal_map[ind] = [blen]
                signal_map[ind].append(signal)
            ret[table] = signal_map
        return ret

    def tables(self) -> list[str]:
        """
        List of tables in this meld
        """
        return list(self._tables.keys())

    def objects(self) -> list[str]:
        """
        List of objects in this meld
        """
        return list(self._objects.keys())

    def read_table(self, table: str) -> MeldTableReader:
        """
        Reads a table from the meld
        """
        if not table in self._tables:
            raise NameError("No table named "+table+" found")
        return MeldTableReader(self, table)

    def _block(self, off, what, variable=False):
        """
        Read and decode the block an {i, l} entry points at.  A variable's
        entry may carry a filter (7.7); an object's never does.
        """
        ind = off.get(V_INDEX)
        blen = off.get(V_LENGTH)
        if (not isinstance(ind, int) or isinstance(ind, bool)
                or not isinstance(blen, int) or isinstance(blen, bool)):
            # A placeholder left by a writer that never wrote this data (6.4)
            raise MissingData("No data was written for "+what)
        if self._codec_error is not None:
            raise UnsupportedCodec("Cannot read %s: %s" % (what, self._codec_error))
        filt = off.get(V_FILTER) if variable else None
        if filt is not None and (filt != SHUFFLE or not self._filters):
            raise UnsupportedFilter("Cannot read %s: unknown filter %r%s (CLARIFICATIONS.md 7.7)"
                                    % (what, filt, "" if self._filters
                                       else " in a file without a string comp"))
        self.fp.seek(ind)
        return self.ser.decode_obj(self.fp, blen, filter=filt)

    def read_object(self, objname: str) -> MeldObjectReader:
        """
        Reads an object from the meld
        """
        if not objname in self._objects:
            raise NameError("No object named "+objname+" found")
        off = self._objects[objname]
        data = self._block(off, "object "+objname)
        return MeldObjectReader(data, as_map(off.get(O_METADATA)))

    def close(self) -> None:
        if self.shouldClose:
            self.fp.close()

class MeldTableReader(object):
    """
    Class for reading tables inside a meld
    """
    def __init__(self, reader, table):
        """
        Initialized by MeldReader
        """
        self.reader = reader
        self.table = table
        theader = reader._tables[table]
        self.indices = theader[T_INDICES]
        self.signames = theader[T_VARIABLES]
        self.metadata = as_map(theader.get(T_METADATA))
        self.var_metadata = as_map(theader.get(T_VMETADATA))

    def signals(self) -> list[str]:
        """
        Variables in this table (a meld does not distinguish aliases).
        """
        return self.signames

    def variables(self) -> list[str]:
        """
        Every variable in this table (the same as signals(); for symmetry
        with WallTableReader).
        """
        return self.signames

    def vmetadata(self, name: str) -> dict[str, Any]:
        """
        Metadata of a variable ({} if it has none).
        """
        return as_map(self.var_metadata.get(name))

    def transform_string(self, name: str) -> str | None:
        """
        The transform a variable's values are read through (an alias's), or
        None.
        """
        if name not in self.indices:
            raise NameError("No variable named %s in table %s" % (name, self.table))
        return as_map(self.indices[name]).get(V_TRANS) or None

    def data(self, signal: str, as_numpy: bool = False) -> Any:
        """
        Data (in this table) associated with a specific variable name, as a
        list or, with as_numpy=True, a numpy array.
        """
        if not signal in self.indices:
            raise NameError("No signal named "+str(signal)+\
                                " found in table "+str(self.table))
        off = self.indices[signal]
        trans = reader_transform(off.get(V_TRANS), signal)
        data = self.reader._block(off, "%s in table %s" % (signal, self.table), variable=True)
        if trans is not None:
            data = trans.apply(data)
        return to_numpy(data) if as_numpy else data

class MeldObjectReader(object):
    """
    Class for reading objects from a meld
    """
    def __init__(self, data, metadata):
        self.data = data
        self.metadata = metadata
