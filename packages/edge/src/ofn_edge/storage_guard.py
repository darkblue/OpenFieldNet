"""Linux state directory checks shared with the offline installer (stdlib only)."""

import os
import shlex
import stat
from pathlib import Path


def private_directory(path: Path, *, create: bool = False, repair: bool = False) -> None:
    path = path.absolute()
    if "releases" in path.parts or ".." in path.parts or path == Path("/"):
        raise ValueError(f"Unsafe runtime directory {path}")
    # Walk by descriptor. No mkdir or chmod through a symlink, including ancestors.
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError as exc:
                if not create:
                    raise ValueError(f"Storage directory missing: {path}") from exc
                os.mkdir(part, 0o700, dir_fd=fd)
                child = os.open(part, flags, dir_fd=fd)
            except OSError as exc:
                raise ValueError(
                    f"Storage directory inaccessible, not a directory or symbolic link: {path}"
                ) from exc
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if info.st_uid != os.getuid():
            raise ValueError(f"Wrong storage owner uid={info.st_uid}: {path}")
        mode = stat.S_IMODE(info.st_mode)
        if mode != 0o700:
            if not repair:
                raise ValueError(
                    f"Storage directory permission check FAILED: {path}, owner uid={info.st_uid}, current {mode:04o}, required 0700. Only for a dedicated private directory: chmod 700 -- {shlex.quote(str(path))}"
                )
            if (
                path.parent != Path.home() / ".local/state"
                or not path.name.startswith("ofn")
                or not all(
                    n.startswith(("edge.db", "runtime.log", ".ofn-instance"))
                    for n in os.listdir(fd)
                )
            ):
                raise ValueError("Repair requires a dedicated ~/.local/state/ofn* directory")
            os.fchmod(fd, 0o700)
        if not os.access(".", os.R_OK | os.W_OK | os.X_OK, dir_fd=fd):
            raise ValueError(f"Storage not readable/writable/searchable: {path}")
        for name in (
            "edge.db",
            "edge.db-wal",
            "edge.db-shm",
            "edge.db-journal",
            "runtime.log",
            "runtime.log.1",
            "runtime.log.2",
            ".ofn-instance",
        ):
            try:
                f = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if (
                not stat.S_ISREG(f.st_mode)
                or f.st_uid != os.getuid()
                or f.st_nlink != 1
                or f.st_mode & 0o600 != 0o600
                or not os.access(name, os.R_OK | os.W_OK, dir_fd=fd)
            ):
                raise ValueError(f"Database or log file permission/type error: {path / name}")
    finally:
        os.close(fd)
