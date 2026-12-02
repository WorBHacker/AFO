"""A Windows job for a process the hub starts for an agent (D46): when the hub stops it, every process it started goes
too, and all of them together get no more memory than given. Elsewhere than Windows it does nothing and the process
runs as it would.

The process joins the job right after it starts - before its interpreter reaches the script, so before the script
can start one of its own. A terminal's (ВО39) has no memory limit, takes its program by pid, and is asked how many
processes are still in it: what a command started apart from itself goes on after it, till the terminal goes.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading
from ctypes import wintypes

JOB_OBJECT_LIMIT_JOB_MEMORY = 0x0200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
PROCESS_TERMINATE, PROCESS_SET_QUOTA = 0x0001, 0x0100  # what AssignProcessToJobObject wants of a process's handle


class _Basic(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _Io(ctypes.Structure):  # IO_COUNTERS: operations, then bytes - read, written, other
    _fields_ = [(f"{kind}{unit}", ctypes.c_ulonglong) for unit in ("Ops", "Bytes") for kind in ("R", "W", "O")]


class _Extended(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _Basic),
        ("IoInfo", _Io),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class Job:
    """`with Job(memory) as job: job.add(process)`; `kill()` stops every process in it; leaving the block does too.
    `memory_bytes` None - no limit on memory. Asked from several threads (a terminal's: stopped in one while its
    end closes it in another), one at a time: none uses a handle another has just closed."""

    def __init__(self, memory_bytes: int | None):
        self._handle = None
        self._lock = threading.Lock()
        if os.name != "nt":
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.QueryInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
                                                       wintypes.LPVOID)  # fmt: skip
        self._kernel32 = kernel32
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _Extended()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if memory_bytes is not None:
            limits.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_JOB_MEMORY
            limits.JobMemoryLimit = memory_bytes
        if not kernel32.SetInformationJobObject(handle, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits),
                                                ctypes.sizeof(limits)):  # fmt: skip
            error = ctypes.get_last_error()
            kernel32.CloseHandle(handle)
            raise ctypes.WinError(error)
        self._handle = handle

    def add(self, process: subprocess.Popen) -> None:
        self.add_handle(process._handle)  # type: ignore[attr-defined]

    def add_handle(self, handle: int) -> None:
        """A process by its handle - one started suspended, so that nothing it starts escapes (appcontainer.run)."""
        with self._lock:
            if self._handle is not None and not self._kernel32.AssignProcessToJobObject(self._handle, handle):
                raise ctypes.WinError(ctypes.get_last_error())

    def add_pid(self, pid: int) -> None:
        """A process that runs already, by its pid (a terminal's: its console started it). OSError - it has ended, or
        is not this user's to take."""
        if self._handle is None:
            return
        handle = self._kernel32.OpenProcess(PROCESS_TERMINATE | PROCESS_SET_QUOTA, False, pid)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self.add_handle(handle)
        finally:
            self._kernel32.CloseHandle(handle)

    def active(self) -> int:
        """How many processes are in the job now; 0 - none, or it is closed, or cannot be asked."""
        said = _Accounting()
        with self._lock:
            if self._handle is None or not self._kernel32.QueryInformationJobObject(
                    self._handle, JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION, ctypes.byref(said), ctypes.sizeof(said),
                    None):  # fmt: skip
                return 0
        return int(said.ActiveProcesses)

    def kill(self) -> None:
        with self._lock:
            if self._handle is not None:
                self._kernel32.TerminateJobObject(self._handle, 1)

    def close(self) -> None:
        with self._lock:
            if self._handle is not None:
                self._kernel32.CloseHandle(self._handle)  # KILL_ON_JOB_CLOSE: whatever still runs goes now
                self._handle = None

    def __enter__(self) -> Job:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
