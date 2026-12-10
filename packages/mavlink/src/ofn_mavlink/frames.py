"""Lossless decoding for known MAVLink telemetry using the upstream dialect."""

import math
from dataclasses import dataclass
from typing import Any

from pymavlink.dialects.v20 import ardupilotmega  # type: ignore[import-untyped]

from .backends import PX4

SOURCE = PX4.identity
RAW_TOPIC = f"ofn/v1/mavlink/{SOURCE}/raw"
STATUS_TOPIC = f"ofn/v1/mavlink/{SOURCE}/ingress"
SYSTEM_ID = 1
COMPONENT_ID = 1
MAX_FRAME = 280  # MAVLink v2 with a 255-byte payload and a signature.
TELEMETRY = frozenset(
    {
        "HEARTBEAT",
        "ATTITUDE",
        "ATTITUDE_QUATERNION",
        "GLOBAL_POSITION_INT",
        "LOCAL_POSITION_NED",
        "GPS_RAW_INT",
        "SYS_STATUS",
        "BATTERY_STATUS",
        "VFR_HUD",
        "EXTENDED_SYS_STATE",
        "HIGHRES_IMU",
        "STATUSTEXT",
        "AHRS2",
        "EKF_STATUS_REPORT",
    }
)


@dataclass(frozen=True, slots=True)
class RawFrame:
    raw: bytes
    message: Any

    @property
    def name(self) -> str:
        return str(self.message.get_type())

    @property
    def version(self) -> int:
        return 2 if self.raw[0] == 0xFD else 1

    @property
    def system_id(self) -> int:
        return int(self.message.get_srcSystem())

    @property
    def component_id(self) -> int:
        return int(self.message.get_srcComponent())

    @property
    def sequence(self) -> int:
        return int(self.message.get_seq())

    @property
    def integrity(self) -> str:
        return (
            "crc_valid_signature_unverified"
            if self.version == 2 and self.raw[2] & 1
            else "crc_valid"
        )

    @property
    def allowed(self) -> bool:
        return (
            self.system_id == SYSTEM_ID
            and self.component_id == COMPONENT_ID
            and self.name in TELEMETRY
        )


def decode_datagram(data: bytes) -> tuple[list[RawFrame], int]:
    # UDP datagrams may contain several frames. A partial datagram does not
    # change the parser state of any later datagram or peer.
    parser = ardupilotmega.MAVLink(None)
    parser.robust_parsing = True
    frames = []
    accounted = errors = 0
    for message in parser.parse_buffer(data) or []:
        raw = bytes(message.get_msgbuf())
        accounted += len(raw)
        if message.get_type() == "BAD_DATA":
            errors += 1
        elif message.get_type().startswith("UNKNOWN_"):
            # Unknown dialect payloads cannot pass the common dialect CRC check.
            errors += 1
        else:
            frames.append(RawFrame(raw, message))
    return frames, errors + int(accounted != len(data))


def decode_frame(raw: bytes) -> RawFrame:
    if not 8 <= len(raw) <= MAX_FRAME:
        raise ValueError("invalid MAVLink length")
    frames, errors = decode_datagram(raw)
    if errors or len(frames) != 1 or frames[0].raw != raw:
        raise ValueError("expected one complete, CRC-valid known MAVLink frame")
    return frames[0]


