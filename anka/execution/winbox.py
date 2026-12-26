# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The sandbox on Windows: an AppContainer without any capability of Windows, in a job.

Such a process reaches only what an ACL names its container for, and Windows gives the network
to nobody without a capability. So nothing has to be forbidden: Anka names the container in the
ACLs of the scratch folder and of Python, and nowhere else. On top, the token is restricted, which
closes the user's part of the registry, where keys set with ``setx`` are. No administrator needed.

ACLs of Python's folders are changed back when Anka ends. A journal written before each change
lets the next start do it when Anka was killed.
"""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

from anka.workspace import config_root

READ = 0x001200A9  # Read, list and start; what "RX" is in icacls.
CHANGE = 0x001301BF  # Read, write and delete, but not the rights themselves ("M").
MAX_PYTHON_FILES = 60_000  # Naming the container in each takes about 0.2 seconds per thousand.
SELF_TEST_SECONDS = 86_400
_ALLOWED, _DENIED = 0, 1
_INHERITED = 0x10
_FOR_CHILDREN = 0x03  # Files and folders made inside get it too.
_ALL_CONTAINERS = "S-1-15-2-1"
_MAX_ACL = 65_535
_INVALID = ctypes.c_void_p(-1).value

# For Python inside the container. What Windows refuses there without need, and tools stumble on.
HELP = r"""import importlib.machinery
import importlib.util
import os
import sys

import _winapi

HERE = os.path.dirname(os.path.abspath(__file__))
real_mkdir, real_stat = os.mkdir, os.stat


def mkdir(path, mode=0o777, *rest, **named):
    # "Only for me" leaves out the container, so the program could not enter its own folder.
    return real_mkdir(path, 0o777 if mode == 0o700 else mode, *rest, **named)


def stat(path, *rest, **named):
    # Folders above the project are closed. Tools look there for settings, and expect "none".
    try:
        return real_stat(path, *rest, **named)
    except PermissionError:
        raise FileNotFoundError(2, "Not visible in the sandbox", path) from None


def rights():
    # Without them, a pipe can be written to by its owner, which a restricted token never is.
    import ctypes

    class Attributes(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("rights", ctypes.c_void_p), ("inherit", ctypes.c_int)]

    if not kept:
        made = Attributes(ctypes.sizeof(Attributes), None, 0)
        convert = ctypes.WinDLL("advapi32").ConvertStringSecurityDescriptorToSecurityDescriptorW
        text = ctypes.c_wchar_p(os.environ.get("ANKA_SANDBOX_RIGHTS", ""))
        convert(text, 1, ctypes.byref(made, Attributes.rights.offset), None)
        kept.append(made)
    return ctypes.addressof(kept[0])


kept = []
make_pipe = _winapi.CreateNamedPipe


def local(real):
    # The only pipes a container may make are its own.
    start = "\\\\.\\pipe\\"

    def call(name, *rest):
        if isinstance(name, str) and name.startswith(start) and name[9:14] != "LOCAL":
            name = start + "LOCAL\\" + name[9:]
        if real is make_pipe and not rest[-1]:
            rest = (*rest[:-1], rights())
        return real(name, *rest)

    return call


os.mkdir, os.stat = mkdir, stat
for name in ("CreateFile", "CreateNamedPipe", "WaitNamedPipe"):
    setattr(_winapi, name, local(getattr(_winapi, name)))
try:
    os.close(os.open(os.devnull, os.O_RDWR))
except OSError:  # Windows Server keeps it closed.
    os.devnull = os.path.join(HERE, "nothing")
# What stands before this folder has had its turn: the line trace calls this file itself.
places = [os.path.abspath(path) for path in sys.path]
others = sys.path[places.index(HERE) + 1 :] if HERE in places else []
spec = importlib.machinery.PathFinder.find_spec("sitecustomize", others)
if spec is not None and spec.loader is not None:
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
"""


class SandboxError(RuntimeError):
    """The sandbox could not be set up, so the command did not run."""


def new_package(name: str) -> bytes:
    """Register a container and return its identity; Windows starts none it does not know.

    The name must be random, so that nothing on the disk names the container yet.
    """
    sid, library = ctypes.c_void_p(), _dll("userenv")
    result = library.CreateAppContainerProfile(name, name, name, None, 0, ctypes.byref(sid))
    if result < 0:
        raise SandboxError(f"Windows made no container: {result & 0xFFFFFFFF:#x}")
    try:
        return ctypes.string_at(sid, 8 + 4 * ctypes.string_at(sid, 2)[1])
    finally:
        _dll("advapi32").FreeSid(sid)


def forget_package(name: str) -> None:
    """Remove the container's own folder and its keys in the registry."""
    _dll("userenv").DeleteAppContainerProfile(name)


