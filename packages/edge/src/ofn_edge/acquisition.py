"""Linux read-only serial ownership, reconnect and bounded handoff."""

import fcntl
import os
import queue
import re
import resource
import select
import sqlite3
import stat
import termios
import threading
import time
import tomllib
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from .clock import observe
from .gnss_store import GNSS, Writer, event, exclusive, read, recover, save
from .gnss_stream import Stream
from .history_lifecycle import Retention, storage_metrics
from .linux_baud import UnsupportedBaudrate, set_speed
from .protocols import PROTOCOLS
from .provenance import PROCESS, config_digest

BAUD = (4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600)
CRSF_BAUD = (115200, 400000, 416666, 420000)
TTY = r"/dev/tty(?:USB|ACM|AMA|S|THS)[0-9]{1,4}"
STABLE = r"/dev/serial/by-(?:id|path)/[A-Za-z0-9_.:+-]+"
BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
LIMITS = {
    "segment_seconds": (900, 1, 86400),
    "segment_max_mib": (64, 1, 1024),
    "flush_interval_ms": (1000, 50, 5000),
    "durability_interval_ms": (5000, 50, 5000),
    "commit_interval_ms": (1000, 50, 5000),
    "max_buffer_mib": (1, 1, 16),
    "session_seconds": (3600, 10, 86400),
    "session_max_mib": (256, 1, 1024),
    "cleanup_interval_s": (300, 10, 86400),
    "warning_free_mib": (0, 0, 10000000),
    "reclaim_trigger_mib": (0, 0, 10000000),
    "reclaim_target_mib": (0, 0, 10000000),
    "min_free_mib": (1024, 1, 10000000),
    "max_history_mib": (0, 0, 10000000),
    "retention_days": (30, 1, 36500),
}


def home(key, default):
    value = Path(os.getenv("XDG_" + key + "_HOME", ""))
    return value if value.is_absolute() else Path.home() / default


def layout() -> dict:
    path = PROCESS.root.parent.parent / "maintenance/layout.json"
    if PROCESS.root.parent.name != "releases" or not path.exists():
        return {}
    return read(path)


def suffix():
    name = Path(layout().get("cli", "ofn-edge")).name
    if not re.fullmatch("ofn-edge(-[a-z][a-z0-9-]{0,39})?", name):
        raise ValueError("invalid instance")
    return name.removeprefix("ofn-edge")


def default_state(protocol="gnss"):
    return Path(
        layout()
        .get(protocol, {})
        .get("state", home("STATE", ".local/state") / (f"openfieldnet-{protocol}" + suffix()))
    )


def config_path(protocol="gnss"):
    return Path(
        layout()
        .get(protocol, {})
        .get("config", home("CONFIG", ".config") / "openfieldnet" / (protocol + suffix() + ".toml"))
    )


def valid_path(device, test=False):
    return bool(
        re.fullmatch(TTY, device)
        or re.fullmatch(STABLE, device)
        or (test and re.fullmatch("/dev/pts/[0-9]+", device))
    )


