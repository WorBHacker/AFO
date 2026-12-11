"""A job for a process the hub starts for an agent (D46): when the hub stops it, every process it started goes too,
and all of them together get no more memory than given. On Windows a job of the system; elsewhere (a Mac: the macOS
plan, M1.3г) the process's own session (`Session`) - it is started in one (`start_new_session`), and all it starts is
in it - with its memory measured: the footprint of all in it, as Activity Monitor counts it, every MEMORY_LOOK_S, and
more than given - all of it is killed (Windows refuses the allocation instead: MemoryError).

The process joins the job right after it starts - before its interpreter reaches the script, so before the script
can start one of its own; a session holds it from its first instruction. A terminal's (ВО39) has no memory limit,
takes its program by pid, and is asked how many processes are still in it: what a command started apart from itself
goes on after it, till the terminal goes (hub/pty_win.py; a Mac's terminal holds its `Session`, hub/pty_mac.py).
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import errno
import functools
import os
import signal
import subprocess
import sys
import threading
import time
from ctypes import wintypes

import psutil

JOB_OBJECT_LIMIT_JOB_MEMORY = 0x0200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION = 1
PROCESS_TERMINATE, PROCESS_SET_QUOTA = 0x0001, 0x0100  # what AssignProcessToJobObject wants of a process's handle
MEMORY_LOOK_S = 0.25  # a session's memory measured so often
LOOK_S = 0.02  # how often a stop looks whether a session has ended
RUSAGE_INFO_V2 = 2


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


def _running(process: psutil.Process) -> bool:
    """Still going: an end not yet collected (a zombie) is an end."""
    try:
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def _until_gone(processes: list[psutil.Process], wait_s: float) -> list[psutil.Process]:
    """Those still going after `wait_s` (blocking); none - all have ended."""
    deadline = time.monotonic() + wait_s
    while True:
        left = [p for p in processes if _running(p)]
        if not left or time.monotonic() >= deadline:
            return left
        time.sleep(LOOK_S)


class Session:
    """A process's session and all in it - a program started apart from the shell too (a terminal's, ВО39 on a Mac).
    The session's number is its leader's pid: once nobody is in it, the number may become another session's - from
    then on it holds nothing. Asked from several threads, as a job of Windows: each look reads the processes anew."""

    def __init__(self, sid: int, started: float):
        self.sid = sid
        self._started = started  # the leader's start: what is in the session began after it
        self._empty = False

    def members(self) -> list[psutil.Process]:
        """The processes still going in it."""
        if self._empty:
            return []
        found: dict[int, psutil.Process] = {}
        try:
            leader = psutil.Process(self.sid)
            if abs(leader.create_time() - self._started) > 0.01:  # the number is another process's now
                self._empty = True
                return []
            if _running(leader):  # what left the session (setsid) still ends with it while it is the leader's
                found.update((child.pid, child) for child in leader.children(recursive=True))
        except psutil.Error:
            pass
        for pid in psutil.pids():
            try:
                if os.getsid(pid) != self.sid:
                    continue
                process = psutil.Process(pid)
                if process.create_time() + 0.01 >= self._started and _running(process):
                    found[pid] = process
            except OSError, psutil.Error:
                continue
        if not found:
            self._empty = True
        return list(found.values())

    def active(self) -> int:
        """How many of its processes are still going."""
        return len(self.members())

    def end(self, wait_s: float) -> None:
        """Every process of it ends: told to (HUP, TERM, and CONT for one stopped), killed after `wait_s` (blocking)."""
        members = self.members()
        for process in members:
            for each in (signal.SIGHUP, signal.SIGTERM, signal.SIGCONT):
                with contextlib.suppress(psutil.Error):
                    process.send_signal(each)
        left = _until_gone(members, wait_s)
        for process in left:
            with contextlib.suppress(psutil.Error):
                process.kill()
        _until_gone(left, wait_s)

    def close(self) -> None:
        """Let go of: what is still in it is killed at once, as a closed Windows job kills what is in it."""
        for process in self.members():
            with contextlib.suppress(psutil.Error):
                process.kill()
        self._empty = True


class _Rusage(ctypes.Structure):  # rusage_info_v2, <sys/resource.h>
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(name, ctypes.c_uint64) for name in (
        "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins", "wired_size", "resident_size",
        "phys_footprint", "proc_start_abstime", "proc_exit_abstime", "child_user_time", "child_system_time",
        "child_pkg_idle_wkups", "child_interrupt_wkups", "child_pageins", "child_elapsed_abstime", "diskio_bytesread",
        "diskio_byteswritten")]  # fmt: skip


@functools.cache
def _libproc():
    if sys.platform != "darwin":
        return None
    lib = ctypes.CDLL(ctypes.util.find_library("proc"), use_errno=True)
    lib.proc_pid_rusage.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
    return lib


def footprint(pid: int) -> int:
    """The process's memory, bytes: on a Mac its footprint - what it wrote, compressed or not, as Activity Monitor
    counts it (RSS misses what the system has compressed); elsewhere its RSS. 0 - it cannot be read."""
    lib = _libproc()
    if lib is not None:
        said = _Rusage()
        if lib.proc_pid_rusage(pid, RUSAGE_INFO_V2, ctypes.byref(said)) == 0:
            return int(said.phys_footprint)
    try:
        return psutil.Process(pid).memory_info().rss
    except psutil.Error:
        return 0


class Job:
    """`with Job(memory) as job: job.add(process)`; `kill()` stops every process in it; leaving the block does too.
    `memory_bytes` None - no limit on memory. Asked from several threads (a terminal's: stopped in one while its
    end closes it in another), one at a time: none uses a handle another has just closed. `over_memory` - a session
    killed for taking more than given (on Windows the allocation fails instead)."""

    def __init__(self, memory_bytes: int | None):
        self._handle = None
        self._lock = threading.Lock()
        self._memory = memory_bytes
        self._sessions: list[Session] = []
        self._closed = threading.Event()
        self._watching: threading.Thread | None = None
        self.over_memory = False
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
        """Elsewhere than Windows the process must lead a session of its own (`start_new_session`): one in the hub's
        session is refused - ending its session would end the hub. (M3.3) One that has ended already is taken by its
        number: what it started may still be in its session."""
        if os.name == "nt":
            self.add_handle(process._handle)  # type: ignore[attr-defined]
            return
        try:
            sid = os.getsid(process.pid)
        except ProcessLookupError:  # (M3.3) ended, not yet waited for: a Mac gives no session for it - what it
            sid = process.pid  # started is still in its session, held by its number
        if sid != process.pid:
            raise OSError(errno.EPERM, "the process leads no session of its own: start it with start_new_session")
        try:
            started = psutil.Process(process.pid).create_time()
        except psutil.NoSuchProcess:  # waited for meanwhile: gone
            return
        session = Session(process.pid, started)
        with self._lock:
            self._sessions.append(session)
            if self._memory is not None and self._watching is None:
                self._watching = threading.Thread(target=self._watch, name="job-memory", daemon=True)
                self._watching.start()

    def _watch(self) -> None:
        while not self._closed.wait(MEMORY_LOOK_S):
            with self._lock:
                sessions = list(self._sessions)
            used = sum(footprint(process.pid) for session in sessions for process in session.members())
            if self._memory is not None and used > self._memory:
                self.over_memory = True
                self.kill()
                return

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
        if os.name != "nt":
            with self._lock:
                sessions = list(self._sessions)
            return sum(session.active() for session in sessions)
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
            sessions = list(self._sessions)
        for session in sessions:
            session.close()

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            if self._handle is not None:
                self._kernel32.CloseHandle(self._handle)  # KILL_ON_JOB_CLOSE: whatever still runs goes now
                self._handle = None
            sessions, self._sessions = self._sessions, []
        for session in sessions:  # as KILL_ON_JOB_CLOSE
            session.close()

    def __enter__(self) -> Job:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
