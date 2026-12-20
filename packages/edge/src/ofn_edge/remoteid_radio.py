"""Read-only Linux HCI monitor and authorized advertisement filtering."""

import ctypes
import hashlib
import os
import queue
import select
import shutil
import socket
import struct
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .remoteid import decode, envelope, messages

# Linux Bluetooth monitor opcodes and Bluetooth Core HCI LE Meta Events.
MONITOR = struct.Struct("<HHH")
# Linux UAPI numbers also work when CPython was built without BlueZ headers.
AF_BLUETOOTH = 31
BTPROTO_HCI = 1
EVENT_PACKET = 3
LE_META_EVENT = 0x3E
LEGACY_REPORT = 2
EXTENDED_REPORT = 0x0D
# AD type Service Data (16-bit UUID), OpenDroneID UUID 0xFFFA, ASTM app code 0x0D.
SERVICE = b"\x16\xfa\xff\x0d"


def payloads(advertisement: bytes) -> Iterator[tuple[int, bytes]]:
    at = 0
    while at < len(advertisement):
        end = at + advertisement[at] + 1
        if end == at + 1 or end > len(advertisement):
            return
        if end - at > 6 and advertisement[at + 1 : at + 5] == SERVICE:
            yield advertisement[at + 5], advertisement[at + 6 : end]
        at = end


def advertising(packet: bytes, index: int) -> Iterator[tuple[str, int, int, bytes]]:
    """Return advertiser key, media ID, secondary-or-primary PHY, and AD data."""
    if len(packet) < MONITOR.size + 4:
        return
    opcode, controller, size = MONITOR.unpack_from(packet)
    if (
        opcode != EVENT_PACKET
        or controller != index
        or size != len(packet) - MONITOR.size
        or packet[6] != LE_META_EVENT
        or packet[7] != size - 2
    ):
        return
    kind, count = packet[8:10]
    at = 10
    for _ in range(count):
        if kind == LEGACY_REPORT and len(packet) - at >= 10:
            flags, addr_type = packet[at : at + 2]
            addr = packet[at + 2 : at + 8]
            n = packet[at + 8]
            start, end = at + 9, at + 9 + n
            at = end + 1  # RSSI, unused
            if at > len(packet):
                return
            if flags >= 4 or addr_type not in (0, 1):
                continue
            medium, phy = 1, 1
        elif kind == EXTENDED_REPORT and len(packet) - at >= 24:
            flags = struct.unpack_from("<H", packet, at)[0]
            addr_type = packet[at + 2]
            addr = packet[at + 3 : at + 9]
            phy = packet[at + 10] or packet[at + 9]
            start = at + 24
            end = start + packet[at + 23]
            at = end
            if end > len(packet):
                return
            # Ignore scan responses, anonymous advertisers, and incomplete fragments.
            if flags & 0x68 or addr_type not in (0, 1):
                continue
            medium = 1 if flags & 0x10 else 2
        else:
            return
        yield f"{addr_type}/{addr[::-1].hex(':')}", medium, phy, packet[start:end]


def capabilities(sys: Path = Path("/sys")) -> dict:
    bluetooth = sorted((sys / "class/bluetooth").glob("hci[0-9]*"))
    wifi = sorted((sys / "class/ieee80211").glob("phy*"))
    return {
        "architecture": os.uname().machine,
        "model": model(sys),
        "bluez_tools_present": bool(shutil.which("bluetoothctl")),
        "controllers": [{"name": device.name, "driver": driver(device)} for device in bluetooth],
        "wifi": [{"name": device.name, "driver": driver(device)} for device in wifi],
        "capabilities": {
            "bluetooth_legacy": "NOT_RUN" if bluetooth else "UNKNOWN",
            "bluetooth_extended": "NOT_RUN" if bluetooth else "UNKNOWN",
            "bluetooth_coded_phy": "NOT_RUN" if bluetooth else "UNKNOWN",
            "wifi_beacon": "UNSUPPORTED",
            "wifi_nan": "UNSUPPORTED",
        },
    }


def model(sys: Path):
    try:
        return (sys / "firmware/devicetree/base/model").read_text().rstrip("\0\n")
    except OSError:
        return None


def driver(device: Path):
    link = device / "device/driver"
    return link.resolve().name if link.is_symlink() else None


