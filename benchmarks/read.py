# SPDX-License-Identifier: MIT
# Copyright (c) 2026 CAE Tech Limited
"""
Time reading every variable of a wall or meld (path or URL).

    python benchmarks/read.py tests/fullRobot.mld
    python benchmarks/read.py ../jrecon/src/test/resources/samples/test.wll
"""
import sys
import time

from recon import MeldReader, WallReader
from recon.dump import detect_format
from recon.remote import open_input


def main(path: str) -> None:
    fp, close = open_input(path)
    reader = WallReader(fp) if detect_format(fp) == "wall" else MeldReader(fp)
    total = 0
    start = time.perf_counter()
    for name in reader.tables():
        t = reader.read_table(name)
        names = t.variables() if hasattr(t, "variables") else t.signals()
        first = time.perf_counter()
        for i, v in enumerate(names):
            total += len(t.data(v))
            if i == 0:
                first = time.perf_counter() - first
        print("table %s: %d variables, first %.3f s" % (name, len(names), first))
    print("%d values in %.2f s" % (total, time.perf_counter() - start))
    if close:
        fp.close()


if __name__ == "__main__":
    for arg in sys.argv[1:] or ["tests/fullRobot.mld"]:
        main(arg)
