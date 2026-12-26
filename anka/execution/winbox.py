"""The sandbox on Windows: an AppContainer without any capability, in a job.

What the container may touch is what an ACL names it for. It has no right to the network,
because Windows gives that only with a capability. Needs no administrator.
"""

from __future__ import annotations

import ctypes
import os
import secrets
import struct
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

READ = 0x001200A9  # Read, list and start; what "RX" is in icacls.
CHANGE = 0x001301BF  # Read, write and delete, but not the rights themselves ("M").
ALL = 0x001F01FF
_ALLOWED, _DENIED = 0, 1
_INHERITED = 0x10
_FOR_CHILDREN = 0x03  # Files and folders made inside get it too.
_ACL_CHUNK = 65_536

_INVALID = ctypes.c_void_p(-1).value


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


def new_capability() -> bytes:
    """A right only Anka knows, for what every one of its containers may read."""
    return struct.pack("<BB6s10I", 1, 10, b"\0\0\0\0\0\x0f", 3, 1024, *_words(8))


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
                "CreateProcessW": (
                    ctypes.c_int,
                    [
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
    buffer = ctypes.create_string_buffer(_ACL_CHUNK + 1024)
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
    if size > 65_535:
        raise SandboxError("an ACL has no room for another entry")
    keep = 0x8004 | (control & 0x1400)  # Whether it takes over entries from the folder above.
    if control & 0x0400:
        keep |= 0x0100
    descriptor = struct.pack("<BBHIIII", 1, 0, keep, 0, 0, 0, 20)
    descriptor += struct.pack("<BBHHH", revision, 0, size, len(entries), 0) + b"".join(entries)
    if not _dll("advapi32").SetKernelObjectSecurity(handle, 4, descriptor):
        raise _failure("writing an ACL")


def _entry(sid: bytes, mask: int, folder: bool, deny: bool = False) -> bytes:
    flags = _FOR_CHILDREN if folder else 0
    return struct.pack("<BBHI", _DENIED if deny else _ALLOWED, flags, 8 + len(sid), mask) + sid


def add_right(path: Path, sid: bytes, mask: int, folder: bool, deny: bool = False) -> None:
    """Name the container in the ACL of one file or folder; nothing below it is changed."""
    entry = _entry(sid, mask, folder, deny)
    with _Opened(path, change=True) as handle:
        control, revision, entries = _read_acl(handle)
        if entries is None or entry in entries:
            return
        place = 0
        if not deny:  # What is refused comes first, what is taken over from above last.
            while (
                place < len(entries)
                and entries[place][0] in (_DENIED, 6)
                and not entries[place][1] & _INHERITED
            ):
                place += 1
        _write_acl(handle, control, revision, [*entries[:place], entry, *entries[place:]])


def remove_right(path: Path, sid: bytes) -> bool:
    """Take every entry of the container out again; return whether there was one."""
    with _Opened(path, change=True) as handle:
        control, revision, entries = _read_acl(handle)
        kept = [entry for entry in entries or [] if entry[8:] != sid]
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
        with os.scandir(folder) as entries:
            for entry in entries:
                if is_link(entry):
                    continue
                is_folder = entry.is_dir(follow_symlinks=False)
                yield Path(entry.path), is_folder
                if is_folder:
                    level.append(entry.path)


class Contained:
    """A process in the container and in a job of its own, from its first moment."""

    def __init__(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Dict[str, str],
        package: bytes,
        capabilities: Sequence[bytes] = (),
        stdin: Any = None,
        stdout: Any = None,
        stderr: Any = None,
        processes: int = 256,
        lesser: bool = False,
        token: Any = None,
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
            for stream in (stdin, stdout, stderr):
                handle = msvcrt.get_osfhandle(stream.fileno())  # type: ignore[attr-defined]
                os.set_handle_inheritable(handle, True)  # type: ignore[attr-defined]
                handles.append(handle)
            self._start(argv, cwd, env, package, capabilities, handles, lesser, token)
        except BaseException:
            self.end()
            raise

    def _start(
        self,
        argv: Sequence[str],
        cwd: Path,
        env: Dict[str, str],
        package: bytes,
        capabilities: Sequence[bytes],
        handles: List[int],
        lesser: bool,
        token: Any,
    ) -> None:
        kernel = self._kernel
        # Everything here must live until the process has been made.
        package_buffer = ctypes.create_string_buffer(package, len(package))
        buffers = [ctypes.create_string_buffer(item, len(item)) for item in capabilities]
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
        kernel.InitializeProcThreadAttributeList(None, 4, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        if not kernel.InitializeProcThreadAttributeList(attributes, 4, 0, ctypes.byref(size)):
            raise _failure("preparing a process")
        try:
            wanted = [(0x20009, security), (0x20002, inherited), (0x2000D, jobs)]
            if lesser:  # What Windows opens to every container stays closed to this one.
                wanted.append((0x2000F, ctypes.c_uint32(1)))
            for key, value in wanted:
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
            flags = 0x00080000 | 0x00000400 | 0x08000000 | 0x00000200
            if token:
                create = _dll("advapi32").CreateProcessAsUserW
                create.argtypes = [ctypes.c_void_p, *kernel.CreateProcessW.argtypes]
                arguments = [ctypes.c_void_p(token)]
            else:
                create, arguments = kernel.CreateProcessW, []
            if not create(
                *arguments, None, line, None, None, True, flags, block, str(cwd), ctypes.byref(info),
                ctypes.byref(made),
            ):  # fmt: skip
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
