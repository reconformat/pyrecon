# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Reading recon files over HTTP.

A meld is designed to be read remotely (recon-spec CLARIFICATIONS.md section
10): one request for the header, then one ranged request per column or
object. ``HttpRangeFile`` is a read-only, seekable file object over a URL
that does exactly that, so it can be handed to ``MeldReader``::

    from recon import MeldReader
    with MeldReader("https://example.com/results.mld") as meld:
        time = meld.read_table("T1").data("Time")

Readers accept ``http://`` and ``https://`` URLs wherever they accept a file
name. A wall URL is downloaded whole: walls are not laid out for ranged
reads.

Requests use the standard library (``urllib``). To use another HTTP client
(``httpx.Client``, ``requests.Session``, ...) for connection reuse, proxies or
authentication, pass it as ``session``: anything whose
``get(url, headers=...)`` returns a response with ``status_code``,
``headers`` and ``content``.
"""
from __future__ import annotations

import io
import os
import urllib.error
import urllib.request
from typing import Any, Mapping

#: Bytes fetched by the first request. A meld's header usually fits, so
#: opening a meld costs one request.
DEFAULT_PREFETCH = 64 * 1024


def is_url(file: Any) -> bool:
    return isinstance(file, str) and file.startswith(("http://", "https://"))


class HttpRangeFile(io.RawIOBase):
    """
    A read-only, seekable binary file over HTTP, reading with Range requests.

    The first read from the start of the file fetches at least ``prefetch``
    bytes and keeps them; every other read fetches exactly the bytes asked
    for. A server that ignores Range and returns the whole file (status 200)
    is handled too: the whole body is kept and later reads are served from
    it (CLARIFICATIONS.md 10). ``requests`` counts the HTTP requests made.
    """

    def __init__(self, url: str, headers: Mapping[str, str] | None = None,
                 prefetch: int = DEFAULT_PREFETCH, session: Any = None,
                 timeout: float = 30.0) -> None:
        super().__init__()
        self.url = url
        self.headers = dict(headers or {})
        self.prefetch = prefetch
        self.session = session
        self.timeout = timeout
        self.requests = 0
        self.pos = 0
        self.size: int | None = None
        self._cache = b""        # bytes from offset 0 (the prefetched head)
        self._whole: bytes | None = None

    # -- io.RawIOBase
    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self.pos = offset
        elif whence == io.SEEK_CUR:
            self.pos += offset
        elif whence == io.SEEK_END:
            self.pos = self._size() + offset
        else:
            raise ValueError("invalid whence %r" % (whence,))
        if self.pos < 0:
            raise ValueError("negative seek position")
        return self.pos

    def readinto(self, b) -> int:
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)

    def read(self, n: int | None = -1) -> bytes:
        if n is None or n < 0:
            n = max(0, self._size() - self.pos)
        if n == 0:
            return b""
        start, end = self.pos, self.pos + n
        if self._whole is not None:
            data = self._whole[start:end]
        elif end <= len(self._cache):
            data = self._cache[start:end]
        elif start == 0 and not self._cache:
            self._cache = self._get(0, max(n, self.prefetch))
            data = self._cache[:n] if self._whole is None else self._whole[start:end]
        else:
            head = self._cache[start:] if start < len(self._cache) else b""
            rest = self._get(start + len(head), end)
            data = head + rest if self._whole is None else self._whole[start:end]
        self.pos += len(data)
        return data

    def readall(self) -> bytes:
        return self.read(-1)

    # -- HTTP
    def _size(self) -> int:
        if self.size is None and not self._cache and self._whole is None:
            self._cache = self._get(0, self.prefetch)
        if self.size is None:
            raise IOError("Server did not report the size of " + self.url)
        return self.size

    def _get(self, start: int, end: int) -> bytes:
        """Fetch bytes [start, end); returns fewer at the end of the file."""
        self.requests += 1
        headers = {"User-Agent": "pyrecon", **self.headers,
                   "Range": "bytes=%d-%d" % (start, end - 1)}
        if self.session is not None:
            r = self.session.get(self.url, headers=headers)
            status, rheaders, body = r.status_code, r.headers, r.content
        else:
            req = urllib.request.Request(self.url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    status, rheaders, body = r.status, r.headers, r.read()
            except urllib.error.HTTPError as e:
                status, rheaders, body = e.code, e.headers, b""
        if status == 206:
            total = (rheaders.get("Content-Range") or "").rpartition("/")[2]
            if total.isdigit():
                self.size = int(total)
            return body
        if status == 200:
            # The server ignored Range and sent the whole file
            self._whole = body
            self.size = len(body)
            return body[start:end]
        if status == 416:  # range starts beyond the end
            total = (rheaders.get("Content-Range") or "").rpartition("/")[2]
            if total.isdigit():
                self.size = int(total)
            return b""
        raise IOError("HTTP %d reading %s" % (status, self.url))


def open_input(file: Any) -> tuple[Any, bool]:
    """
    Open a reader's input: a file name, path or URL is opened (and should be
    closed by the caller, the second value); a file object is used as is.
    """
    if is_url(file):
        return HttpRangeFile(file), True
    if isinstance(file, (str, os.PathLike)):
        return open(file, "rb"), True
    return file, False
