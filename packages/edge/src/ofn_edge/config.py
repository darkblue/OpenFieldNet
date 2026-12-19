"""Local, versioned TOML settings. Secrets are supplied as separate files."""

import ipaddress
import math
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

STATIONS = {"fixed-station", "vehicle-station", "vessel-station", "portable-station"}
PROFILES = STATIONS | {"robot-edge", "cloud", "simulation"}


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Config:
    node_id: str
    profile: str
    state: Path
    provider: str
    seconds: float
    quota: int
    reserve_bytes: int
    scenario: Path | None
    serial: Path | None
    serial_protocol: str
    gnss_replay: Path | None
    media: str
    media_input: str | None
    media_backend: str
    center: str | None
    listen: str
    port: int
    token: Path | None
    log_bytes: int
    mqtt_host: str | None
    mqtt_port: int
    mqtt_certs: Path | None
    min_retention_seconds: int = 0
    camera: Path | None = None
    history_auto_delete: bool = False
    history_retention_days: int = 30
    history_cleanup_interval: int = 300


def choice(table: dict[str, Any], key: str, values: set[str], default: str) -> str:
    value = table.get(key, default)
    if not isinstance(value, str) or value not in values:
        raise ConfigurationError(f"{key}: expected one of {', '.join(sorted(values))}")
    return value


def integer(table: dict[str, Any], key: str, minimum: int, maximum: int, default: int) -> int:
    n = table.get(key, default)
    if type(n) is not int or not minimum <= n <= maximum:
        raise ConfigurationError(f"{key}: expected integer in {minimum}..{maximum}")
    return n


def optional_text(table: dict[str, Any], key: str) -> str | None:
    value = table.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 4096 or "\x00" in value:
        raise ConfigurationError(f"{key}: expected a non-empty string")
    return value


