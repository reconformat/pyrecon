import bz2

import msgpack

def compress(data):
    """
    Helper function to compress data (using bz2)
    """
    c = bz2.BZ2Compressor()
    a = c.compress(data)
    b = c.flush()
    return a+b

def decompress(data):
    """
    Helper function to decompress data (using bz2)
    """
    c = bz2.BZ2Decompressor()
    return c.decompress(data)

class MsgPackSerializer(object):
    def __init__(self, compress=False, single=False):
        """
        Initialize various settings
        """
        self.compress = compress
        self.single = single
    def encode_obj(self, x, verbose=False, uncomp=False):
        """
        Encode an object (uncomp=True means suppress compression)
        """
        try:
            data = msgpack.packb(x, use_single_float=self.single)
            if self.compress and not uncomp:
                data = compress(data)
            return data
        except Exception as e: # pragma: no cover
            print("Exception thrown while trying to pack '"+str(x)+"'")
            if type(x)==list:
                print("  List contains: "+str(type(x[0])))
            raise e
    def encode_vec(self, x, verbose=False, uncomp=False):
        """
        Encode a vector (uncomp=True means suppress compression)
        """
        return self.encode_obj(x, verbose=verbose, uncomp=uncomp)
    def decode_obj(self, fp, length, verbose=False, uncomp=False):
        """
        Decode an object (uncomp=True means suppress decompression)
        """
        data = fp.read(length)
        if self.compress and not uncomp:
            data = decompress(data)
        # Files written by the Python 2 implementation encode strings
        # with the legacy msgpack "raw" type, which decodes as str here.
        # Map keys are not restricted to strings by the format.  Invalid
        # UTF-8 in old files must not stop them opening (2.1.4).
        x = msgpack.unpackb(data, raw=False, strict_map_key=False,
                            unicode_errors="replace")
        return x
    def decode_vec(self, fp, length, verbose=False, uncomp=False):
        """
        Decode a vector (uncomp=True means suppress decompression)
        """
        return self.decode_obj(fp, length=length,
                               verbose=verbose, uncomp=uncomp)
