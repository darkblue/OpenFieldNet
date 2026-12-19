"""Exact Linux tty host speed selection on AMD64 and ARM64."""

import fcntl
import platform
import struct
import termios

# asm-generic termbits.h and ioctl.h as used by x86_64 and aarch64.
TERMIOS2 = struct.Struct("=IIIIB19BII")
TCGETS2 = 0x802C542A
TCSETS2 = 0x402C542B
CBAUD = 0x100F
BOTHER = 0x1000


class UnsupportedBaudrate(ValueError):
    """The target driver did not accept or report the requested host rate."""


def set_speed(fd: int, baud: int) -> None:
    attrs = termios.tcgetattr(fd)
    speed = getattr(termios, f"B{baud}", None)
    flags = termios.CS8 | termios.CLOCAL | termios.CREAD
    try:
        if speed is not None:
            attrs[:6] = [0, 0, flags, 0, speed, speed]
            attrs[6][termios.VMIN] = 1
            attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            if termios.tcgetattr(fd)[4:6] != [speed, speed]:
                raise UnsupportedBaudrate(f"UNSUPPORTED_BAUDRATE {baud}")
            return
        if platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64"):
            raise UnsupportedBaudrate(f"UNSUPPORTED_BAUDRATE {baud}")
        settings = bytearray(TERMIOS2.size)
        fcntl.ioctl(fd, TCGETS2, settings)
        values = list(TERMIOS2.unpack(settings))
        values[:5] = [0, 0, flags | BOTHER, 0, 0]
        values[5 + termios.VMIN] = 1
        values[5 + termios.VTIME] = 0
        values[-2:] = [baud, baud]
        fcntl.ioctl(fd, TCSETS2, TERMIOS2.pack(*values))
        fcntl.ioctl(fd, TCGETS2, settings)
        reported = TERMIOS2.unpack(settings)
        if reported[2] & CBAUD != BOTHER or reported[-2:] != (baud, baud):
            raise UnsupportedBaudrate(f"UNSUPPORTED_BAUDRATE {baud}")
    except (OSError, termios.error) as exc:
        raise UnsupportedBaudrate(f"UNSUPPORTED_BAUDRATE {baud}") from exc