def load(path, protocol="gnss"):
    data = tomllib.loads(path.read_text())
    schema = {
        "node": {"id"},
        "receiver": {
            "id",
            "baudrate",
            "device",
            "read_only",
            "auto_reconnect",
            "serial",
            "vid",
            "pid",
            "port",
            "protocol",
            "enabled",
        },
        "storage": {
            "directory",
            "min_free_mib",
            "max_history_mib",
            "retention_days",
            "auto_delete",
            "allow_early_eviction",
            "protect_tagged_sessions",
            "cleanup_interval_s",
            "warning_free_mib",
            "reclaim_trigger_mib",
            "reclaim_target_mib",
        },
        "recording": {
            "enabled",
            "record_raw",
            "record_parsed",
            "segment_seconds",
            "segment_max_mib",
            "flush_interval_ms",
            "commit_interval_ms",
            "db_commit_interval_ms",
            "durability_interval_ms",
            "max_buffer_mib",
            "session_seconds",
            "session_max_mib",
            "compact_index",
        },
        "time": {
            "record_chrony_status",
            "pps_enabled",
            "record_system_clock",
            "record_monotonic_clock",
            "record_gnss_clock",
        },
    }
    if protocol == "remoteid":
        schema["receiver"] = {
            "id",
            "enabled",
            "controller",
            "authorized_advertisers",
            "share_positions",
            "read_only",
        }
    if type(data.get("version")) is not int or data.pop("version") != 1:
        raise ValueError("require GNSS config v1")
    for key, table in data.items():
        if key not in schema or not isinstance(table, dict) or table.keys() - schema[key]:
            raise ValueError("unknown GNSS setting")
    r = data["receiver"]
    if protocol not in PROTOCOLS:
        raise ValueError("unknown recorder")
    rates = CRSF_BAUD if protocol == "crsf" else BAUD
    wire = "auto" if protocol == "gnss" else protocol
    if type(r.get("enabled", protocol in ("gnss", "crsf"))) is not bool:
        raise ValueError("enabled must be boolean")
    r.setdefault("enabled", protocol in ("gnss", "crsf"))
    if protocol == "remoteid":
        allow = r.get("authorized_advertisers", [])
        if (
            not re.fullmatch(r"hci[0-9]{1,4}", r["controller"])
            or not isinstance(allow, list)
            or len(allow) > 32
            or any(not re.fullmatch(r"[01]/(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", x) for x in allow)
            or len(allow) != len(set(allow))
            or (r["enabled"] and not allow)
            or type(r.get("share_positions", False)) is not bool
        ):
            raise ValueError(
                "Remote ID requires a controller and an explicit bench advertiser list"
            )
    elif (
        not valid_path(r["device"])
        or r["device"].endswith(("/.", "/.."))
        or type(r["baudrate"]) is not int
        or r["baudrate"] not in rates
        or r.get("protocol", wire) != wire
    ):
        raise ValueError("invalid tty, baudrate or protocol")
    for key in ("node", "receiver"):
        if not re.fullmatch("[a-zA-Z0-9_-]{1,63}", data[key]["id"]):
            raise ValueError("invalid identity")
    storage = data["storage"]
    root = Path(storage["directory"]).expanduser()
    if (
        (
            path == config_path(protocol)
            and layout().get(protocol)
            and root != default_state(protocol)
        )
        or not root.is_absolute()
        or root.resolve() != root
        or root.name in ("openfieldnet-edge", "releases")
        or root == Path.home()
        or (root / "edge.db").exists()
        or any((root / f"{other}.db").exists() for other in PROTOCOLS if other != protocol)
    ):
        raise ValueError("use dedicated absolute recorder state")
    rec = data.get("recording", {})
    clock = data.get("time", {})
    if (
        clock.get("pps_enabled", False) is not False
        or r.get("read_only") is not True
        or any(
            table.get(k, True) is not True
            for table in (rec, clock)
            for k in (
                "enabled",
                "record_raw",
                "record_parsed",
                "record_system_clock",
                "record_monotonic_clock",
                "record_gnss_clock",
            )
        )
    ):
        raise ValueError("requires read-only dual recording without PPS")
    if type(rec.get("compact_index", False)) is not bool:
        raise ValueError("compact_index must be boolean")
    cfg = {
        "root": root,
        "compact_index": rec.get("compact_index", False),
        "receiver": r,
        "node_id": data["node"]["id"],
        "chrony": clock.get("record_chrony_status", True),
        "config_digest": config_digest(path),
    }
    if type(cfg["chrony"]) is not bool or type(r.get("auto_reconnect", True)) is not bool:
        raise ValueError("boolean required")
    for key, default_flag in (
        ("auto_delete", False),
        ("allow_early_eviction", False),
        ("protect_tagged_sessions", True),
    ):
        flag = storage.get(key, default_flag)
        if type(flag) is not bool:
            raise ValueError(key)
        cfg[key] = flag
    if "db_commit_interval_ms" in rec:
        if (
            "commit_interval_ms" in rec
            and rec["commit_interval_ms"] != rec["db_commit_interval_ms"]
        ):
            raise ValueError("conflicting SQLite commit intervals")
        rec["commit_interval_ms"] = rec["db_commit_interval_ms"]
    for key, (default, low, high) in LIMITS.items():
        value = rec.get(key, storage.get(key, default))
        if type(value) is not int or not low <= value <= high:
            raise ValueError(key)
        cfg[key] = value
    for key in ("reclaim_trigger_mib", "reclaim_target_mib", "warning_free_mib"):
        if cfg[key] and cfg[key] < cfg["min_free_mib"]:
            raise ValueError(f"{key} below min_free_mib")
    if cfg["reclaim_target_mib"] and cfg["reclaim_target_mib"] < cfg["reclaim_trigger_mib"]:
        raise ValueError("reclaim_target_mib below reclaim_trigger_mib")
    return cfg


