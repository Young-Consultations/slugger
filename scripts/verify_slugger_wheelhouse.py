#!/usr/bin/env python3
"""Source-only candidate: verify the fixed, prepared nested wheel inventory.

Run in trusted preparation before credentials, not in the candidate checkout.
Pins copied from the exact passing Pi nested lock; not an installation tool.
"""
import hashlib
import os
from pathlib import Path
import stat
import sys

WHEELHOUSE = Path("/opt/slugger-wheelhouse")
EXPECTED = {
    "pip-26.3.1-py3-none-any.whl": "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb",
    "setuptools-84.2.1-py3-none-any.whl": "ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2",
    "wheel-0.48.0-py3-none-any.whl": "3217dcc807155e45db462d7ef2431f5ddda0d7273b700d05a67b271ceb1287ab",
    "pytest-9.0.3-py3-none-any.whl": "2c5efc453d45394fdd706ade797c0a81091eccd1d6e4bccfcd476e2b8e0ab5d9",
    "iniconfig-2.3.0-py3-none-any.whl": "f631c04d2c48c52b84d0d0549c99ff3859c98df65b3101406327ecc7d53fbf12",
    "packaging-25.0-py3-none-any.whl": "29572ef2b1f17581046b3a2227d5c611fb25ec70ca1ba8554b24b0e69331a484",
    "pluggy-1.6.0-py3-none-any.whl": "e920276dd6813095e9377c0bc5566d94c932c33b27a3e3945d8389c374dd4746",
    "pygments-2.20.0-py3-none-any.whl": "81a9e26dd42fd28a23a2d169d86d7ac03b46e2f8b59ed4698fb4785f946d0176",
}
MAX_WHEEL_BYTES = 32 * 1024 * 1024


def verify():
    for path in (WHEELHOUSE.parent, WHEELHOUSE):
        mode = path.lstat()
        if not stat.S_ISDIR(mode.st_mode) or mode.st_uid != 0 or mode.st_mode & 0o022:
            raise ValueError("directory protection")
    paths = list(WHEELHOUSE.iterdir())
    names = {path.name.lower() for path in paths}
    if len(paths) != len(EXPECTED) or names != EXPECTED.keys():
        raise ValueError("wheel inventory")
    for path in paths:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("wheel file type")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            actual = os.fstat(stream.fileno())
            if ((actual.st_dev, actual.st_ino) != (before.st_dev, before.st_ino)
                    or not stat.S_ISREG(actual.st_mode)
                    or actual.st_uid != 0 or actual.st_nlink != 1
                    or actual.st_mode & 0o022 or not 0 < actual.st_size <= MAX_WHEEL_BYTES):
                raise ValueError("wheel file protection")
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != EXPECTED[path.name.lower()]:
                raise ValueError("wheel digest")


if __name__ == "__main__":
    try:
        verify()
    except (OSError, ValueError):
        sys.exit("SLUGGER_WHEELHOUSE_HOLD")
    print("SLUGGER_WHEELHOUSE_VERIFIED count=8")
