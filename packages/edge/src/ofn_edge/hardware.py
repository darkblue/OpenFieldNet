"""Read-only discovery and observation providers."""

import fcntl
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import stat
import struct
from pathlib import Path
from typing import Any, Protocol

from .config import Config


class HardwareProvider(Protocol):
    source: str

    def start(self) -> None: ...
    def sample(self) -> dict[str, Any]: ...
    def close(self) -> None: ...


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return None


def number(path: Path) -> int | None:
    try:
        return int(read_text(path) or "")
    except ValueError:
        return None


def status(value: Any) -> dict[str, Any]:
    return {"state": "AVAILABLE" if value else "NOT_AVAILABLE", "value": value}


def json_input(path: Path) -> Any:
    with path.open("rb") as stream:
        raw = stream.read(262145)
    if len(raw) > 262144:
        raise ValueError("Hardware input exceeds 256 KiB")
    return json.loads(raw)


class MockProvider:
    source = "MOCK"

    def __init__(self, scenario: Path | None):
        self.path = scenario
        self.step = 0

    def start(self) -> None:
        pass

    def sample(self) -> dict[str, Any]:
        self.step += 1
        view: dict[str, Any] = {
            "serial": [{"name": "mock-serial", "data_hex": "4f464e", "validity": "simulated"}],
            "usb": [{"name": "mock-usb"}],
            "network": [{"name": "mock0", "type": "Virtual", "carrier": True}],
            "camera": [{"name": "mock-camera"}],
            "temperature_c": 31.5,
            "power": {"status": "mock-powered"},
            "cpu_pressure": "normal",
        }
        if self.path:
            patch = json_input(self.path)
            if not isinstance(patch, dict) or patch.keys() - view.keys():
                raise ValueError("Unknown mock capability")
            view.update(patch)
        return {name: status(data) for name, data in view.items()}

    def close(self) -> None:
        pass


class SerialInput:
    """An explicitly configured character device, with no port reconfiguration."""

    def __init__(self, path: Path):
        self.path = path
        self.fd: int | None = None

    def read(self) -> dict[str, Any]:
        try:
            path_device = self.path.lstat()
            identity = (path_device.st_dev, path_device.st_ino, path_device.st_rdev)
            if self.fd is not None:
                active = os.fstat(self.fd)
                if identity != (active.st_dev, active.st_ino, active.st_rdev):
                    self.close()
            if not stat.S_ISCHR(path_device.st_mode):
                return {"state": "NOT_AVAILABLE", "reason": "not_character_device"}
            if self.fd is None:
                self.fd = os.open(
                    self.path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW
                )
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                active = os.fstat(self.fd)
                if identity != (active.st_dev, active.st_ino, active.st_rdev):
                    self.close()
                    return {"state": "NOT_AVAILABLE", "reason": "device_changed"}
            device = {"receiver": self.path.name, "device_instance": "-".join(map(str, identity))}
            try:
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                return {"state": "AVAILABLE", "reason": "no_data", "bytes": 0, **device}
            if chunk:
                return {
                    "state": "AVAILABLE",
                    "bytes": len(chunk),
                    "data_hex": chunk.hex(),
                    **device,
                }
        except PermissionError:
            self.close()
            return {"state": "NOT_AVAILABLE", "reason": "permission_denied"}
        except OSError:
            self.close()
            return {"state": "NOT_AVAILABLE", "reason": "device_missing_or_io_error"}
        self.close()
        return {"state": "NOT_AVAILABLE", "reason": "end_of_input"}

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def network_interfaces(root: Path) -> list[dict[str, Any]]:
    rows = []
    ipv6: dict[str, list[str]] = {}
    for line in (read_text(Path("/proc/net/if_inet6")) or "").splitlines():
        parts = line.split()
        if len(parts) == 6:
            ipv6.setdefault(parts[-1], []).append(str(ipaddress.IPv6Address(int(parts[0], 16))))
    for entry in sorted(root.glob("class/net/*"))[:128]:
        kind = "Virtual"
        if (entry / "wireless").exists() or (entry / "phy80211").exists():
            kind = "Wi-Fi"
        elif entry.name.startswith(("ww", "rmnet", "ccmni")):
            kind = "Cellular"
        elif re.search(r"/usb[0-9]+/", str(entry.resolve())):
            kind = "USB Network"
        elif (entry / "device").exists():
            kind = "Ethernet"
        ipv4: str | None = None
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as query:
                result = fcntl.ioctl(
                    query.fileno(), 0x8915, struct.pack("256s", entry.name.encode())
                )
                ipv4 = socket.inet_ntoa(result[20:24])
        except OSError:
            pass
        rows.append(
            {
                "name": entry.name,
                "type": kind,
                "type_source": "sysfs heuristic",
                "carrier": number(entry / "carrier"),
                "operstate": read_text(entry / "operstate"),
                "ipv4": ipv4,
                "ipv6": ipv6.get(entry.name, []),
                "ip_observed": bool(ipv4 or ipv6.get(entry.name)),
                "rx_bytes": number(entry / "statistics/rx_bytes"),
                "tx_bytes": number(entry / "statistics/tx_bytes"),
            }
        )
    return rows