def identify(device, test=False):
    path = Path(device)
    if not valid_path(device, test):
        raise ValueError("unsupported tty")
    target = path.resolve(strict=True)
    if (
        not valid_path(str(target), test)
        or target.parent != Path("/dev")
        and not test
        or (target != path and not re.fullmatch(STABLE, device))
    ):
        raise ValueError("unsafe tty link")
    info = target.stat()
    if not stat.S_ISCHR(info.st_mode):
        raise ValueError("not a character device")
    sysfs = (Path("/sys/class/tty") / target.name / "device").resolve()
    result = {
        "device": device,
        "target": str(target),
        "driver": None,
        "vid": None,
        "pid": None,
        "serial": None,
        "port": None,
    }
    for folder in (sysfs, *sysfs.parents):
        if (folder / "driver").is_symlink() and result["driver"] is None:
            result["driver"] = (folder / "driver").resolve().name
        if (folder / "idVendor").is_file():
            result["port"] = folder.name
            for field, name in (("vid", "idVendor"), ("pid", "idProduct"), ("serial", "serial")):
                if (folder / name).is_file():
                    result[field] = (folder / name).read_text().strip()[:128]
            break
    if not result["port"] and target.parent == Path("/dev"):
        result["port"] = (
            target.name
            if result["driver"] and not target.name.startswith(("ttyUSB", "ttyACM"))
            else None
        )
    if target.name.startswith(("ttyUSB", "ttyACM")) and not result["port"]:
        raise ValueError("USB identity missing")
    return result


def devices():
    for pattern in (
        "ttyUSB*",
        "ttyACM*",
        "ttyAMA*",
        "ttyS*",
        "ttyTHS*",
        "serial/by-id/*",
        "serial/by-path/*",
    ):
        for path in Path("/dev").glob(pattern):
            try:
                yield identify(str(path)) | {"readable": os.access(path, os.R_OK)}
            except (ValueError, OSError):
                continue


