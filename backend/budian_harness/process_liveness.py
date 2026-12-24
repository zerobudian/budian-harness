"""Portable process-liveness probe.

``os.kill(pid, 0)`` is *not* a liveness probe on Windows: CPython maps every
signal other than CTRL_C_EVENT/CTRL_BREAK_EVENT to ``TerminateProcess``, so
``os.kill(parent_pid, 0)`` terminates the very process we are watching.  This
module keeps the POSIX implementation and uses a non-destructive Win32 probe
(OpenProcess + WaitForSingleObject/GetExitCodeProcess + CloseHandle) on
Windows.
"""

from __future__ import annotations

import ctypes
import os
import sys

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
WAIT_FAILED = 0xFFFFFFFF

ERROR_ACCESS_DENIED = 5
ERROR_INVALID_PARAMETER = 87
ERROR_NOT_FOUND = 1168

_WIN32_MODULES: dict[str, object] = {}


def _windows_kernel32():
    """Load kernel32 with explicit prototypes (cached per process)."""

    cached = _WIN32_MODULES.get("kernel32")
    if cached is not None:
        return cached
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = wintypes.DWORD
    _WIN32_MODULES["kernel32"] = kernel32
    return kernel32


def _windows_last_error(kernel32: object) -> int:
    getter = getattr(kernel32, "GetLastError", None)
    if callable(getter):
        try:
            return int(getter())
        except Exception:
            pass
    try:
        return int(ctypes.get_last_error())
    except Exception:
        return 0


def _windows_process_alive(pid: int, kernel32: object | None = None) -> bool:
    """Non-destructive Windows liveness check.

    ``OpenProcess`` failure with ERROR_ACCESS_DENIED means the process exists
    but belongs to another security context; ERROR_INVALID_PARAMETER means it
    does not exist.  A live handle is checked with both WaitForSingleObject(0)
    and GetExitCodeProcess(STILL_ACTIVE).
    """

    if kernel32 is None:
        kernel32 = _windows_kernel32()
    handle = kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
    )
    if not handle:
        error = _windows_last_error(kernel32)
        if error == ERROR_ACCESS_DENIED:
            return True
        if error in {ERROR_INVALID_PARAMETER, ERROR_NOT_FOUND}:
            return False
        # Any other failure leaves the process state unknown; treat it as
        # alive so callers never signal/terminate a possibly running process.
        return True
    try:
        wait = kernel32.WaitForSingleObject(handle, 0)
        if wait == WAIT_TIMEOUT:
            return True
        if wait == WAIT_OBJECT_0:
            return False
        # WAIT_FAILED (or an unexpected wait result): fall back to the exit
        # code, which is STILL_ACTIVE (259) while the process is running.
        exit_code = ctypes.c_ulong(0)
        try:
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        except Exception:
            ok = 0
        if not ok:
            return True
        return int(exit_code.value) == STILL_ACTIVE
    finally:
        try:
            kernel32.CloseHandle(handle)
        except Exception:
            pass


def _posix_process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # EPERM: the process exists, it just belongs to another user.
        return True
    except OSError:
        return False
    return True


def process_alive(
    pid: int | None, *, platform: str | None = None
) -> bool:
    """Return True when ``pid`` identifies a currently existing process.

    ``platform`` defaults to ``sys.platform`` and exists so the Windows branch
    can be exercised with mocks on POSIX hosts.
    """

    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if (platform or sys.platform) == "win32":
        try:
            return _windows_process_alive(pid)
        except Exception:
            # Never fall back to os.kill on Windows: it terminates processes.
            # An unknown probe result is treated as alive (do not signal).
            return True
    return _posix_process_alive(pid)
