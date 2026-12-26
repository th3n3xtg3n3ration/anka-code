# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Copies of a project's files from before a command, so that its changes can be undone.

Small files go one after the other into a single file, which is faster than anything else. Large
ones are cloned: the file system then shares the content until one side changes, so a copy costs
neither time nor space. Where it cannot do that, large files are not kept.
"""

from __future__ import annotations

import ctypes
import errno
import hashlib
import os
import shutil
import stat
import sys
import time
import uuid
import weakref
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple, Union

# Up to this size the content is held in memory while a turn works with it.
MAX_READ_BYTES = 1_000_000
# Below it, copying is faster than cloning.
MIN_CLONED_BYTES = 128_000
MAX_PACKED_BYTES = 256_000_000
# File systems round their times, and may lag a little behind the clock.
CLOCK_STEP_NS = 20_000_000
ATTEMPTS = 3
# How much is read or written at once; one write for each small file would take longer than
# reading it.
CHUNK = 1 << 20

# Why there is no copy of a file; each is what the user reads.
TOO_LARGE = "Too large for /undo: {files}"
NO_ROOM = "Not covered by /undo, because there was no room for a copy: {files}"
BUSY = "Not covered by /undo, because something else was writing to it: {files}"
OTHER = "Not covered by /undo: {files}"

FICLONE = 0x40049409  # Linux: share the content of another file.
AT_FDCWD = -2  # macOS: relative paths start in the current folder.
LOCKED_FLAGS = stat.UF_IMMUTABLE | stat.UF_APPEND | stat.SF_IMMUTABLE | stat.SF_APPEND
SF_DATALESS = 0x40000000  # macOS: the content is only in iCloud.
CANNOT_CLONE = {
    getattr(errno, name)
    for name in ("ENOTSUP", "EOPNOTSUPP", "EXDEV", "EINVAL", "ENOTTY", "ENOSYS")
    if hasattr(errno, name)
}
READ_FLAGS = (
    os.O_RDONLY
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
    | getattr(os, "O_BINARY", 0)
)
NEW_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)

Content = Union[bytes, Path, None]
# Time, size, inode, and time of the last change of any kind, which no program can set.
Stamp = Tuple[int, int, int, int]


class Kept(NamedTuple):
    """A file as it was, and where its copy is."""

    stamp: Stamp
    mode: int
    # The start in the pack, or the number of the clone.
    place: int
    packed: bool
    allocated: int


class Missing(NamedTuple):
    """A file without a copy, and why."""

    stamp: Stamp
    reason: str


class NotKept(Exception):
    """There will be no copy of this file."""


def stamp_of(info: os.stat_result) -> Stamp:
    return info.st_mtime_ns, info.st_size, info.st_ino, info.st_ctime_ns


def _look(handle: int, path: str) -> os.stat_result:
    """Return the state of an open file, in the words of ``lstat``; on Windows those differ."""
    return os.lstat(path) if os.name == "nt" else os.fstat(handle)


def allocated(info: os.stat_result) -> int:
    """Return what a file takes on the disk; holes in it take nothing."""
    return min(info.st_size, getattr(info, "st_blocks", info.st_size) * 512)


def digest(content: Content) -> Optional[str]:
    """Return the SHA-256 of some content or of a file, without loading it as a whole."""
    if content is None:
        return None
    if isinstance(content, bytes):
        return hashlib.sha256(content).hexdigest()
    total = hashlib.sha256()
    with os.fdopen(os.open(content, READ_FLAGS), "rb", buffering=0) as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                return total.hexdigest()
            total.update(chunk)


@lru_cache(maxsize=1)
def _clone_call() -> Any:
    call = getattr(ctypes.CDLL(None, use_errno=True), "fclonefileat", None)
    if call is not None:
        call.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
    return call


def clone(source: int, target: Path) -> None:
    """Make a private file that shares the content of an open one."""
    if sys.platform == "darwin":
        call = _clone_call()
        if call is None:
            raise OSError(errno.ENOTSUP, "no clones on this system")
        if call(source, AT_FDCWD, os.fsencode(target), 0) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), str(target))
        # Flags come along, and a locked copy could never be deleted.
        flags = os.stat(target).st_flags
        if flags & LOCKED_FLAGS:
            os.chflags(target, flags & ~LOCKED_FLAGS)
        os.chmod(target, 0o600)
        return
    if not sys.platform.startswith("linux"):
        raise OSError(errno.ENOTSUP, "no clones on this system")
    import fcntl

    handle = os.open(target, NEW_FLAGS, 0o600)
    try:
        fcntl.ioctl(handle, FICLONE, source)
    except OSError:
        os.unlink(target)
        raise
    finally:
        os.close(handle)


def copy_file(source: Path, target: Path) -> None:
    """Make a private copy of a file, as a clone where that works. Leaves nothing half done."""
    handle = os.open(source, READ_FLAGS)
    with os.fdopen(handle, "rb", buffering=0) as content:
        try:
            clone(handle, target)
            return
        except OSError:
            target.unlink(missing_ok=True)
        with os.fdopen(os.open(target, NEW_FLAGS, 0o600), "wb") as copy:
            try:
                shutil.copyfileobj(content, copy, CHUNK)
                copy.flush()
                os.fsync(copy.fileno())
            except BaseException:
                copy.close()
                target.unlink()
                raise


def put_back(copy: Path, target: Path, mode: int) -> None:
    """Replace a file with a copy, in one step like ``atomic_write``."""
    fresh = target.parent / f".anka-{uuid.uuid4().hex}"
    try:
        copy_file(copy, fresh)
        os.chmod(fresh, mode)
        os.replace(fresh, target)
    finally:
        try:
            fresh.unlink()
        except FileNotFoundError:
            pass


class FileCopies:
    """The copies of one session. What did not change is not copied again."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.kept: Dict[str, Kept] = {}
        self._folder: Optional[Path] = None
        self._pack: Optional[BinaryIO] = None
        # How much of the pack is on the disk, and what comes after that.
        self._written = 0
        self._waiting = bytearray()
        self._count = self._room = 0
        # File systems on which nothing can be cloned into our folder.
        self._no_clones: Set[int] = set()
        self._cleanup: Optional[weakref.finalize] = None

    def close(self) -> None:
        self.kept = {}
        self._folder = self._pack = None
        self._waiting.clear()
        if self._cleanup is not None:
            self._cleanup()

    def refresh(self, root: Path, files: Iterable[str]) -> Dict[str, Missing]:
        """Bring the copies up to date with these files; return those that have none."""
        missing: Dict[str, Missing] = {}
        try:
            self._prepare()
        except OSError:
            self.kept = {}
        old, self.kept = self.kept, {}
        fresh: List[Tuple[int, str, os.stat_result]] = []
        prefix = f"{root}{os.sep}"
        for relative in dict.fromkeys(files):  # Git names files in conflict several times.
            try:
                info = os.lstat(prefix + relative)
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode):
                continue  # A repository in the project.
            known = old.get(relative)
            if known is not None and known.stamp == stamp_of(info):
                self.kept[relative] = known
                del old[relative]
            else:
                fresh.append((info.st_size, relative, info))
        self._drop(old.values())
        used = sum(item.allocated for item in self.kept.values() if not item.packed)
        packed = sum(item.stamp[1] for item in self.kept.values() if item.packed)
        # The large ones last: when room runs out, most files are still covered.
        for _size, relative, info in sorted(fresh, key=lambda item: item[:2]):
            try:
                kept = self._keep(prefix + relative, info, used, packed)
            except NotKept as exc:
                missing[relative] = Missing(stamp_of(info), str(exc))
            except FileNotFoundError:
                continue
            except OSError:
                missing[relative] = Missing(stamp_of(info), OTHER)
            else:
                self.kept[relative] = kept
                if kept.packed:
                    packed += kept.stamp[1]
                else:
                    used += kept.allocated
        if not self._write_out():
            for relative, kept in list(self.kept.items()):
                if kept.packed and kept.place + kept.stamp[1] > self._written:
                    missing[relative] = Missing(kept.stamp, NO_ROOM)
                    del self.kept[relative]
            self._waiting.clear()
        return missing

    def content(self, kept: Kept) -> Content:
        """Return what a file held: large content as the path of its copy."""
        if not kept.packed:
            path = self._clone_path(kept.place)
            return path if kept.stamp[1] > MAX_READ_BYTES else path.read_bytes()
        if self._pack is None:
            raise OSError(errno.ENOENT, "the copies are gone")
        self._pack.seek(kept.place)
        data = self._pack.read(kept.stamp[1])
        if len(data) != kept.stamp[1]:
            raise OSError(errno.EIO, "a copy is incomplete")
        return data

    def _prepare(self) -> None:
        """Make the private folder, and make room in it."""
        if self._folder is not None and not self._folder.is_dir():
            self.close()  # Someone tidied up.
        if self._pack is not None and self._written > 1.5 * MAX_PACKED_BYTES:
            # Mostly content that changed since; starting over is simplest.
            self._pack.truncate(0)
            self._written = 0
            self.kept = {name: item for name, item in self.kept.items() if not item.packed}
        if self._folder is None:
            clear_abandoned(self.directory)
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            folder = self.directory / uuid.uuid4().hex
            # Locked before the folder exists, so nobody takes it for an abandoned one.
            lock = os.open(_lock_path(folder), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                _locked(lock)
                folder.mkdir(mode=0o700)
                pack = os.open(folder / "pack", NEW_FLAGS & ~os.O_WRONLY | os.O_RDWR, 0o600)
            except OSError:
                _discard(folder, lock, None)
                raise
            self._pack = os.fdopen(pack, "r+b", buffering=0)
            self._folder, self._written = folder, 0
            # Also when the program ends without closing this.
            self._cleanup = weakref.finalize(self, _discard, folder, lock, self._pack)
        # The project changes its files while we hold on to the old content, so copies may
        # come to need all the space that they share now.
        self._room = shutil.disk_usage(self._folder).free // 2

    def _keep(self, path: str, info: os.stat_result, used: int, packed: int) -> Kept:
        """Copy one file, or say why not. A file that changes meanwhile is copied again."""
        if not stat.S_ISREG(info.st_mode):
            raise NotKept(OTHER)
        if info.st_size > MAX_READ_BYTES and getattr(info, "st_flags", 0) & SF_DATALESS:
            raise NotKept(OTHER)  # Reading it would start a download.
        if self._folder is None:
            raise NotKept(NO_ROOM)
        for _attempt in range(ATTEMPTS):
            handle = os.open(path, READ_FLAGS)
            try:
                # A change right after an earlier one could leave the same time behind.
                age = time.time_ns() - _look(handle, path).st_ctime_ns
                # Another computer's clock may be ahead; waiting would not help there.
                if abs(age) < CLOCK_STEP_NS:
                    time.sleep((CLOCK_STEP_NS - age) / 1e9)
                before = _look(handle, path)
                if not stat.S_ISREG(before.st_mode):
                    raise NotKept(OTHER)
                place, is_packed = self._copy(handle, before, used, packed)
                kept = Kept(
                    stamp_of(before), before.st_mode & 0o777, place, is_packed, allocated(before)
                )
                if stamp_of(_look(handle, path)) == kept.stamp:
                    return kept
                if is_packed:
                    del self._waiting[place - self._written :]
                else:
                    self._drop([kept])
            finally:
                os.close(handle)
        raise NotKept(BUSY)

    def _copy(self, source: int, info: os.stat_result, used: int, packed: int) -> Tuple[int, bool]:
        size = info.st_size
        too_large = size > MAX_READ_BYTES or packed + size > MAX_PACKED_BYTES
        if (too_large or size > MIN_CLONED_BYTES) and info.st_dev not in self._no_clones:
            if used + allocated(info) > self._room:
                raise NotKept(NO_ROOM)
            self._count += 1
            target = self._clone_path(self._count)
            try:
                clone(source, target)
                return self._count, False
            except OSError as exc:
                target.unlink(missing_ok=True)
                if exc.errno not in CANNOT_CLONE:
                    raise NotKept(NO_ROOM) from exc
                if exc.errno != errno.EINVAL:  # That one is about a single file.
                    self._no_clones.add(info.st_dev)
        if too_large:
            raise NotKept(TOO_LARGE)
        if self._written + len(self._waiting) + size > self._room:
            raise NotKept(NO_ROOM)
        if len(self._waiting) >= CHUNK and not self._write_out():
            self._room = 0  # Do not try again for each of the files that follow.
            raise NotKept(NO_ROOM)
        place = self._written + len(self._waiting)
        while size:
            data = os.read(source, size)
            if not data:
                break  # It became shorter, which the caller sees.
            size -= len(data)
            self._waiting += data
        return place, True

    def _write_out(self) -> bool:
        """Move what waits to the disk; return False when it does not fit."""
        if self._pack is None or not self._waiting:
            return True
        try:
            # Whatever an earlier attempt left there is overwritten.
            self._pack.seek(self._written)
            if self._pack.write(self._waiting) != len(self._waiting):
                return False
        except OSError:
            return False
        self._written += len(self._waiting)
        self._waiting.clear()
        return True

    def _clone_path(self, number: int) -> Path:
        if self._folder is None:
            raise OSError(errno.ENOENT, "the copies are gone")
        return self._folder / f"{number}.clone"

    def _drop(self, copies: Iterable[Kept]) -> None:
        for kept in copies:
            if not kept.packed:
                try:
                    self._clone_path(kept.place).unlink()
                except OSError:
                    pass  # Then it goes with the folder.


def clear_abandoned(directory: Path) -> None:
    """Delete the copies of sessions that ended without cleaning up, as after a crash."""
    try:
        folders = [path for path in directory.iterdir() if path.is_dir()]
    except OSError:
        return
    for folder in folders:
        try:
            lock = os.open(_lock_path(folder), os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            continue
        if _locked(lock):
            _discard(folder, lock, None)
        else:
            os.close(lock)  # That session is still running.


def _lock_path(folder: Path) -> Path:
    return folder.with_name(f"{folder.name}.lock")


def _locked(handle: int) -> bool:
    """Take a lock that the system lifts when the process ends, however that happens."""
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _discard(folder: Path, lock: int, pack: Optional[BinaryIO]) -> None:
    if pack is not None:
        pack.close()
    shutil.rmtree(folder, ignore_errors=True)
    os.close(lock)
    if not folder.exists():
        _lock_path(folder).unlink(missing_ok=True)