@contextmanager
def opened(receiver, baud, test=False, binding=None):
    identity = identify(receiver["device"], test)
    if any(k in receiver and receiver[k] != identity[k] for k in ("vid", "pid", "serial", "port")):
        raise ValueError("receiver mismatch")
    fd = os.open(identity["target"], os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (
            not os.path.samestat(os.fstat(fd), os.stat(receiver["device"]))
            or identity != identify(receiver["device"], test)
            or not os.isatty(fd)
        ):
            raise ValueError("device changed")
        signature = {k: identity[k] for k in ("vid", "pid", "driver", "serial", "port")}
        if binding is not None and binding.exists() and read(binding) != signature:
            raise ValueError("identity changed")
        set_speed(fd, baud)
        yield fd, identity
    finally:
        os.close(fd)


def probe(r, scan=False):
    for baud in BAUD if scan else (r["baudrate"],):
        with opened(r, baud) as (fd, identity):
            stream = Stream()
            until = time.monotonic() + 4
            count = 0
            while time.monotonic() < until:
                if select.select([fd], [], [], 0.2)[0]:
                    data = os.read(fd, 16384)
                    if not data:
                        break
                    for _, _, _, status, values in stream.feed(data):
                        count = count + 1 if status == "OK" and not values.get("invalid") else 0
                        if count >= 3:
                            return {"device": identity, "baudrate": baud, "consecutive": count}
    return {"baudrate": "UNKNOWN"}


def capture(r, pipe, stats, stop, binding, test, paused=None):
    epoch = 0
    while not stop.is_set():
        try:
            with opened(r, r["baudrate"], test, binding) as (fd, ident):
                signature = {k: ident[k] for k in ("vid", "pid", "driver", "serial", "port")}
                if binding.exists() and read(binding) != signature:
                    raise ValueError("identity changed")
                if not binding.exists():
                    save(binding, signature)
                epoch += 1
                stats.update(
                    device=ident,
                    connection="CONNECTED",
                    connections=epoch,
                    fix_valid=None,
                    connected_since_ns=time.monotonic_ns(),
                )
                while not stop.is_set():
                    if paused is not None and paused.is_set():
                        stop.wait(0.2)
                        continue
                    if not select.select([fd], [], [], 0.2)[0]:
                        continue
                    try:
                        data = os.read(fd, 16384)
                    except BlockingIOError:
                        # Readiness is advisory on a nonblocking tty. The open
                        # device and its input generation are still valid.
                        continue
                    wall, mono = time.time_ns(), time.monotonic_ns()
                    if not data:
                        raise OSError("disconnected")
                    stats["bytes_received"] += len(data)
                    stats["last_read_ns"] = mono
                    try:
                        pipe.put_nowait((wall, mono, epoch, data))
                    except queue.Full:
                        stats["queue_overflows"] += 1
                        stats["dropped_bytes"] += len(data)
                        epoch += 1
        except UnsupportedBaudrate:
            stats["connection"] = "UNSUPPORTED_BAUDRATE"
        except BlockingIOError:
            stats["connection"] = "DEVICE_BUSY"
        except PermissionError:
            stats["connection"] = "PERMISSION_DENIED"
        except (OSError, termios.error):
            stats["connection"] = "DISCONNECTED" if epoch else "WAITING_DEVICE"
        except ValueError:
            stats["connection"] = "IDENTITY_MISMATCH"
        if not r.get("auto_reconnect", True):
            stop.set()
        stop.wait(1)


def clocks(stats, stop, chrony):
    while not stop.is_set():
        stats["clock"] = observe(stats["node_id"], BOOT, "chrony" if chrony else "system")
        if chrony and stats["clock"]["state"] == "UNAVAILABLE":
            stats["clock"] = observe(stats["node_id"], BOOT, "system")
        stop.wait(60)


def observation_state(stats, now_ns):
    if stats.get("connection") != "CONNECTED":
        return stats.get("connection", "WAITING_DEVICE")
    last = stats.get("last_observation_ns")
    generation = stats.get("connected_since_ns")
    if (
        last is None
        or (generation is not None and last < generation)
        or (
            generation is None
            and stats.get("connections") != stats.get("last_observation_generation")
        )
    ):
        return "NO_VALID_FRAMES"
    return "STALE" if now_ns - last > 3_000_000_000 else "CONNECTED"


def record(cfg, stop, duration=None, test=False, fmt=GNSS, *, provider=capture):
    root = cfg["root"]
    r = cfg["receiver"]
    if not r.get("enabled", fmt.name in ("gnss", "crsf") or test):
        return {"state": "DISABLED", "protocol": fmt.name}
    with exclusive(root, fmt):
        started = time.monotonic()
        recovery = recover(root, fmt=fmt)
        meta = {
            "node_id": cfg["node_id"],
            "receiver_id": r["id"],
            "boot_id": BOOT,
            "source": "SYNTHETIC_PTY"
            if test
            else "LINUX_BLE"
            if fmt.name == "remoteid"
            else "LINUX_SERIAL",
            "version": PROCESS.version,
            "build": PROCESS.running,
            "pid": os.getpid(),
            "config_sha256": cfg["config_digest"],
        }
        if fmt.name == "remoteid":
            meta["share_positions"] = r.get("share_positions", False)
        else:
            meta["baudrate"] = r["baudrate"]
        passive_crsf = fmt.name != "gnss"
        if passive_crsf:
            meta["protocol"] = fmt.name
        w = Writer(root, meta, cfg, fmt)
        paused = threading.Event()
        s = w.stats
        input_state = {
            "bytes_received": 0,
            "queue_overflows": 0,
            "dropped_bytes": 0,
            "node_id": cfg["node_id"],
        }
        counters = ("queue_overflows", "dropped_bytes")
        previous_input = {key: 0 for key in counters}
        global_status: dict = {}
        wake = threading.Event()
        manager = Retention(root, fmt, cfg)
        if cfg["max_history_mib"]:
            w.apply_quota_snapshot(manager.footprint(), w.total)
        prior_cleaning = 0.0
        quota_generation = None

        def transfer():
            for key in (
                "device",
                "connection",
                "connections",
                "connected_since_ns",
                "last_read_ns",
                "clock",
                "packet_counts",
                "hardware_capabilities",
            ):
                if key in input_state:
                    s[key] = input_state[key]
            for key in counters:
                count = input_state[key]
                s[key] += count - previous_input[key]
                if key == "dropped_bytes":
                    s["bytes_received"] += count - previous_input[key]
                previous_input[key] = count
            s.update(
                {
                    key: value
                    for key, value in global_status.copy().items()
                    if key != "quota_measurement"
                }
            )

        if passive_crsf:
            s.update(crc_ok_frames=0, crc_error_frames=0, valid_frames=0)
        s["recovery_counts"] = dict(Counter(recovery.values()))
        s["recovery"] = recovery
        pipe: queue.Queue = queue.Queue(256)
        reader = threading.Thread(
            target=provider,
            args=(
                r,
                pipe,
                input_state,
                stop,
                root / ("identity-" + r["id"] + ".json"),
                test,
                paused,
            ),
            daemon=True,
        )
        clock = threading.Thread(
            target=clocks, args=(input_state, stop, cfg["chrony"]), daemon=True
        )
        maintenance_stop = threading.Event()

        def maintenance():
            while not maintenance_stop.is_set():
                try:
                    writer = w
                    accepted = writer.total
                    plan = manager.cycle()
                    global_status["retention"] = plan
                    global_status["storage_metrics"] = storage_metrics(root, fmt)
                    if cfg["max_history_mib"]:
                        global_status["quota_measurement"] = (
                            writer.stats["session_id"],
                            accepted,
                            manager.footprint() if plan.get("results") else plan["history_bytes"],
                            time.monotonic_ns(),
                        )
                except (OSError, KeyError, TypeError, ValueError, sqlite3.Error) as exc:
                    global_status["retention"] = {"state": "DEGRADED", "error": type(exc).__name__}
                wake.wait(cfg.get("cleanup_interval_s", 300))
                wake.clear()
                if maintenance_stop.wait(1):
                    break

        cleaner = threading.Thread(target=maintenance, daemon=True, name=fmt.name + "-retention")
        reader.start()
        clock.start()
        cleaner.start()
        prev = None
        last_status = 0.0
        last_sample = 0.0
        try:
            while not stop.is_set() or not pipe.empty() or reader.is_alive():
                if duration and time.monotonic() - started >= duration:
                    stop.set()
                if not reader.is_alive() and not stop.is_set():
                    raise RuntimeError("reader stopped")
                try:
                    item = pipe.get(timeout=0.05)
                    s["bytes_received"] += len(item[3])
                    w.append(item)
                except queue.Empty:
                    pass
                tick = time.monotonic()
                if tick >= w.due:
                    w.sync()
                if (
                    s["bytes_written"]
                    and not duration
                    and not test
                    and not stop.is_set()
                    and (
                        tick - w.start >= cfg.get("session_seconds", 3600)
                        or s["bytes_written"] >= cfg.get("session_max_mib", 256) * 1024**2
                    )
                ):
                    transfer()
                    prior = w.close("ROTATION")
                    for key in ("first_valid_frame_ns", "first_valid_durable_evidence_ns"):
                        if prior.get(key):
                            global_status.setdefault("process_" + key, prior[key])
                    previous_usage = w.quota_snapshot_bytes + w.total - w.quota_snapshot_offset
                    w = Writer(root, meta | {"previous_session_id": prior["session_id"]}, cfg, fmt)
                    if cfg["max_history_mib"]:
                        w.apply_quota_snapshot(previous_usage, w.total)
                    s = w.stats
                    prev = None
                    wake.set()
                if tick - last_status >= 1:
                    transfer()
                    measurement = global_status.get("quota_measurement")
                    if (
                        measurement
                        and measurement[0] == s["session_id"]
                        and measurement[3] != quota_generation
                    ):
                        _, accepted, used, quota_generation = measurement
                        w.apply_quota_snapshot(used, accepted)
                    last_status = tick
                    s["queue"] = pipe.qsize()
                    s["state"] = (
                        "STORAGE_BLOCKED"
                        if not w.space()
                        else "RECORDING"
                        if s.get("connection") == "CONNECTED"
                        else s.get("connection", "WAITING_DEVICE")
                    )
                    cap_bytes = cfg["max_history_mib"] * 1024**2
                    trigger = max(cfg["min_free_mib"], cfg.get("reclaim_trigger_mib", 0)) * 1024**2
                    if (
                        cfg.get("auto_delete")
                        and tick - prior_cleaning >= 10
                        and ((cfg.get("auto_delete") and s["free_bytes"] <= trigger) or cap_bytes)
                    ):
                        # Update the finite quota regularly and expedite local reclamation.
                        prior_cleaning = tick
                        wake.set()
                    if s["state"] == "STORAGE_BLOCKED":
                        paused.set()
                    else:
                        paused.clear()
                        if passive_crsf:
                            s["state"] = observation_state(s, time.monotonic_ns())
                    current = (s["state"], s["dropped_bytes"], s["sqlite"], s.get("connections"))
                    if current != prev:
                        if passive_crsf and s["state"] != "CONNECTED":
                            s["last_anomaly"] = s["state"]
                        event(
                            w.folder,
                            s["state"],
                            dropped_bytes=s["dropped_bytes"],
                            sqlite=s["sqlite"],
                            connection=s.get("connections"),
                            device=s.get("device"),
                        )
                        prev = current
                    if time.monotonic() - last_sample >= 30:
                        last_sample = time.monotonic()
                        usage = resource.getrusage(resource.RUSAGE_SELF)
                        s.update(
                            cpu_s=usage.ru_utime + usage.ru_stime, rss_peak_kib=usage.ru_maxrss
                        )
                        try:
                            io = Path("/proc/self/io").read_text()
                            s["process_write_bytes"] = int(
                                io.split("\nwrite_bytes: ")[1].split()[0]
                            )
                            temp = (
                                float(Path("/sys/class/thermal/thermal_zone0/temp").read_text())
                                / 1000
                            )
                            s["peak_temperature_c"] = max(s.get("peak_temperature_c", temp), temp)
                        except (ValueError, IndexError, OSError):
                            pass
                        event(
                            w.folder,
                            "RESOURCE",
                            cpu_s=s["cpu_s"],
                            rss_kib=s["rss_peak_kib"],
                            temperature_max=s.get("peak_temperature_c"),
                            write_bytes=s.get("process_write_bytes"),
                            clock=s.get("clock"),
                        )
                    w.publish()
            transfer()
            return w.close()
        except OSError:
            s.update(state="STORAGE_BLOCKED", error="WRITE_FAILED")
            if passive_crsf and w.fp is not None:
                w.fp.close()
                w.idx.close()
            w.publish()
            raise
        finally:
            stop.set()
            maintenance_stop.set()
            wake.set()
            reader.join(2)
            cleaner.join(1)


def snapshot(root=None, protocol="gnss"):
    try:
        s = read((root or default_state(protocol)) / "status.json")
        if s.get("protocol", "gnss") != protocol:
            raise ValueError("snapshot protocol mismatch")
        age = (time.monotonic_ns() - s["updated_ns"]) / 1e9
        s["age_s"] = age
        if s["boot_id"] != BOOT or not 0 <= age <= 3 or s["state"] in ("SEALED", "PARTIAL"):
            s.update(connection="UNKNOWN", fresh=False, fix_valid=None)
        else:
            s["fresh"] = True
        s["frame_age_s"] = (
            (time.monotonic_ns() - s["last_frame_ns"]) / 1e9
            if s.get("last_frame_ns") and s["boot_id"] == BOOT
            else None
        )
        last = s.get("fix_observed_ns")
        age_fix = (time.monotonic_ns() - last) / 1e9 if last and s["boot_id"] == BOOT else None
        s["fix_age_s"] = age_fix
        if s.get("connection") != "CONNECTED" or age_fix is None or not 0 <= age_fix <= 3:
            s["fix_valid"] = None
        return s
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return {"state": "UNKNOWN", "fresh": False}