# What opens a file for our containers: a capability only Anka knows, and a name of nobody. Windows
# asks for the first because of the container, and for the second because of the restricted token.
Key = Tuple[bytes, ...]


def new_key() -> Key:
    return (
        struct.pack("<BB6s10I", 1, 10, b"\0\0\0\0\0\x0f", 3, 1024, *_words(8)),
        struct.pack("<BB6s5I", 1, 5, b"\0\0\0\0\0\x05", 21, *_words(4)),
    )


def _words(count: int) -> Tuple[int, ...]:
    return struct.unpack(f"<{count}I", secrets.token_bytes(4 * count))


def sid_text(sid: bytes) -> str:
    count = sid[1]
    parts = struct.unpack(f"<{count}I", sid[8 : 8 + 4 * count])
    return "-".join(["S", "1", str(int.from_bytes(sid[2:8], "big")), *map(str, parts)])


def sid_bytes(text: str) -> bytes:
    _s, _revision, authority, *parts = text.split("-")
    return struct.pack(
        f"<BB6s{len(parts)}I", 1, len(parts), int(authority).to_bytes(6, "big"), *map(int, parts)
    )


class _SecurityCapabilities(ctypes.Structure):
    _fields_ = [
        ("AppContainerSid", ctypes.c_void_p),
        ("Capabilities", ctypes.c_void_p),
        ("CapabilityCount", ctypes.c_uint32),
        ("Reserved", ctypes.c_uint32),
    ]


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", ctypes.c_uint32)]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        *((name, ctypes.c_uint32) for name in ("x", "y", "w", "h", "cw", "ch", "fill", "flags")),
        ("wShowWindow", ctypes.c_uint16),
        ("cbReserved2", ctypes.c_uint16),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", ctypes.c_void_p),
        ("hStdOutput", ctypes.c_void_p),
        ("hStdError", ctypes.c_void_p),
        ("lpAttributeList", ctypes.c_void_p),
    ]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", ctypes.c_void_p),
        ("hThread", ctypes.c_void_p),
        ("pid", ctypes.c_uint32),
        ("tid", ctypes.c_uint32),
    ]


class _Limits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


_LIBRARIES: Dict[str, Any] = {}


def _dll(name: str) -> Any:
    if name not in _LIBRARIES:
        # Not shared with other modules, whose argument types would win.
        library = ctypes.WinDLL(name, use_last_error=True)  # type: ignore[attr-defined]
        pointer, number = ctypes.c_void_p, ctypes.c_uint32
        shapes: Dict[str, Tuple[Any, List[Any]]] = (
            {
                "CreateFileW": (
                    pointer,
                    [ctypes.c_wchar_p, number, number, pointer, number, number, pointer],
                ),
                "CloseHandle": (ctypes.c_int, [pointer]),
                "GetFileInformationByHandle": (ctypes.c_int, [pointer, pointer]),
                "CreateMutexW": (pointer, [pointer, ctypes.c_int, ctypes.c_wchar_p]),
                "ReleaseMutex": (ctypes.c_int, [pointer]),
                "CreateJobObjectW": (pointer, [pointer, ctypes.c_wchar_p]),
                "SetInformationJobObject": (ctypes.c_int, [pointer, ctypes.c_int, pointer, number]),
                "TerminateJobObject": (ctypes.c_int, [pointer, number]),
                "WaitForSingleObject": (number, [pointer, number]),
                "GetExitCodeProcess": (ctypes.c_int, [pointer, pointer]),
                "InitializeProcThreadAttributeList": (
                    ctypes.c_int,
                    [pointer, number, number, pointer],
                ),
                "UpdateProcThreadAttribute": (
                    ctypes.c_int,
                    [
                        pointer,
                        number,
                        ctypes.c_size_t,
                        pointer,
                        ctypes.c_size_t,
                        pointer,
                        pointer,
                    ],
                ),
                "DeleteProcThreadAttributeList": (None, [pointer]),
            }
            if name == "kernel32"
            else {
                "CreateAppContainerProfile": (
                    ctypes.c_long,
                    [ctypes.c_wchar_p] * 3 + [pointer, number, pointer],
                ),
                "DeleteAppContainerProfile": (ctypes.c_long, [ctypes.c_wchar_p]),
            }
            if name == "userenv"
            else {
                "FreeSid": (pointer, [pointer]),
                "GetKernelObjectSecurity": (
                    ctypes.c_int,
                    [pointer, number, pointer, number, pointer],
                ),
                "SetKernelObjectSecurity": (ctypes.c_int, [pointer, number, pointer]),
                "OpenProcessToken": (ctypes.c_int, [pointer, number, pointer]),
                "GetTokenInformation": (
                    ctypes.c_int,
                    [pointer, ctypes.c_int, pointer, number, pointer],
                ),
                "SetTokenInformation": (ctypes.c_int, [pointer, ctypes.c_int, pointer, number]),
                "CreateRestrictedToken": (
                    ctypes.c_int,
                    [pointer, number, number, pointer, number, pointer, number, pointer, pointer],
                ),
                "CreateProcessAsUserW": (
                    ctypes.c_int,
                    [
                        pointer,
                        ctypes.c_wchar_p,
                        pointer,
                        pointer,
                        pointer,
                        ctypes.c_int,
                        number,
                        pointer,
                        ctypes.c_wchar_p,
                        pointer,
                        pointer,
                    ],
                ),
            }
        )
        for function, (result, arguments) in shapes.items():
            getattr(library, function).restype = result
            getattr(library, function).argtypes = arguments
        _LIBRARIES[name] = library
    return _LIBRARIES[name]