def normalize(frame: RawFrame, source: str = SOURCE, *, backend: str = "SITL") -> dict:
    """Project a single received observation without filling missing fields."""
    msg, name = frame.message, frame.name
    boot_ms = getattr(msg, "time_boot_ms", None)
    time_usec = getattr(msg, "time_usec", None)
    payload: dict[str, Any]
    match name:
        case "GLOBAL_POSITION_INT":
            payload = {
                "frame": "WGS84",
                "latitude_deg": msg.lat / 1e7,
                "longitude_deg": msg.lon / 1e7,
                "altitude_msl_m": msg.alt / 1000,
                "relative_altitude_m": msg.relative_alt / 1000,
                "velocity_ned_mps": [msg.vx / 100, msg.vy / 100, msg.vz / 100],
                "heading_deg": None if msg.hdg == 65535 else msg.hdg / 100,
                "validity": "reported_estimate",
            }
        case "LOCAL_POSITION_NED":
            payload = {
                "frame": "LOCAL_NED",
                "position_ned_m": [msg.x, msg.y, msg.z],
                "velocity_ned_mps": [msg.vx, msg.vy, msg.vz],
                "validity": "reported_estimate",
            }
        case "GPS_RAW_INT":
            payload = {
                "frame": "WGS84",
                "fix_type": msg.fix_type,
                "latitude_deg": msg.lat / 1e7 if msg.fix_type >= 2 else None,
                "longitude_deg": msg.lon / 1e7 if msg.fix_type >= 2 else None,
                "altitude_msl_m": msg.alt / 1000 if msg.fix_type >= 3 else None,
                "horizontal_accuracy_m": msg.h_acc / 1000 if msg.h_acc else None,
                "validity": "reported_fix" if msg.fix_type >= 2 else "not_available",
            }
        case "ATTITUDE":
            payload = {
                "frame": "MAVLink aeronautical FRD",
                "roll_deg": math.degrees(msg.roll),
                "pitch_deg": math.degrees(msg.pitch),
                "yaw_deg": math.degrees(msg.yaw),
                "angular_rates_rad_s": [msg.rollspeed, msg.pitchspeed, msg.yawspeed],
            }
        case "ATTITUDE_QUATERNION":
            payload = {
                "frame": "MAVLink aeronautical FRD",
                "quaternion_wxyz": [msg.q1, msg.q2, msg.q3, msg.q4],
                "angular_rates_rad_s": [msg.rollspeed, msg.pitchspeed, msg.yawspeed],
            }
        case "BATTERY_STATUS" | "SYS_STATUS":
            payload = {
                "battery_remaining_pct": None
                if msg.battery_remaining < 0
                else msg.battery_remaining,
                "battery_current_a": None
                if msg.current_battery == -1
                else msg.current_battery / 100,
            }
            if name == "SYS_STATUS":
                payload.update(
                    battery_voltage_v=None
                    if msg.voltage_battery == 65535
                    else msg.voltage_battery / 1000,
                    sensors_present=msg.onboard_control_sensors_present,
                    sensors_healthy=msg.onboard_control_sensors_health,
                )
            else:
                payload["battery_id"] = msg.id
        case "HEARTBEAT":
            payload = {
                "vehicle_type": msg.type,
                "autopilot": msg.autopilot,
                "base_mode": msg.base_mode,
                "custom_mode": msg.custom_mode,
                "system_status": msg.system_status,
            }
        case "VFR_HUD":
            payload = {
                "airspeed_mps": msg.airspeed,
                "groundspeed_mps": msg.groundspeed,
                "heading_deg": msg.heading,
                "altitude_msl_m": msg.alt,
                "climb_mps": msg.climb,
            }
        case "HIGHRES_IMU":
            payload = {
                "acceleration_mps2": [msg.xacc, msg.yacc, msg.zacc],
                "angular_rates_rad_s": [msg.xgyro, msg.ygyro, msg.zgyro],
                "fields_updated": msg.fields_updated,
            }
        case "EXTENDED_SYS_STATE":
            payload = {"vtol_state": msg.vtol_state, "landed_state": msg.landed_state}
        case "AHRS2":
            payload = {
                "vendor": "ArduPilot",
                "roll_deg": math.degrees(msg.roll),
                "pitch_deg": math.degrees(msg.pitch),
                "yaw_deg": math.degrees(msg.yaw),
                "altitude_reported_m": msg.altitude,
                "latitude_deg": msg.lat / 1e7,
                "longitude_deg": msg.lng / 1e7,
            }
        case "EKF_STATUS_REPORT":
            payload = {
                "vendor": "ArduPilot",
                "flags": msg.flags,
                "velocity_variance": msg.velocity_variance,
                "pos_horiz_variance": msg.pos_horiz_variance,
                "pos_vert_variance": msg.pos_vert_variance,
                "compass_variance": msg.compass_variance,
                "terrain_alt_variance": msg.terrain_alt_variance,
            }
        case "STATUSTEXT":
            payload = {"severity": msg.severity, "text": msg.text}
        case _:
            raise ValueError("unmapped telemetry type")
    payload = {name: finite(value) for name, value in payload.items()}
    return {
        "schema_version": 1,
        "backend": backend,
        "device_id": source,
        "message_type": name,
        "system_id": frame.system_id,
        "component_id": frame.component_id,
        "boot_ms": boot_ms,
        "source_time_usec": time_usec,
        "source_time_basis": "boot_ms"
        if boot_ms is not None
        else ("boot_or_epoch_us" if time_usec is not None else "unavailable"),
        "values": payload,
    }


def finite(value: Any) -> Any:
    if isinstance(value, list):
        return [finite(item) for item in value]
    return None if isinstance(value, float) and not math.isfinite(value) else value
