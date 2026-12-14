"""Read a file straight from the drive, past the operating system's file cache (Windows: FILE_FLAG_NO_BUFFERING).

The export's "Verify files after copying" reads each copy back to compare it with its source. A normal read right after
the write is usually answered from memory, which would say nothing about what is on the drive; this one asks the drive.

  hash_file(path, factory, check, chunk) -> (size, hexdigest) or None
      None = it cannot be done here (not Windows, the file system or drive refuses unbuffered reads, ...): the caller
      reads the file normally and must not claim the copy was read from the drive. `check()` is called before each
      chunk and may raise to stop (a cancel).
"""
from __future__ import annotations

import ctypes
import mmap
import sys
from ctypes import wintypes

GENERIC_READ = 0x80000000
FILE_SHARE_READ, FILE_SHARE_WRITE = 1, 2
OPEN_EXISTING = 3
FILE_FLAG_NO_BUFFERING, FILE_FLAG_SEQUENTIAL_SCAN = 0x20000000, 0x08000000
INVALID_HANDLE = ctypes.c_void_p(-1).value

_k: list = []


def _kernel():
    if not _k:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.HANDLE]
        k.ReadFile.restype = wintypes.BOOL
        k.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                               ctypes.c_void_p]
        k.CloseHandle.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        _k.append(k)
    return _k[0]


def hash_file(path, factory, check, chunk: int):
    """`chunk` must be a multiple of the sector size (the export uses 1 MiB); the buffer is page-aligned (mmap)."""
    if sys.platform != "win32":
        return None
    try:
        k = _kernel()
        h = k.CreateFileW(str(path), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING,
                          FILE_FLAG_NO_BUFFERING | FILE_FLAG_SEQUENTIAL_SCAN, None)
        if h in (None, INVALID_HANDLE):
            return None
        view = None
        buf = None
        try:
            buf = mmap.mmap(-1, chunk)
            view = ctypes.c_char.from_buffer(buf)
            addr = ctypes.addressof(view)
            digest, total = factory(), 0
            while True:
                check()
                got = wintypes.DWORD(0)
                if not k.ReadFile(h, addr, chunk, ctypes.byref(got), None):
                    return None                  # e.g. ERROR_INVALID_PARAMETER: unbuffered reads are not possible here
                if got.value == 0:
                    break
                digest.update(memoryview(buf)[:got.value])
                total += got.value
            return total, digest.hexdigest()
        finally:
            k.CloseHandle(h)
            del view
            if buf is not None:
                buf.close()
    except (OSError, AttributeError, ValueError, BufferError, ctypes.ArgumentError):
        return None