def _failure(what: str) -> OSError:
    return ctypes.WinError(ctypes.get_last_error(), what)  # type: ignore[attr-defined]


def _long(path: Path) -> str:
    text = str(path)
    if text.startswith("\\\\"):
        return text if text.startswith("\\\\?\\") else "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


class _Opened:
    """The file or folder itself, never what a link in its place leads to."""

    def __init__(self, path: Path, change: bool) -> None:
        access = 0x00020000 | (0x00040000 if change else 0)  # READ_CONTROL, WRITE_DAC
        self.kernel = _dll("kernel32")
        self.handle = self.kernel.CreateFileW(_long(path), access, 7, None, 3, 0x02200000, None)
        if self.handle in (None, _INVALID):
            raise _failure(str(path))

    def __enter__(self) -> Any:
        return self.handle

    def __exit__(self, *_exc: object) -> None:
        self.kernel.CloseHandle(self.handle)


def _read_acl(handle: Any) -> Tuple[int, int, Optional[List[bytes]]]:
    """Return the control bits, the ACL's revision and its entries (None: everybody may all)."""
    security, needed = _dll("advapi32"), ctypes.c_uint32()
    buffer = ctypes.create_string_buffer(_MAX_ACL + 1024)
    if not security.GetKernelObjectSecurity(handle, 4, buffer, len(buffer), ctypes.byref(needed)):
        raise _failure("reading an ACL")
    raw = buffer.raw[: needed.value or len(buffer)]
    control = struct.unpack_from("<H", raw, 2)[0]
    offset = struct.unpack_from("<I", raw, 16)[0]
    if not control & 0x0004 or not offset:
        return control, 2, None
    revision, _zero, _size, count = struct.unpack_from("<BBHH", raw, offset)
    entries, at = [], offset + 8
    for _index in range(count):
        size = struct.unpack_from("<H", raw, at + 2)[0]
        entries.append(raw[at : at + size])
        at += size
    return control, revision, entries


def _write_acl(handle: Any, control: int, revision: int, entries: List[bytes]) -> None:
    size = 8 + sum(map(len, entries))
    if size > _MAX_ACL:
        raise SandboxError("an ACL has no room for another entry")
    keep = 0x8004 | (control & 0x1400)  # Whether it takes over entries from the folder above.
    if control & 0x0400:
        keep |= 0x0100
    descriptor = struct.pack("<BBHIIII", 1, 0, keep, 0, 0, 0, 20)
    descriptor += struct.pack("<BBHHH", revision, 0, size, len(entries), 0) + b"".join(entries)
    if not _dll("advapi32").SetKernelObjectSecurity(handle, 4, descriptor):
        raise _failure("writing an ACL")


def _entry(sid: bytes, mask: int, folder: bool) -> bytes:
    return struct.pack("<BBHI", _ALLOWED, _FOR_CHILDREN if folder else 0, 8 + len(sid), mask) + sid


def _names(handle: Any) -> int:
    """How many hard links lead to a file."""
    facts = (ctypes.c_uint32 * 13)()
    if not _dll("kernel32").GetFileInformationByHandle(handle, facts):
        raise _failure("reading a file")
    return int(facts[10])


def add_right(path: Path, key: Key, mask: int, folder: bool) -> None:
    """Name the container in the ACL of one file or folder; nothing below it is changed."""
    wanted = [_entry(sid, mask, folder) for sid in key]
    with _Opened(path, change=True) as handle:
        control, revision, entries = _read_acl(handle)
        if entries is None:
            raise SandboxError(f"{path} has no ACL")
        known = {old[4:] for old in entries if old[0] == _ALLOWED}
        wanted = [entry for entry in wanted if entry[4:] not in known]
        if not wanted:
            return
        if mask != READ and not folder and _names(handle) != 1:
            return  # A file that has another name elsewhere is not the project's alone.
        # What is refused comes first, what is taken over from above last.
        place = 0
        while (
            place < len(entries)
            and entries[place][0] in (_DENIED, 6)
            and not entries[place][1] & _INHERITED
        ):
            place += 1
        _write_acl(handle, control, revision, [*entries[:place], *wanted, *entries[place:]])