def load(path: Path) -> Config:
    with path.open("rb") as stream:
        raw = tomllib.load(stream)
    schema = {
        "node": {"id", "profile"},
        "storage": {
            "directory",
            "max_records",
            "min_free_bytes",
            "min_retention_seconds",
            "auto_delete",
            "retention_days",
            "cleanup_interval_s",
        },
        "hardware": {"provider", "scenario", "serial", "serial_protocol", "gnss_replay", "camera"},
        "runtime": {"sample_interval", "log_bytes"},
        "diagnostics": {"listen", "port", "token_file"},
        "communication": {"center_https", "mqtt_host", "mqtt_port", "mqtt_certs"},
        "media": {"provider", "source", "backend"},
    }
    version = raw.pop("version", None)
    if type(version) is not int or version != 1:
        raise ConfigurationError("version: expected 1")
    for name, table in raw.items():
        if name not in schema or not isinstance(table, dict) or table.keys() - schema[name]:
            raise ConfigurationError(f"{name}: unknown section or option")

    def section(name: str) -> dict[str, Any]:
        return raw.get(name, {})

    def location(table: dict[str, Any], key: str) -> Path | None:
        value = optional_text(table, key)
        return (path.absolute().parent / value).absolute() if value else None

    node, disk, hw = (section(key) for key in ("node", "storage", "hardware"))
    runtime, diag, link, media = (
        section(key) for key in ("runtime", "diagnostics", "communication", "media")
    )
    identity = optional_text(node, "id")
    if not identity or re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", identity) is None:
        raise ConfigurationError("node.id: expected 1..63 lowercase letters, digits or dashes")
    directory = location(disk, "directory")
    if directory is None:
        raise ConfigurationError("storage.directory is required")
    profile = choice(node, "profile", PROFILES, "robot-edge")
    provider = choice(hw, "provider", {"mock", "linux"}, "mock")
    scenario, serial, gnss = (location(hw, key) for key in ("scenario", "serial", "gnss_replay"))
    if provider == "linux" and (scenario or gnss) or provider == "mock" and serial:
        raise ConfigurationError("Separate mock inputs from the Linux serial provider")
    if serial and (
        serial.parent != Path("/dev")
        or re.fullmatch(r"tty(?:USB|ACM|AMA|S|THS)[0-9]{1,4}", serial.name) is None
    ):
        raise ConfigurationError("serial: select an explicit Linux tty under /dev")
    serial_protocol = choice(hw, "serial_protocol", {"raw", "mavlink", "nmea"}, "raw")
    if serial_protocol != "raw" and not serial:
        raise ConfigurationError("This protocol requires an explicit Linux serial source")
    camera = location(hw, "camera")
    if camera and (
        provider != "linux"
        or camera.parent != Path("/dev")
        or not re.fullmatch(r"video[0-9]{1,4}", camera.name)
    ):
        raise ConfigurationError("camera: select an explicit Linux /dev/videoN device")
    period = runtime.get("sample_interval", 1)
    if type(period) not in (int, float) or not math.isfinite(period) or not 0.1 <= period <= 300:
        raise ConfigurationError("sample_interval: expected 0.1..300 seconds")
    listen = optional_text(diag, "listen") or "127.0.0.1"
    if not ipaddress.IPv4Address(listen).is_loopback:
        raise ConfigurationError("Diagnostics must listen on an IPv4 loopback address")
    port = integer(diag, "port", 0, 65535, 0)
    token = location(diag, "token_file")
    if port and not token:
        raise ConfigurationError("Diagnostics require a token file")
    center = optional_text(link, "center_https")
    if center:
        url = urlsplit(center)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.port == 0
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ConfigurationError(
                "center_https: expected an HTTPS health URL without credentials"
            )
    mqtt_host = optional_text(link, "mqtt_host")
    mqtt_certs = location(link, "mqtt_certs")
    if bool(mqtt_host) != bool(mqtt_certs) or (
        mqtt_host is not None and re.fullmatch(r"[A-Za-z0-9.-]+", mqtt_host) is None
    ):
        raise ConfigurationError("MQTT requires a broker hostname and mTLS certificate directory")
    media_provider = choice(media, "provider", {"none", "synthetic", "recorded", "rtsp"}, "none")
    source = optional_text(media, "source")
    if media_provider == "recorded":
        source = str(path.absolute().parent / source) if source else None
    elif media_provider == "rtsp" and source:
        rtsp = urlsplit(source)
        if (
            rtsp.scheme not in ("rtsp", "rtsps")
            or not rtsp.hostname
            or rtsp.username
            or rtsp.password
        ):
            raise ConfigurationError("media.source: expected an RTSP URL without credentials")
    if media_provider in ("recorded", "rtsp") and not source:
        raise ConfigurationError("media.source is required")
    if media_provider == "synthetic" and provider != "mock":
        raise ConfigurationError("Synthetic camera requires the mock profile")
    auto_delete = disk.get("auto_delete", False)
    if type(auto_delete) is not bool:
        raise ConfigurationError("storage.auto_delete: expected boolean")
    return Config(
        identity,
        profile,
        directory,
        provider,
        float(period),
        integer(disk, "max_records", 1, 100000, 2000),
        integer(disk, "min_free_bytes", 0, 2**40, 16 * 1024 * 1024),
        scenario,
        serial,
        serial_protocol,
        gnss,
        media_provider,
        source,
        choice(media, "backend", {"ffprobe", "gstreamer"}, "ffprobe"),
        center,
        listen,
        port,
        token,
        integer(runtime, "log_bytes", 1024, 2**30, 262144),
        mqtt_host,
        integer(link, "mqtt_port", 1, 65535, 8883),
        mqtt_certs,
        integer(disk, "min_retention_seconds", 0, 31_536_000, 0),
        camera,
        auto_delete,
        integer(disk, "retention_days", 1, 36500, 30),
        integer(disk, "cleanup_interval_s", 10, 86400, 300),
    )
