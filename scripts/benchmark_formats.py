"""Measure raw MAVLink and equivalent typed JSON/Protobuf attitude samples."""

import argparse
import json
import platform
import resource
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from ofn_mavlink.frames import decode_frame, normalize
from ofn_simulator.quality import percentiles
from pymavlink.dialects.v20 import common

TYPE = descriptor_pb2.FieldDescriptorProto
FIELDS = (
    ("schema_version", TYPE.TYPE_UINT32),
    ("device_id", TYPE.TYPE_STRING),
    ("system_id", TYPE.TYPE_UINT32),
    ("component_id", TYPE.TYPE_UINT32),
    ("boot_ms", TYPE.TYPE_UINT64),
    ("source_time_basis", TYPE.TYPE_STRING),
    ("provenance", TYPE.TYPE_STRING),
    ("coordinate_frame", TYPE.TYPE_STRING),
    ("valid", TYPE.TYPE_BOOL),
    ("roll_deg", TYPE.TYPE_DOUBLE),
    ("pitch_deg", TYPE.TYPE_DOUBLE),
    ("yaw_deg", TYPE.TYPE_DOUBLE),
    ("roll_rate_rad_s", TYPE.TYPE_DOUBLE),
    ("pitch_rate_rad_s", TYPE.TYPE_DOUBLE),
    ("yaw_rate_rad_s", TYPE.TYPE_DOUBLE),
)


def protobuf_type():
    file = descriptor_pb2.FileDescriptorProto(
        name="openfieldnet_attitude_experiment.proto", package="ofn.benchmark", syntax="proto3"
    )
    msg = file.message_type.add(name="Attitude")
    for number, (name, datatype) in enumerate(FIELDS, 1):
        msg.field.add(name=name, number=number, type=datatype)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(file)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("ofn.benchmark.Attitude"))


def normalize_attitude(raw: bytes) -> dict:
    observation = normalize(decode_frame(raw))
    values = observation["values"]
    rates = values["angular_rates_rad_s"]
    return {
        **{
            key: observation[key]
            for key in (
                "schema_version",
                "device_id",
                "system_id",
                "component_id",
                "boot_ms",
                "source_time_basis",
            )
        },
        "provenance": "synthetic_attitude",
        "coordinate_frame": values["frame"],
        "valid": all(
            item is not None
            for item in [values["roll_deg"], values["pitch_deg"], values["yaw_deg"], *rates]
        ),
        "roll_deg": values["roll_deg"],
        "pitch_deg": values["pitch_deg"],
        "yaw_deg": values["yaw_deg"],
        "roll_rate_rad_s": rates[0],
        "pitch_rate_rad_s": rates[1],
        "yaw_rate_rad_s": rates[2],
    }


def measure(name: str, reference: list[dict], encode: Callable, decode: Callable) -> dict:
    encoding, decoding = [], []
    byte_count = 0
    for ordinal, expected in enumerate(reference):
        begin = perf_counter_ns()
        data = encode(ordinal, expected)
        middle = perf_counter_ns()
        actual = decode(data)
        end = perf_counter_ns()
        if actual != expected:
            raise AssertionError(f"{name} changed the schema, source, time or sample at {ordinal}")
        encoding.append((middle - begin) / 1000)
        decoding.append((end - middle) / 1000)
        byte_count += len(data)
    return {
        "format": name,
        "samples": len(reference),
        "bytes": byte_count,
        "encode_us": percentiles(encoding),
        "decode_us": percentiles(decoding),
        "exact_normalized_values": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", type=int, default=5000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.samples <= 20000:
        parser.error("samples must be 1–20000")
    sender = common.MAVLink(None, srcSystem=1, srcComponent=1)

    def native(index: int, _expected=None) -> bytes:
        sender.seq = index % 256
        return sender.attitude_encode(index, 0.12, 0.34, 0.56, 0, 0, 0).pack(sender)

    expected = [normalize_attitude(native(index)) for index in range(args.samples)]
    attitude = protobuf_type()

    def decode_proto(raw):
        message = attitude.FromString(raw)
        return {key: getattr(message, key) for key, _ in FIELDS}

    measurements = [
        measure("mavlink-wire", expected, native, normalize_attitude),
        measure(
            "json",
            expected,
            lambda _, row: json.dumps(row, separators=(",", ":")).encode(),
            json.loads,
        ),
        measure(
            "protobuf-typed",
            expected,
            lambda _, row: attitude(**row).SerializeToString(),
            decode_proto,
        ),
    ]
    args.output.write_text(
        json.dumps(
            {
                "platform": platform.platform(),
                "python": platform.python_version(),
                "protobuf": version("protobuf"),
                "source": "same synthetic ATTITUDE observations",
                "timing": "per-sample monotonic codec measurements, excludes transport",
                "combined_process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "results": measurements,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
