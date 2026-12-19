"""Read-only decoder for CRSF broadcast frames. See ADR 0024 for provenance."""

from collections.abc import Iterator

MAX_FRAME = 64
TOPICS = {0x14: "LINK_STATISTICS", 0x16: "RC_CHANNELS_PACKED"}
ADDRESSES = frozenset(
    (
        0,
        0x0E,
        0x10,
        0x12,
        0x13,
        0x14,
        *range(0x20, 0x80),
        0x80,
        *range(0x90, 0x98),
        0xC0,
        0xC2,
        0xC4,
        0xC8,
        0xCC,
        0xCE,
        *range(0xEA, 0xEF),
    )
)


def _crc_byte(value: int) -> int:
    for _ in range(8):
        value = (value << 1) ^ (0xD5 if value & 128 else 0)
    return value & 255


CRC = tuple(map(_crc_byte, range(256)))


def crc8(data: bytes) -> int:
    value = 0
    for byte in data:
        value = CRC[value ^ byte]
    return value


def signed(byte: int) -> int:
    return byte if byte < 128 else byte - 256


def decode(frame_type: int, payload: bytes) -> dict:
    if frame_type == 0x14 and len(payload) >= 10:
        return {
            "uplink_rssi1_raw": payload[0],
            "uplink_rssi2_raw": payload[1],
            "uplink_lq_percent": payload[2] if payload[2] <= 100 else None,
            "uplink_lq_raw": payload[2],
            "uplink_snr_db": signed(payload[3]),
            "active_antenna": payload[4],
            "rf_mode_raw": payload[5],
            "reported_tx_power_raw": payload[6],
            "downlink_rssi_raw": payload[7],
            "downlink_lq_percent": payload[8] if payload[8] <= 100 else None,
            "downlink_lq_raw": payload[8],
            "downlink_snr_db": signed(payload[9]),
        }
    if frame_type == 0x16 and len(payload) >= 22:
        packed = int.from_bytes(payload[:22], "little")
        return {"channels_raw": [(packed >> (index * 11)) & 2047 for index in range(16)]}
    return {"invalid": True} if frame_type in TOPICS else {"unknown": True}


class Stream:
    """Yields frame candidates with raw offsets. Retains at most one partial frame."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.offset = 0

    def feed(
        self, data: bytes, _mono: int = 0, final: bool = False
    ) -> Iterator[tuple[int, int, str, str, dict]]:
        # Process large imports in bounded blocks. Live serial reads are already bounded.
        for start in range(0, len(data), 4096):
            self.buf.extend(data[start : start + 4096])
            yield from self._parse(False)
        if final:
            yield from self._parse(True)

    def _parse(self, final: bool) -> Iterator[tuple[int, int, str, str, dict]]:
        cursor = 0
        while cursor < len(self.buf):
            position = self.offset + cursor
            if self.buf[cursor] not in ADDRESSES:
                cursor += 1
                continue
            if len(self.buf) - cursor < 2:
                break
            length = self.buf[cursor + 1]
            end = cursor + length + 2
            if not 2 <= length <= MAX_FRAME - 2:
                yield position, 2, "FRAMING", "BAD_LENGTH", {"invalid": True}
                cursor += 1
                continue
            if end > len(self.buf):
                if not final:
                    break
                yield position, len(self.buf) - cursor, "FRAMING", "TRUNCATED", {"invalid": True}
                cursor += 1
                continue
            body = bytes(self.buf[cursor + 2 : end - 1])
            frame_type = body[0]
            topic = TOPICS.get(frame_type, "UNKNOWN")
            if crc8(body) != self.buf[end - 1]:
                yield position, length + 2, topic, "BAD_CRC", {"frame_type": frame_type}
                cursor += 1
                continue
            yield (
                position,
                length + 2,
                topic,
                "OK",
                {"frame_type": frame_type, **decode(frame_type, body[1:])},
            )
            cursor = end
        consumed = len(self.buf) if final else cursor
        del self.buf[:consumed]
        self.offset += consumed