def bind_monitor(fd: int) -> None:
    """Python 3.12's Bluetooth socket address omits Linux's hci_channel."""
    address = struct.pack("=HHH", AF_BLUETOOTH, 0xFFFF, 2)
    bind = ctypes.CDLL(None, use_errno=True).bind
    bind.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    bind.restype = ctypes.c_int
    if bind(fd, address, len(address)):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


class Filter:
    def __init__(self):
        self.nonce = uuid4().bytes
        self.recent: dict[str, tuple[int, bytes, float | None]] = {}
        self.counts: Counter[str] = Counter()

    def observations(
        self, source: str, medium: int, counter: int, data: bytes, mono: int
    ) -> Iterator[bytes]:
        try:
            for raw in messages(data):
                item = decode(raw)
                self.counts[item["message_type"]] += 1
                if item["parse_status"] != "OK":
                    self.counts[item["parse_status"]] += 1
                    continue
                if item["message_type"] != "LOCATION":
                    continue
                stamp = item["reported_seconds_of_hour"]
                prior = self.recent.get(source)
                if prior and 0 <= mono - prior[0] < 3_000_000_000:
                    if prior[1] == raw:
                        self.counts["DUPLICATE"] += 1
                        continue
                    if (
                        stamp is not None
                        and prior[2] is not None
                        and ((stamp - prior[2] + 1800) % 3600 - 1800 < 0)
                    ):
                        self.counts["OUT_OF_ORDER"] += 1
                        continue
                self.recent[source] = (mono, raw, stamp)
                slot = mono // 600_000_000_000
                alias = hashlib.blake2s(
                    f"{source}/{slot}".encode(), key=self.nonce, digest_size=6
                ).digest()
                yield envelope(raw, medium, counter, int.from_bytes(alias, "big"))
        except ValueError as exc:
            self.counts[str(exc)] += 1


def capture(receiver, pipe, stats, stop, _binding, _test, paused):
    index = int(receiver["controller"][3:])
    allowed = set(receiver["authorized_advertisers"])
    filt = Filter()
    stats["hardware_capabilities"] = capabilities()
    while not stop.is_set():
        try:
            if not (Path("/sys/class/bluetooth") / f"hci{index}").exists():
                stats["connection"] = "WAITING_DEVICE"
            else:
                with closing(socket.socket(AF_BLUETOOTH, socket.SOCK_RAW, BTPROTO_HCI)) as monitor:
                    # HCI_DEV_NONE and HCI_CHANNEL_MONITOR. No scan or transmit commands.
                    bind_monitor(monitor.fileno())
                    stats["connections"] = stats.get("connections", 0) + 1
                    stats.update(connection="CONNECTED", connected_since_ns=time.monotonic_ns())
                    while not stop.is_set():
                        if not (Path("/sys/class/bluetooth") / f"hci{index}").exists():
                            break
                        if not select.select([monitor], [], [], 0.2)[0]:
                            continue
                        data = monitor.recv(4096)
                        if paused.is_set():
                            continue
                        for address, medium, phy, ad in advertising(data, index):
                            if address not in allowed:
                                continue
                            wall, mono = time.time_ns(), time.monotonic_ns()
                            for counter, wire in payloads(ad):
                                for item in filt.observations(address, medium, counter, wire, mono):
                                    stats["last_read_ns"] = mono
                                    matrix = stats["hardware_capabilities"]["capabilities"]
                                    matrix[
                                        "bluetooth_legacy" if medium == 1 else "bluetooth_extended"
                                    ] = "SUPPORTED"
                                    if phy == 3:
                                        matrix["bluetooth_coded_phy"] = "SUPPORTED"
                                    try:
                                        pipe.put_nowait((wall, mono, stats["connections"], item))
                                    except queue.Full:
                                        stats["queue_overflows"] += 1
                                        stats["dropped_bytes"] += len(item)
                                stats["packet_counts"] = dict(filt.counts)
                    stats["connection"] = "DISCONNECTED"
        except PermissionError:
            stats["connection"] = "PERMISSION_DENIED"
        except (OSError, AttributeError, TypeError):
            stats["connection"] = "NOT_AVAILABLE"
        stop.wait(2)