class LinuxProvider:
    source = "LINUX"

    def __init__(self, serial: Path | None, *, protocol: str = "raw", sysfs: Path = Path("/sys")):
        self.serial = SerialInput(serial) if serial else None
        self.sysfs = sysfs
        from .gnss import NmeaInput

        self.nmea = NmeaInput() if serial and protocol == "nmea" else None
        self.serial_instance: str | None = None
        self.telemetry = None
        if serial and protocol == "mavlink":
            try:
                from ofn_mavlink.serial_input import SerialTelemetry
            except ImportError as error:
                raise ValueError(
                    "MAVLink serial requires the ofn-mavlink runtime package"
                ) from error
            self.telemetry = SerialTelemetry()

    def start(self) -> None:
        pass

    def sample(self) -> dict[str, Any]:
        root = self.sysfs
        data: dict[str, Any] = self.serial.read() if self.serial else {"state": "DISABLED"}
        instance = data.get("device_instance")
        if self.telemetry:
            if instance != self.serial_instance:
                self.telemetry.reset()
            if data["state"] != "AVAILABLE":
                self.telemetry.reset()
            elif data.get("data_hex"):
                data["mavlink"] = self.telemetry.read(bytes.fromhex(data["data_hex"]))
        if self.nmea:
            if instance != self.serial_instance:
                self.nmea.reset()
            if data.get("data_hex"):
                data["gnss"] = self.nmea.read(bytes.fromhex(data["data_hex"]), data["receiver"])
            else:
                data["gnss"] = {
                    "source": "LINUX_SERIAL_NMEA",
                    "quality": "UNKNOWN",
                    "reason": data.get("reason", "not_available"),
                }
        self.serial_instance = instance
        return {
            "serial": status(
                sorted(
                    {
                        str(path)
                        for pattern in ("ttyUSB*", "ttyACM*", "ttyAMA*", "ttyS*")
                        for path in Path("/dev").glob(pattern)
                    }
                )[:128]
            ),
            "serial_input": data,
            "usb": status(
                [
                    {"name": node.name, "vendor": value, "product": read_text(node / "idProduct")}
                    for node in sorted((root / "bus/usb/devices").glob("*"))[:128]
                    if (value := read_text(node / "idVendor")) is not None
                ]
            ),
            "camera": status(sorted(str(node) for node in Path("/dev").glob("video*"))[:32]),
            "network": status(network_interfaces(root)),
            "temperature_c": status(
                [
                    {"sensor": path.parent.name, "value": reading / 1000}
                    for path in sorted(root.glob("class/thermal/thermal_zone*/temp"))[:32]
                    if (reading := number(path)) is not None
                ]
            ),
            "power": status(
                [
                    {
                        "name": node.name,
                        "status": read_text(node / "status"),
                        "capacity_pct": number(node / "capacity"),
                        "online": number(node / "online"),
                    }
                    for node in sorted(root.glob("class/power_supply/*"))[:32]
                ]
            ),
        }

    def close(self) -> None:
        if self.serial:
            self.serial.close()


def provider_for(config: Config) -> HardwareProvider:
    if config.provider == "linux":
        return LinuxProvider(config.serial, protocol=config.serial_protocol)
    return MockProvider(config.scenario)


def resources(state: Path) -> dict[str, Any]:
    memory = read_text(Path("/proc/meminfo")) or ""
    uptime = read_text(Path("/proc/uptime"))
    total = re.search(r"^MemTotal:\s+(\d+)\s+kB", memory, re.MULTILINE)
    disk = shutil.disk_usage(state)
    return {
        "source": "LINUX_PROCESS",
        "architecture": platform.machine(),
        "os": platform.platform(),
        "memory_capacity_bytes": int(total.group(1)) * 1024 if total else None,
        "uptime_s": float(uptime.split()[0]) if uptime else None,
        "disk_total_bytes": disk.total,
        "disk_free_bytes": disk.free,
    }
