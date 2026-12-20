# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""P7: reading melds (and walls) over HTTP from an in-process server."""
import http.server
import os
import re
import threading

import pytest

from recon import HttpRangeFile, MeldReader, MeldWriter, WallReader, dump
from recon.cli import main
from test_wall import write_wall

DATA = os.path.dirname(__file__)


class Handler(http.server.BaseHTTPRequestHandler):
    files = {}          # path -> bytes
    honour_range = True
    log = []            # (path, range header)

    def do_GET(self):
        rng = self.headers.get("Range")
        type(self).log.append((self.path, rng))
        body = self.files.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        m = re.fullmatch(r"bytes=(\d+)-(\d+)", rng or "")
        if m and self.honour_range:
            start, end = int(m.group(1)), int(m.group(2))
            if start >= len(body):
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % len(body))
                self.end_headers()
                return
            end = min(end, len(body) - 1)
            part = body[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, len(body)))
        else:
            part = body
            self.send_response(200)
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        self.wfile.write(part)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    Handler.files, Handler.log, Handler.honour_range = {}, [], True
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield "http://127.0.0.1:%d" % srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def serve(path, data):
    Handler.files[path] = data


def robot():
    with open(os.path.join(DATA, "fullRobot.mld"), "rb") as fp:
        return fp.read()


def test_meld_by_url_reads_only_what_it_needs(server):
    data = robot()
    serve("/robot.mld", data)
    url = server + "/robot.mld"
    with MeldReader(url) as meld:
        opened = len(Handler.log)
        t = meld.read_table("T2")
        names = t.signals()[:5]
        remote = {n: t.data(n) for n in names}
        per_column = (len(Handler.log) - opened) / len(names)
        fp = meld.fp
    assert per_column == 1
    # Opening fetched the 64 KiB head, plus the rest of a larger header
    assert opened <= 2
    assert fp.size == len(data)
    with MeldReader(os.path.join(DATA, "fullRobot.mld")) as local:
        lt = local.read_table("T2")
        assert remote == {n: lt.data(n) for n in names}


def test_small_meld_takes_one_request(server, out):
    path = os.path.join(out, "m.mld")
    with MeldWriter(path, compression=True) as meld:
        t = meld.add_table("T")
        t.add_signal("x")
        t.add_alias("y", "x", "aff(2,0)")
        meld.finalize()
        t.write("x", [1.0, 2.0])
    with open(path, "rb") as fp:
        serve("/m.mld", fp.read())
    with MeldReader(server + "/m.mld") as meld:
        assert len(Handler.log) == 1
        assert meld.read_table("T").data("y") == [2.0, 4.0]
    assert len(Handler.log) == 1  # the whole file fitted in the first (prefetch) request


def test_server_that_ignores_range(server):
    Handler.honour_range = False
    serve("/robot.mld", robot())
    with MeldReader(server + "/robot.mld") as meld:
        t = meld.read_table("T1")
        for name in t.signals()[:10]:
            t.data(name)
    assert len(Handler.log) == 1  # the whole file came back once and was kept


def test_wall_by_url_is_fetched_whole(server, out):
    write_wall(out)
    with open(os.path.join(out, "sample.wll"), "rb") as fp:
        serve("/s.wll", fp.read())
    with WallReader(server + "/s.wll") as wall:
        assert wall.read_table("T1").data("time") == [0.0, 1.0, 2.0]
    assert len(Handler.log) <= 2


def test_dump_and_cli_take_urls(server, out, capsys):
    write_wall(out)
    with open(os.path.join(out, "sample.wll"), "rb") as fp:
        serve("/s.wll", fp.read())
    assert dump(server + "/s.wll") == dump(os.path.join(out, "sample.wll"))
    serve("/robot.mld", robot())
    assert main(["info", server + "/robot.mld"]) == 0
    assert "table T2: 3135 variables" in capsys.readouterr().out


def test_missing_url(server):
    with pytest.raises(IOError, match="404"):
        MeldReader(server + "/nope.mld")


def test_range_file_seek_read_and_eof(server):
    serve("/b", bytes(range(256)) * 10)
    f = HttpRangeFile(server + "/b", prefetch=16)
    assert f.read(4) == bytes([0, 1, 2, 3])
    f.seek(-3, 2)
    assert f.tell() == 2557 and f.read(10) == bytes([253, 254, 255])
    assert f.read(5) == b""
    f.seek(100)
    assert f.read(3) == bytes([100, 101, 102])
    f.seek(10)
    assert f.read(10) == bytes(range(10, 20))  # 6 from the cached head, 4 fetched


def test_session_is_used(server):
    serve("/robot.mld", robot())
    calls = []

    class Session:
        def get(self, url, headers):
            import urllib.request
            calls.append(headers["Range"])
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers)) as r:
                class R:
                    status_code, headers, content = r.status, r.headers, r.read()
                return R

    f = HttpRangeFile(server + "/robot.mld", session=Session())
    with MeldReader(f) as meld:
        meld.read_table("T1").data("Time")
    assert calls and all(c.startswith("bytes=") for c in calls)
