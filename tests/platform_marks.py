"""Marks for tests that only mean something on Windows (review: the Linux results stay readable).

`windows_only`: Windows path rules (case does not matter, drive letters, backslashes) or a Recycle Bin.
`not_as_root`: a read-only file; the root user can still write it, so the test proves nothing there.
"""
import os
import sys

import pytest

windows_only = pytest.mark.skipif(sys.platform != "win32",
                                  reason="Windows path rules (case, drive letters) or the Recycle Bin")
not_as_root = pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0,
                                 reason="root can write read-only files")