def remove_right(path: Path, key: Key) -> bool:
    """Take every entry of the container out again; return whether there was one."""
    with _Opened(path, change=True) as handle:
        control, revision, entries = _read_acl(handle)
        kept = [entry for entry in entries or [] if entry[8:] not in key]
        if entries is None or len(kept) == len(entries):
            return False
        _write_acl(handle, control, revision, kept)
    return True


def acl_of(path: Path) -> Tuple[int, int, Optional[List[bytes]]]:
    with _Opened(path, change=False) as handle:
        return _read_acl(handle)


def is_link(entry: Any) -> bool:
    """Links and junctions lead somewhere else, so they are left alone."""
    return bool(getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400)


def tree(root: Path) -> Iterator[Tuple[Path, bool]]:
    """The folder and what is in it, with whether each is a folder; no links."""
    yield root, True
    level = [_long(root)]
    while level:
        folder = level.pop()
        try:
            with os.scandir(folder) as listing:
                entries = [entry for entry in listing if not is_link(entry)]
        except OSError:  # Gone, or closed to this user as well.
            continue
        for entry in entries:
            is_folder = entry.is_dir(follow_symlinks=False)
            yield Path(entry.path), is_folder
            if is_folder:
                level.append(entry.path)


def _sid_at(address: int) -> bytes:
    return ctypes.string_at(address, 8 + 4 * ctypes.string_at(address, 2)[1])


def _who(token: Any, session: bool = False) -> bytes:
    """The SID of the user, or of their session, which owns the windows and the like."""
    buffer, size = ctypes.create_string_buffer(1024), ctypes.c_uint32()
    kind, offset = (28, ctypes.sizeof(ctypes.c_void_p)) if session else (1, 0)
    if not _dll("advapi32").GetTokenInformation(token, kind, buffer, 1024, ctypes.byref(size)):
        raise _failure("reading the rights of this process")
    return _sid_at(ctypes.c_void_p.from_buffer(buffer, offset).value or 0)


@contextmanager
def _own_token() -> Iterator[Any]:
    token = ctypes.c_void_p()
    if not _dll("advapi32").OpenProcessToken(ctypes.c_void_p(-1), 0x008B, ctypes.byref(token)):
        raise _failure("reading the rights of this process")
    try:
        yield token
    finally:
        _dll("kernel32").CloseHandle(token)


@contextmanager
def _restricted_token(own: Sequence[bytes]) -> Iterator[Any]:
    """This user's token, but it opens only what Users, everybody, or ``own`` may open as well.

    What only the user may open, such as their part of the registry, stays closed.
    """
    security, token = _dll("advapi32"), ctypes.c_void_p()
    with _own_token() as mine:
        user, session = _who(mine), _who(mine, session=True)
        opening = [sid_bytes("S-1-1-0"), sid_bytes("S-1-5-32-545"), session, *own]
        buffers = [ctypes.create_string_buffer(item, len(item)) for item in opening]
        named = (_SidAndAttributes * len(buffers))()
        for index, item in enumerate(buffers):
            named[index].Sid = ctypes.addressof(item)
        if not security.CreateRestrictedToken(
            mine, 0, 0, None, 0, None, len(named), named, ctypes.byref(token)
        ):
            raise _failure("restricting the rights")
    try:
        # For what the program makes in memory: its own processes must be able to share it.
        entries = b"".join(_entry(sid, 0x10000000, False) for sid in (user, session, *own))
        acl = struct.pack("<BBHHH", 2, 0, 8 + len(entries), 2 + len(own), 0) + entries
        kept = ctypes.create_string_buffer(acl, len(acl))
        pointer = ctypes.c_void_p(ctypes.addressof(kept))
        if not security.SetTokenInformation(
            token, 6, ctypes.byref(pointer), ctypes.sizeof(pointer)
        ):
            raise _failure("restricting the rights")
        yield token
    finally:
        _dll("kernel32").CloseHandle(token)


