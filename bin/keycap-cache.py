#!/usr/bin/env python3
"""Cache I/O for keycap-resolve, using open flags the shell cannot reach.

    mkdir <dir>            create/verify the private cache directory
    read  <path>           write the cache to stdout; exit 0 only if it passed
    write <path> <source>  publish <source> at <path>

The whole point of this file is the flags on the open calls.

Both read and write first open the cache directory itself with
O_DIRECTORY|O_NOFOLLOW and check that descriptor: a directory this user owns,
with no group or other access. Every later open, rename and unlink is made
relative to that descriptor, so the directory cannot be swapped for a symlink
or another directory between the check and the use.

Reading opens the entry with O_NOFOLLOW|O_NONBLOCK and then decides everything
from fstat on that one descriptor. Checking the pathname first and opening it
afterwards leaves a window in which the name can be swapped for a symlink;
here there is no window, because the kernel refuses the symlink at open time
and every later check is made against the object actually opened.

Writing creates its temporary with O_CREAT|O_EXCL|O_NOFOLLOW, which cannot
land on a name that already exists, and keeps that descriptor open through
write, verification and fsync. The pathname is never reopened. Publication is
os.replace, which swaps the directory entry atomically and replaces a symlink
sitting at the destination rather than following it.

Only the shape the menu expects is ever read or published: an object holding
byApp, byCmd, byRoute and byName, each an object of strings.
"""

import json
import os
import stat
import sys

MAX_BYTES = 1024 * 1024
REQUIRED_KEYS = ("byApp", "byCmd", "byRoute", "byName")
CLOEXEC = getattr(os, "O_CLOEXEC", 0)


def private_dir_ok(st):
    """A directory this user owns, that only this user may enter."""
    return (
        stat.S_ISDIR(st.st_mode)
        and st.st_uid == os.geteuid()
        and not st.st_mode & 0o077
    )


def ensure_dir(path):
    # The parent ($XDG_CACHE_HOME/omarchy) is missing on a fresh account, and
    # os.mkdir alone would then leave the cache off for good. Parents created
    # here are private too; ones that already exist are left as they are.
    parent = os.path.dirname(os.path.normpath(path))
    if parent:
        try:
            os.makedirs(parent, 0o700, exist_ok=True)
        except OSError:
            return 1

    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    except OSError:
        return 1

    try:
        st = os.lstat(path)  # lstat: a symlink here must fail, not be followed
    except OSError:
        return 1
    return 0 if private_dir_ok(st) else 1


def open_private_dir(path):
    """Split path into a checked directory descriptor and a plain entry name.

    Returns (dir_fd, name), or (None, None) if the directory is not private
    or the name is not a plain file name.
    """
    directory, name = os.path.split(path)
    if not name or name in (".", ".."):
        return None, None
    try:
        dir_fd = os.open(
            directory or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | CLOEXEC
        )
    except OSError:
        return None, None
    try:
        if private_dir_ok(os.fstat(dir_fd)):
            return dir_fd, name
    except OSError:
        pass
    os.close(dir_fd)
    return None, None


def valid_shape(parsed):
    if not isinstance(parsed, dict):
        return False
    for key in REQUIRED_KEYS:
        table = parsed.get(key)
        if not isinstance(table, dict):
            return False
        if not all(isinstance(value, str) for value in table.values()):
            return False
    return True


def parse(body):
    """The text of body if it is UTF-8 JSON of the expected shape, else None."""
    try:
        text = body.decode("utf-8")
        parsed = json.loads(text)
    except (ValueError, UnicodeDecodeError):
        return None
    return text if valid_shape(parsed) else None


def read_cache(path):
    dir_fd, name = open_private_dir(path)
    if dir_fd is None:
        return 1

    try:
        try:
            fd = os.open(
                name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | CLOEXEC, dir_fd=dir_fd
            )
        except OSError:
            # Missing, or a symlink, or a fifo with no writer: all uncacheable.
            return 1
    finally:
        os.close(dir_fd)

    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return 1
        if st.st_uid != os.geteuid():
            return 1
        if not 0 < st.st_size <= MAX_BYTES:
            return 1

        os.set_blocking(fd, True)
        chunks = []
        total = 0
        while total < MAX_BYTES:
            try:
                chunk = os.read(fd, min(65536, MAX_BYTES - total))
            except OSError:
                return 1
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        body = b"".join(chunks)
    finally:
        os.close(fd)

    text = parse(body)
    if text is None:
        return 1

    sys.stdout.write(text)
    if not text.endswith("\n"):
        sys.stdout.write("\n")
    return 0


def write_cache(path, source):
    try:
        with open(source, "rb") as handle:
            body = handle.read(MAX_BYTES + 1)
    except OSError:
        return 1

    if not 0 < len(body) <= MAX_BYTES:
        return 1
    if parse(body) is None:
        return 1

    dir_fd, name = open_private_dir(path)
    if dir_fd is None:
        return 1

    fd = None
    tmp = None

    try:
        for _ in range(8):
            candidate = ".keycap.%d.%s" % (os.getpid(), os.urandom(8).hex())
            try:
                fd = os.open(
                    candidate,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | CLOEXEC,
                    0o600,
                    dir_fd=dir_fd,
                )
                tmp = candidate
                break
            except FileExistsError:
                continue
        if fd is None:
            return 1

        view = memoryview(body)
        written = 0
        while written < len(body):
            written += os.write(fd, view[written:])

        os.fsync(fd)
        if os.fstat(fd).st_size != len(body):
            return 1

        os.close(fd)
        fd = None
        os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        tmp = None
        try:
            os.fsync(dir_fd)  # the rename itself survives a crash, too
        except OSError:
            pass
        return 0
    except OSError:
        return 1
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None:
            try:
                os.unlink(tmp, dir_fd=dir_fd)
            except OSError:
                pass
        os.close(dir_fd)


def main(argv):
    if len(argv) >= 3 and argv[1] == "mkdir":
        return ensure_dir(argv[2])
    if len(argv) >= 3 and argv[1] == "read":
        return read_cache(argv[2])
    if len(argv) >= 4 and argv[1] == "write":
        return write_cache(argv[2], argv[3])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
