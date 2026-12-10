"""Incremental, passive MAVLink observations for a read-only serial reader."""

from pymavlink.dialects.v20 import ardupilotmega  # type: ignore[import-untyped]

from .frames import TELEMETRY, RawFrame, normalize


class SerialTelemetry:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.parser = ardupilotmega.MAVLink(None)
        self.parser.robust_parsing = True

    def read(self, chunk: bytes) -> dict:
        samples: list[dict] = []
        ignored, errors = 0, 0
        for message in self.parser.parse_buffer(chunk) or []:
            name = message.get_type()
            if name == "BAD_DATA" or name.startswith("UNKNOWN_"):
                errors += 1
                continue
            if name not in TELEMETRY or len(samples) >= 16:
                ignored += 1
                continue
            frame = RawFrame(bytes(message.get_msgbuf()), message)
            samples.append(
                {
                    "system_id": frame.system_id,
                    "component_id": frame.component_id,
                    "sequence": frame.sequence,
                    "integrity": frame.integrity,
                    "raw_hex": frame.raw.hex(),
                    "normalized": normalize(
                        frame,
                        source=f"mavlink-{frame.system_id}-{frame.component_id}",
                        backend="LINUX_SERIAL",
                    ),
                }
            )
        return {
            "source": "LINUX_SERIAL",
            "samples": samples,
            "ignored_frames": ignored,
            "errors": errors,
        }