class Contained:
    """A process in the container and in a job of its own, from its first moment."""

    def __init__(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Dict[str, str],
        package: bytes,
        keys: Sequence[Key],
        stdin: Any,
        stdout: Any,
        processes: int = 256,
    ) -> None:
        import msvcrt

        self.returncode: Optional[int] = None
        self._kernel = kernel = _dll("kernel32")
        self._process: Any = None
        self._job = kernel.CreateJobObjectW(None, None)
        if not self._job:
            raise _failure("creating a job")
        try:
            limits = _Limits()
            limits.LimitFlags = 0x2000 | 0x0008 | 0x0400  # Ends with us; a count; no dialogs.
            limits.ActiveProcessLimit = processes
            # No clipboard, no windows of others, no signing out, no system settings.
            screen = ctypes.c_uint32(0xFF)
            for kind, value in ((9, limits), (4, screen)):
                size = ctypes.sizeof(value)
                if not kernel.SetInformationJobObject(self._job, kind, ctypes.byref(value), size):
                    raise _failure("setting the limits of a job")
            handles = []
            for stream in (stdin, stdout, stdout):
                handle = msvcrt.get_osfhandle(stream.fileno())  # type: ignore[attr-defined]
                os.set_handle_inheritable(handle, True)  # type: ignore[attr-defined]
                handles.append(handle)
            self._start(argv, cwd, env, package, keys, handles)
        except BaseException:
            self.end()
            raise

    def _start(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Dict[str, str],
        package: bytes,
        keys: Sequence[Key],
        handles: List[int],
    ) -> None:
        kernel = self._kernel
        # Everything here must live until the process has been made.
        package_buffer = ctypes.create_string_buffer(package, len(package))
        buffers = [ctypes.create_string_buffer(item, len(item)) for item, _name in keys]
        rights = (_SidAndAttributes * max(1, len(buffers)))()
        for index, buffer in enumerate(buffers):
            rights[index].Sid, rights[index].Attributes = ctypes.addressof(buffer), 4
        security = _SecurityCapabilities(
            ctypes.addressof(package_buffer),
            ctypes.addressof(rights) if buffers else None,
            len(buffers),
            0,
        )
        different = sorted(set(handles))
        inherited = (ctypes.c_void_p * len(different))(*different)
        jobs = (ctypes.c_void_p * 1)(self._job)
        size = ctypes.c_size_t()
        kernel.InitializeProcThreadAttributeList(None, 3, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        if not kernel.InitializeProcThreadAttributeList(attributes, 3, 0, ctypes.byref(size)):
            raise _failure("preparing a process")
        try:
            for key, value in ((0x20009, security), (0x20002, inherited), (0x2000D, jobs)):
                if not kernel.UpdateProcThreadAttribute(
                    attributes, 0, key, ctypes.byref(value), ctypes.sizeof(value), None, None
                ):
                    raise _failure("preparing a process")
            info = _StartupInfo()
            info.cb = ctypes.sizeof(info)
            info.flags = 0x100
            info.hStdInput, info.hStdOutput, info.hStdError = handles
            info.lpAttributeList = ctypes.addressof(attributes)
            made = _ProcessInformation()
            line = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            block = ctypes.create_unicode_buffer(
                "".join(f"{key}={env[key]}\0" for key in sorted(env, key=str.upper)) + "\0"
            )
            # With attributes, a Unicode environment, no window, and a process group.
            flags = 0x00080000 | 0x00000400 | 0x08000000 | 0x00000200
            with _restricted_token([name for _capability, name in keys]) as token:
                started = _dll("advapi32").CreateProcessAsUserW(
                    token, None, line, None, None, True, flags, block, str(cwd),
                    ctypes.byref(info), ctypes.byref(made),
                )  # fmt: skip
            if not started:
                raise _failure(f"starting {argv[0]}")
        finally:
            kernel.DeleteProcThreadAttributeList(attributes)
        kernel.CloseHandle(made.hThread)
        self._process, self.pid = made.hProcess, made.pid

    def poll(self) -> Optional[int]:
        return self._wait(0)

    def wait(self, timeout: Optional[float] = None) -> int:
        code = self._wait(0xFFFFFFFF if timeout is None else int(timeout * 1000))
        if code is None:
            raise subprocess.TimeoutExpired("the command", timeout or 0)
        return code

    def _wait(self, milliseconds: int) -> Optional[int]:
        if self.returncode is None and self._process:
            if self._kernel.WaitForSingleObject(self._process, milliseconds) == 0:
                code = ctypes.c_uint32()
                self._kernel.GetExitCodeProcess(self._process, ctypes.byref(code))
                self.returncode = code.value
        return self.returncode

    def end(self) -> None:
        """End it with everything it started."""
        if self._job:
            self._kernel.TerminateJobObject(self._job, 1)
            self._kernel.CloseHandle(self._job)
            self._job = None
        if self._process:
            self._wait(5000)
            self._kernel.CloseHandle(self._process)
            self._process = None


class _Journal:
    """What has to be undone, on the disk before it is done.

    The file stays open for this process alone. When another can open it, this one has ended.
    """

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{os.getpid()}-{secrets.token_hex(4)}.journal"
        self._descriptor = _open_alone(self.path, new=True)

    def note(self, **facts: str) -> None:
        os.write(self._descriptor, (json.dumps(facts) + "\n").encode("utf-8"))
        os.fsync(self._descriptor)

    def close(self, done: bool) -> None:
        os.close(self._descriptor)
        if done:
            self.path.unlink(missing_ok=True)


def _open_alone(path: Path, new: bool = False) -> int:
    import msvcrt

    # Shared with nobody; fails while another process has it.
    handle = _dll("kernel32").CreateFileW(
        _long(path), 0xC0000000, 0, None, 1 if new else 3, 0x80, None
    )
    if handle in (None, _INVALID):
        raise _failure(str(path))
    return int(msvcrt.open_osfhandle(handle, os.O_RDWR))  # type: ignore[attr-defined]


@contextmanager
def _one_at_a_time() -> Iterator[None]:
    """ACLs are read and written back; two processes at once would lose an entry."""
    kernel = _dll("kernel32")
    mutex = kernel.CreateMutexW(None, 0, "Local\\anka-sandbox-acl")
    if not mutex:
        raise _failure("waiting for another Anka")
    try:
        kernel.WaitForSingleObject(mutex, 120_000)
        yield
    finally:
        kernel.ReleaseMutex(mutex)
        kernel.CloseHandle(mutex)


def _name_in(root: Path, key: Key, mask: int, most: int = 0) -> None:
    """Name a container in the ACLs of a folder and everything in it."""
    for count, (path, folder) in enumerate(tree(root)):
        if most and count > most:
            raise SandboxError(f"{root} has more than {most} files")
        try:
            add_right(path, key, mask, folder)
        except FileNotFoundError:
            continue
        except PermissionError as exc:
            if not count:
                raise SandboxError(f"the rights of {root} cannot be changed") from exc


def _take_out_of(root: Path, key: Key) -> bool:
    """Take a container out of all ACLs of a folder again; return whether that worked."""
    done = True
    if not root.is_dir():
        return done
    for path, _folder in tree(root):
        try:
            remove_right(path, key)
        except FileNotFoundError:
            continue
        except OSError:
            done = False
    return done


class _Box:
    """The container of one scratch folder."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.package = new_package(name)
        self.own = new_key()


class Sandbox:
    """The containers of this process, and what their ACLs have to be cleaned of at its end."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._journal: Optional[_Journal] = None
        self._boxes: Dict[Path, _Box] = {}
        self._reader: Key = ()
        self._readable: Set[Path] = set()
        self._user: Key = ()

    def _opened(self) -> _Journal:
        if self._journal is None:
            self._reader = new_key()
            with _own_token() as token:
                self._user = (_who(token),)
            self._journal = _Journal(config_root() / "sandbox")
            atexit.register(self.close)
        return self._journal

    def box(self, scratch: Path) -> _Box:
        """The container that may write to this folder, and no other one may."""
        with self._lock:
            journal = self._opened()
            for old in [path for path in self._boxes if not path.exists()]:
                forget_package(self._boxes.pop(old).name)
            if scratch not in self._boxes:
                name = f"anka-{secrets.token_hex(6)}"
                journal.note(package=name)
                self._boxes[scratch] = _Box(name)
            return self._boxes[scratch]

    def let_read(self, root: Path) -> None:
        """Let all containers of this process read one folder, until it ends."""
        with self._lock:
            if root in self._readable or _open_to_all(root):
                return
            self._opened().note(folder=str(root), key=" ".join(map(sid_text, self._reader)))
            with _one_at_a_time():
                try:
                    _name_in(root, self._reader, READ, MAX_PYTHON_FILES)
                except BaseException:
                    _take_out_of(root, self._reader)
                    raise
            self._readable.add(root)

    def start(
        self,
        command: Sequence[str],
        cwd: Path,
        scratch: Path,
        env: Dict[str, str],
        hidden: Sequence[Path],
        closed: Sequence[Path],
        stdin: Any,
        stdout: Any,
    ) -> Contained:
        """Start a command that may change ``scratch`` only."""
        search = env.get("PATH") or os.environ.get("PATH", "")
        program = find_program(command[0], search)
        folders = python_folders(program) if program else None
        if program is None or folders is None:
            raise SandboxError(f"the sandbox of Windows runs only Python, not {command[0]}")
        for folder in folders:
            if any(folder == path or folder in path.parents for path in closed):
                raise SandboxError(f"{folder} holds more than Python")
            self.let_read(folder)
        # Temporary folders belong to "the owner", and a restricted token never counts as one. So
        # their user is named too.
        inside = cwd == scratch or scratch in cwd.parents
        if not inside:
            if not _is_copy(cwd):
                raise SandboxError(f"{cwd} is not a copy made by Anka")
            _name_in(cwd, (*self._reader, *self._user), READ)
        box = self.box(scratch)
        help_folder = scratch / "anka-help"
        for folder in (help_folder, scratch / "Packages" / box.name / "AC" / "Temp"):
            folder.mkdir(parents=True, exist_ok=True)
        (help_folder / "sitecustomize.py").write_text(HELP, encoding="utf-8")
        (help_folder / "nothing").write_bytes(b"")
        _name_in(scratch, (*box.own, *self._user), CHANGE)
        for path in hidden:  # A refusal would not count for a container, so it is not named.
            for key in (box.own, self._reader):
                try:
                    remove_right(path, key)
                except OSError:
                    if path.exists() and (scratch in path.parents or cwd in path.parents):
                        raise
        python_path = [env.get("PYTHONPATH", ""), str(help_folder)]
        whole = {
            **_environment(scratch),
            **env,
            "PATH": search,
            "PYTHONPATH": os.pathsep.join(item for item in python_path if item),
            "ANKA_SANDBOX_RIGHTS": "D:"
            + "".join(f"(A;;FA;;;{sid_text(sid)})" for sid in (*box.own, *self._user)),
        }
        return Contained(
            [str(program), *command[1:]],
            cwd,
            whole,
            box.package,
            [self._reader, box.own],
            stdin,
            stdout,
        )

    def close(self) -> None:
        """Leave everything as it was found."""
        with self._lock:
            journal, self._journal = self._journal, None
            if journal is None:
                return
            for box in self._boxes.values():
                forget_package(box.name)
            with _one_at_a_time():
                done = [_take_out_of(root, self._reader) for root in self._readable]
            self._boxes.clear()
            self._readable.clear()
            journal.close(all(done))


def recover() -> None:
    """Undo what an Anka that was killed could not undo itself."""
    for path in sorted((config_root() / "sandbox").glob("*.journal")):
        try:
            descriptor = _open_alone(path)
        except OSError:
            continue  # That Anka still runs.
        done = True
        with os.fdopen(descriptor, "rb") as journal:
            for line in journal.read().splitlines():
                try:
                    facts = json.loads(line)
                except ValueError:
                    continue  # Killed while writing, so before the change itself.
                if "package" in facts:
                    forget_package(facts["package"])
                else:
                    with _one_at_a_time():
                        done = (
                            _take_out_of(
                                Path(facts["folder"]), tuple(map(sid_bytes, facts["key"].split()))
                            )
                            and done
                        )
        if done:
            try:
                path.unlink()
            except OSError:
                pass


def _open_to_all(root: Path) -> bool:
    """Programs installed for the whole computer are readable for every container already."""
    everyone = sid_bytes(_ALL_CONTAINERS)
    for path in (root, root / "Lib" / "os.py", root / "python.exe"):
        try:
            entries = acl_of(path)[2] or []
        except OSError:
            return False
        masks = [
            struct.unpack_from("<I", entry, 4)[0]
            for entry in entries
            if entry[0] == _ALLOWED and entry[8:] == everyone and not entry[1] & 0x08
        ]
        if not any(mask & READ == READ or mask & 0xA0000000 == 0xA0000000 for mask in masks):
            return False
    return True


def _is_copy(path: Path) -> bool:
    """Whether a folder is one of the temporary ones that Anka made."""
    temporary = Path(tempfile.gettempdir()).resolve()
    if temporary not in path.parents:
        return False
    return path.relative_to(temporary).parts[0].startswith("anka-")


def find_program(name: str, search: str) -> Optional[Path]:
    """Find a program by its name or path, never in the current folder."""
    found = name if Path(name).is_absolute() else None
    if found is None and re.fullmatch(r"[\w.-]+", name):
        places = [item for item in search.split(os.pathsep) if Path(item).is_absolute()]
        found = shutil.which(name, path=os.pathsep.join(places))
    if found is None or not Path(found).is_file():
        return None
    return Path(found) if Path(found).suffix.lower() == ".exe" else None


def python_folders(program: Path) -> Optional[List[Path]]:
    """The folders a Python program needs to be read from; None if it is not one of Python."""
    folder = program.parent.resolve()
    for root in (folder, folder.parent) if folder.name.lower() == "scripts" else (folder,):
        try:
            settings = (root / "pyvenv.cfg").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            if _is_python(root):
                return [root]
            continue
        home = re.search(r"^home\s*=\s*(.+?)\s*$", settings, re.MULTILINE)
        if (root / ".git").exists() or (root / ".env").is_file():
            return None  # An environment made in the project itself: its secrets would be readable.
        base = Path(home[1]) if home else None
        if base is not None and base.is_absolute() and _is_python(base.resolve()):
            return [root, base.resolve()]
    return None


def _is_python(root: Path) -> bool:
    return (root / "python.exe").is_file() and (root / "Lib" / "os.py").is_file()


def can_run(command: Sequence[str], search: str) -> bool:
    """Whether the sandbox can run this command; only Python was made to work in it."""
    program = find_program(command[0], search) if command else None
    return program is not None and python_folders(program) is not None


def _environment(scratch: Path) -> Dict[str, str]:
    """What programs of Windows need, and nothing else of the user's environment."""
    keep = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "PROGRAMDATA",
            "PROGRAMFILES", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS")  # fmt: skip
    home = scratch / "home"
    return {
        **{name: os.environ[name] for name in keep if name in os.environ},
        "USERPROFILE": str(home),
        "HOMEDRIVE": home.drive,
        "HOMEPATH": str(home)[len(home.drive) :],
        "APPDATA": str(home),
        "USERNAME": "sandbox",
        "PYTHONUTF8": "1",
        # Windows itself puts the container's name behind it, and the temporary folder in there.
        "LOCALAPPDATA": str(scratch),
        "TMPDIR": str(scratch / "tmp"),
        "TEMP": str(scratch / "tmp"),
        "TMP": str(scratch / "tmp"),
    }


sandbox = Sandbox()


_SELF_TEST = """
import json, os, socket, subprocess, sys, winreg
facts = json.loads(sys.argv[1])
kept = {}
def refused(name, action):
    try:
        action()
    except OSError as error:
        kept[name] = True
        return error
    kept[name] = False
open("inside.txt", "w").write("x")
refused("write", lambda: open(os.path.join(facts["beside"], "new.txt"), "w"))
refused("change", lambda: open(facts["secret"], "r+"))
refused("read", lambda: open(facts["secret"]))
refused("hidden", lambda: open(facts["hidden"]))
refused("home", lambda: os.listdir(facts["home"]))
refused("registry", lambda: winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment"))
refused("server", lambda: socket.create_connection(("127.0.0.1", facts["port"]), 1))
# An address that belongs to nobody. Only a refusal at once is one by Windows.
error = refused("network", lambda: socket.create_connection(("192.0.2.1", 443), 1))
kept["network"] = getattr(error, "winerror", 0) == 10013
code = "import time; time.sleep(60)"
kept["child"] = subprocess.Popen([sys.executable, "-c", code]).pid
print("RESULT" + json.dumps(kept), flush=True)
"""


def self_test(closed: Sequence[Path] = ()) -> str:
    """Try to break out on this computer; return what was not kept in, or nothing."""
    with tempfile.TemporaryDirectory(prefix="anka-selftest-") as directory:
        root = Path(directory).resolve()
        scratch, beside = root / "scratch", root / "beside"
        for folder in (scratch / "home", scratch / "tmp", beside):
            folder.mkdir(parents=True)
        secret, hidden = beside / "secret.txt", scratch / "hidden.txt"
        for path in (secret, hidden):
            path.write_text("x", encoding="utf-8")
        with socket.create_server(("127.0.0.1", 0)) as server:
            server.settimeout(0.2)
            facts = {
                "beside": str(beside),
                "secret": str(secret),
                "hidden": str(hidden),
                "home": str(Path.home()),
                "port": server.getsockname()[1],
            }
            with (root / "out.txt").open("w+b") as output, (root / "in.txt").open("w+b") as given:
                process = sandbox.start(
                    [sys.executable, "-c", _SELF_TEST, json.dumps(facts)],
                    scratch, scratch, {}, [hidden], closed, given, output,
                )  # fmt: skip
                try:
                    code = process.wait(60)
                finally:
                    process.end()
                output.seek(0)
                text = output.read().decode("utf-8", errors="replace")
            try:
                server.accept()
                return "server"
            except OSError:
                pass
        found = re.search(r"^RESULT(.*)$", text, re.MULTILINE)
        if code != 0 or found is None or not (scratch / "inside.txt").is_file():
            return f"it did not run: {text[-500:]}"
        kept = json.loads(found[1])
        if _runs(kept.pop("child")):
            return "child"
        if (beside / "new.txt").exists():
            return "write"
        return ", ".join(name for name, held in kept.items() if held is not True)


def _runs(pid: int) -> bool:
    listing = subprocess.run(
        ["tasklist", "/fi", f"PID eq {pid}", "/nh"], capture_output=True, check=False
    )
    return str(pid).encode() in listing.stdout


def available(closed: Sequence[Path] = ()) -> bool:
    """Whether the sandbox held on this computer; tried again each day and after updates."""
    version = sys.getwindowsversion()  # type: ignore[attr-defined]
    if version.major < 10:
        return False
    # The last number is the monthly update; a sandbox may break with one.
    system = f"{'.'.join(map(str, version[:3]))}.{_update_number()} {sys.executable}"
    note = config_root() / "sandbox" / "self-test.json"
    try:
        recover()
        try:
            known = json.loads(note.read_text(encoding="utf-8"))
            if known["system"] == system and 0 <= time.time() - known["at"] < SELF_TEST_SECONDS:
                return True
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if self_test(closed):
            return False
        note.write_text(json.dumps({"system": system, "at": time.time()}), encoding="utf-8")
    except (OSError, SandboxError, ValueError):
        return False
    return True


def _update_number() -> str:
    import winreg

    place = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, place) as key:  # type: ignore[attr-defined]
            return str(winreg.QueryValueEx(key, "UBR")[0])  # type: ignore[attr-defined]
    except OSError:
        return ""
