"""Bounded V4L2 format queries on an explicitly selected, read-only device."""

import errno
import fcntl
import os
import stat
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def records(
    fd: int, command: int, size: int, keys: tuple[int, ...], limit: int
) -> Iterator[bytearray]:
    # Linux generic _IOWR request ABI (amd64 and arm64). Only ENUM ioctls
    # from linux/videodev2.h are used. No capture or configuration requests.
    request = (3 << 30) | (size << 16) | (ord("V") << 8) | command
    for index in range(limit):
        data = bytearray(size)
        struct.pack_into(f"={len(keys) + 1}I", data, 0, index, *keys)
        try:
            fcntl.ioctl(fd, request, data)
        except OSError as exc:
            if exc.errno not in {errno.EINVAL, errno.ENOTTY}:
                raise
            break
        yield data


def frames(fd: int, pixel: int) -> list[dict[str, Any]]:
    result = []
    for data in records(fd, 74, 44, (pixel,), 8):
        kind, *dimensions = struct.unpack_from("=7I", data, 8)
        if kind != 1:
            result.append({"type": "range", "dimension_range": dimensions, "frame_rates": None})
            continue
        width, height = dimensions[:2]
        rates = []
        for interval in records(fd, 75, 52, (pixel, width, height), 8):
            mode, numerator, denominator = struct.unpack_from("=3I", interval, 16)
            if mode == 1 and numerator and denominator:
                rates.append({"fps_numerator": denominator, "fps_denominator": numerator})
        result.append({"width": width, "height": height, "frame_rates": rates})
    return result


def inspect(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"source": "LINUX_V4L2", "camera": path.name}
    try:
        before = path.lstat()
        if not stat.S_ISCHR(before.st_mode):
            return {**result, "state": "NOT_AVAILABLE", "reason": "not_character_device"}
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            device = os.fstat(fd)
            if (before.st_dev, before.st_ino, before.st_rdev) != (
                device.st_dev,
                device.st_ino,
                device.st_rdev,
            ):
                return {**result, "state": "NOT_AVAILABLE", "reason": "device_reenumerated"}
            formats = []
            for data in records(fd, 2, 64, (1,), 8):  # V4L2_BUF_TYPE_VIDEO_CAPTURE
                code = struct.unpack_from("=I", data, 44)[0]
                formats.append(
                    {
                        "fourcc": code.to_bytes(4, "little").decode("ascii", errors="replace"),
                        "sizes": frames(fd, code),
                    }
                )
        finally:
            os.close(fd)
    except PermissionError:
        return {**result, "state": "NOT_AVAILABLE", "reason": "permission_denied"}
    except OSError as exc:
        reason = {
            errno.ENOENT: "device_missing",
            errno.ENODEV: "device_disconnected",
            errno.ENXIO: "device_disconnected",
            errno.EBUSY: "driver_busy",
        }.get(exc.errno or 0, "driver_query_failed")
        return {**result, "state": "NOT_AVAILABLE", "reason": reason}
    return {
        **result,
        "state": "AVAILABLE" if formats else "NOT_AVAILABLE",
        "device_instance": f"{device.st_dev}-{device.st_ino}-{device.st_rdev}",
        "formats": formats,
        "reason": None if formats else "capture_formats_unavailable",
        "enumeration_limited": True,
    }
