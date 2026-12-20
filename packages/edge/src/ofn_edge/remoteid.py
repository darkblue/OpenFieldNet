"""OpenDroneID observation decoding and the privacy-filtered recorder wire format."""

import struct
from collections.abc import Iterator

from .gnss_store import JournalFormat

MESSAGE_SIZE = 25
TOPICS = {
    0: "BASIC_ID",
    1: "LOCATION",
    2: "AUTH",
    3: "SELF_ID",
    4: "SYSTEM",
    5: "OPERATOR_ID",
    15: "MESSAGE_PACK",
}
MEDIA = {1: "BLE_LEGACY", 2: "BLE_EXTENDED", 3: "RECORDED", 4: "SYNTHETIC"}
HEADER = struct.Struct("<4sBBQ")
MAGIC = b"RID1"
RECORD_SIZE = HEADER.size + MESSAGE_SIZE


def messages(data: bytes) -> Iterator[bytes]:
    """Validate the complete envelope before exposing any constituent message."""
    if not data:
        raise ValueError("EMPTY")
    if data[0] >> 4 != 15:
        if len(data) != MESSAGE_SIZE:
            raise ValueError("INVALID_LENGTH")
        yield data
        return
    if (
        len(data) < 3
        or data[0] & 15 not in (0, 1, 2)
        or data[1] != MESSAGE_SIZE
        or not 1 <= data[2] <= 9
        or len(data) != 3 + data[2] * MESSAGE_SIZE
    ):
        raise ValueError("INVALID_MESSAGE_PACK")
    parts = [data[i : i + MESSAGE_SIZE] for i in range(3, len(data), MESSAGE_SIZE)]
    if any(p[0] >> 4 == 15 or p[0] & 15 != data[0] & 15 for p in parts):
        raise ValueError("INVALID_PACK_MEMBER")
    yield from parts


def decode(data: bytes) -> dict:
    if len(data) != MESSAGE_SIZE:
        raise ValueError("INVALID_LENGTH")
    kind, version = data[0] >> 4, data[0] & 15
    info = {
        "protocol_version": version,
        "frame_type": kind,
        "message_type": TOPICS.get(kind, "UNKNOWN"),
        "air_integrity": "NOT_PROVIDED",
        "identity_verification": "UNVERIFIED_BROADCAST",
    }
    if version not in (0, 1, 2):
        return info | {"parse_status": "UNSUPPORTED_VERSION"}
    if kind == 0:
        return info | {
            "parse_status": "OK",
            "id_type": data[1] >> 4,
            "aircraft_type": data[1] & 15,
        }
    if kind == 3:
        return info | {"parse_status": "OK", "description_type": data[1]}
    if kind == 4:
        return info | {"parse_status": "OK", "classification_type": (data[1] >> 2) & 7}
    if kind != 1:
        return info | {"parse_status": "UNSUPPORTED_TYPE"}

    flags, direction, speed, vertical, lat, lon, baro, geo, height = struct.unpack_from(
        "<BBBbiiHHH", data, 1
    )
    track = direction + (180 if flags & 2 else 0) if direction < 180 else None
    utc_hour = struct.unpack_from("<H", data, 21)[0]
    valid = (lat, lon) != (0, 0) and abs(lat) <= 900000000 and abs(lon) <= 1800000000
    return info | {
        "parse_status": "OK" if valid else "INVALID_POSITION",
        "position_valid": valid,
        "latitude_deg": lat / 1e7 if valid else None,
        "longitude_deg": lon / 1e7 if valid else None,
        "position_crs": "EPSG:4326",
        "altitude_hae_m": geo / 2 - 1000 if geo else None,
        "altitude_baro_m": baro / 2 - 1000 if baro else None,
        "altitude_ref": "WGS84_HAE" if geo else None,
        "height_m": height / 2 - 1000 if height else None,
        "height_ref": ("AGL" if flags & 4 else "TAKEOFF") if height else None,
        "track_deg": track,
        "speed_m_s": (None if speed == 255 else 63.75 + speed * 0.75)
        if flags & 1
        else speed * 0.25,
        "vertical_m_s": vertical / 2 if -124 <= vertical <= 124 else None,
        "status_code": flags >> 4,
        "horizontal_accuracy_code": data[19] & 15,
        "vertical_accuracy_code": data[19] >> 4,
        "velocity_accuracy_code": data[20] & 15,
        "reported_seconds_of_hour": utc_hour / 10 if utc_hour <= 36000 else None,
        "reported_time_accuracy_code": data[23] & 15,
        "reported_time_basis": "SECONDS_OF_HOUR",
    }


def envelope(raw: bytes, medium: int, counter: int, alias: int) -> bytes:
    if (
        medium not in MEDIA
        or not 0 <= alias < 2**48
        or decode(raw)["parse_status"] != "OK"
        or raw[0] >> 4 != 1
    ):
        raise ValueError("only validated aircraft Location payloads may be recorded")
    return HEADER.pack(MAGIC, medium, counter, alias) + raw


class Stream:
    """Rebuild observations from original aircraft bytes and local envelope."""

    def __init__(self):
        self.buf = bytearray()
        self.offset = 0

    def feed(self, data: bytes, mono: int = 0, final: bool = False):
        for start in range(0, len(data), 4096):
            self.buf.extend(data[start : start + 4096])
            yield from self._records(False)
        if final:
            yield from self._records(True)

    def _records(self, final):
        while len(self.buf) >= RECORD_SIZE:
            pos = self.offset
            if not self.buf.startswith(MAGIC):
                next_record = self.buf.find(MAGIC, 1)
                size = next_record if next_record > 0 else len(self.buf) - len(MAGIC) + 1
                del self.buf[:size]
                self.offset += size
                yield pos, size, "GAP", "INVALID", {"invalid": True}
                continue
            _, medium, counter, alias = HEADER.unpack_from(self.buf)
            raw = bytes(self.buf[HEADER.size : RECORD_SIZE])
            del self.buf[:RECORD_SIZE]
            self.offset += RECORD_SIZE
            decoded = decode(raw)
            if (
                medium not in MEDIA
                or alias >= 2**48
                or decoded["message_type"] != "LOCATION"
                or decoded["parse_status"] != "OK"
            ):
                yield pos, RECORD_SIZE, "LOCATION", "INVALID", {"invalid": True}
                continue
            yield (
                pos,
                RECORD_SIZE,
                "LOCATION",
                "OK",
                decoded
                | {
                    "aircraft_alias": f"{alias:012x}",
                    "alias_code": alias,
                    "medium": MEDIA[medium],
                    "message_counter": counter,
                    "checksum_status": "NOT_PROVIDED",
                },
            )
        if final and self.buf:
            n = len(self.buf)
            self.buf.clear()
            yield self.offset, n, "GAP", "TRUNCATED", {"invalid": True}
            self.offset += n


REMOTEID = JournalFormat("remoteid", ".rid", Stream, ("LOCATION",))
