"""Offset-preserving receive stream for the independent MAVLink journal."""

from collections.abc import Iterator

from ofn_edge.gnss_store import JournalFormat

from .frames import MAX_FRAME, TELEMETRY, decode_datagram, normalize

TOPICS = tuple(sorted(TELEMETRY | {"RC_CHANNELS", "RC_CHANNELS_RAW"}))


class Stream:
    """Find wire boundaries, delegating message decode and CRC to pymavlink."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.offset = 0

    def feed(self, data: bytes, _mono: int = 0, final: bool = False) -> Iterator:
        for start in range(0, len(data), 4096):
            self.buf.extend(data[start : start + 4096])
            yield from self._frames(False)
        if final:
            yield from self._frames(True)

    def _frames(self, final: bool) -> Iterator:
        cursor = 0
        while cursor < len(self.buf):
            magic = self.buf[cursor]
            if magic not in (0xFD, 0xFE):
                cursor += 1
                continue
            position = self.offset + cursor
            version = 2 if magic == 0xFD else 1
            header = 10 if version == 2 else 6
            if len(self.buf) - cursor < header:
                break
            flags = self.buf[cursor + 2] if version == 2 else 0
            if flags & ~1:
                yield position, header, "HEADER", "UNSUPPORTED_FLAGS", {"invalid": True}
                cursor += 1
                continue
            size = header + self.buf[cursor + 1] + 2 + (13 if flags & 1 else 0)
            end = cursor + size
            if end > len(self.buf):
                if not final:
                    break
                yield position, len(self.buf) - cursor, "WIRE_TAIL", "TRUNCATED", {"invalid": True}
                cursor += 1
                continue
            assert size <= MAX_FRAME
            raw = bytes(self.buf[cursor:end])
            if version == 2:
                sequence, system, component = raw[4:7]
                message_id = int.from_bytes(raw[7:10], "little")
            else:
                sequence, system, component, message_id = raw[2:6]
            evidence: dict = {
                "wire_version": version,
                "frame_type": message_id,
                "wire_sequence": sequence,
                "system_id": system,
                "component_id": component,
                "signature": "UNVERIFIED" if flags & 1 else None,
            }
            frames, _ = decode_datagram(raw)
            if len(frames) != 1 or frames[0].raw != raw:
                from pymavlink.dialects.v20 import ardupilotmega  # type: ignore[import-untyped]

                if message_id not in ardupilotmega.mavlink_map:
                    yield position, size, "UNKNOWN", "UNKNOWN_DIALECT", evidence | {"unknown": True}
                    cursor = end
                else:
                    yield position, size, "UNDECODED", "INVALID_FRAME", evidence | {"invalid": True}
                    cursor += 1
                continue
            frame = frames[0]
            if frame.name in TELEMETRY:
                evidence["observation"] = normalize(
                    frame, source=f"mavlink-{system}-{component}", backend="LINUX_SERIAL"
                )
            elif frame.name in ("RC_CHANNELS", "RC_CHANNELS_RAW"):
                count = 18 if frame.name == "RC_CHANNELS" else 8
                evidence.update(
                    measurement_origin="FLIGHT_CONTROLLER_OUTPUT",
                    channels_reported_us=[
                        None
                        if (value := getattr(frame.message, f"chan{i}_raw")) == 65535
                        else value
                        for i in range(1, count + 1)
                    ],
                )
            yield position, size, frame.name, "OK", evidence
            cursor = end
        consumed = len(self.buf) if final else cursor
        del self.buf[:consumed]
        self.offset += consumed


MAVLINK = JournalFormat("mavlink", ".mavlink", Stream, TOPICS)
