"""Offline conversion from archived GGA text or an existing Phase 7.5 BenchReport."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from ofn_edge.gnss import gga
from ofn_protocol.bench import BenchReport
from ofn_protocol.ground import GroundRun


def from_gga(data: bytes) -> list[dict]:
    samples = []
    for index, line in enumerate(data.splitlines(), 1):
        if not line.strip():
            continue
        if len(line) > 128:
            raise ValueError(f"NMEA record {index} too long")
        record = gga(line)
        if not record:
            continue
        tod = record["receiver_utc_time_of_day"]
        if not tod:
            raise ValueError(f"GGA record {index} has no clock")
        geo = record["position"] or {}
        t = int(tod[:2]) * 3600 + int(tod[2:4]) * 60 + float(tod[4:])
        samples.append(
            {
                "t": t,
                "timestamp": tod,
                "valid": {"valid": True, "invalid": False}.get(record["validity"]),
                "fix": str(record["fix_code"]) if record["fix_code"] is not None else None,
                "satellites_used": record["satellites"],
                "hdop": record["hdop"],
                "lat": geo.get("latitude_deg"),
                "lon": geo.get("longitude_deg"),
                "altitude_m": geo.get("altitude_m"),
            }
        )
        if len(samples) > 20000:
            raise ValueError("split GGA at 20,000 observations")
    return samples


def convert(data: bytes, setup: dict, kind: str) -> GroundRun:
    if len(data) > 8 * 1024**2:
        raise ValueError("split the source file at 8 MiB")
    meta = dict(setup)
    if kind == "gga":
        records = from_gga(data)
        meta.update(
            session=uuid4(),
            source="NMEA-GGA",
            basis="utc_time_of_day",
            clock_quality="DATE_UNKNOWN",
            altitude_reference="MSL"
            if any(p["altitude_m"] is not None for p in records)
            else "UNKNOWN",
        )
    else:
        report = BenchReport.model_validate_json(data)
        if report.status != "OBSERVED" or str(report.experiment) != meta["experiment"]:
            raise ValueError("expected observed evidence from the same experiment")
        metrics = report.metrics
        meta.update(
            session=report.node_session,
            hardware=report.device_model,
            source=report.node,
            network_interface=report.interface,
            transport=report.transport,
            evidence_scope=report.source,
            basis="receiver_utc_unverified",
            clock_quality=report.clock_quality,
            started_at=report.started_at,
            ended_at=report.ended_at,
            git_commit=report.build.git_commit,
            build_id=report.build.build_id,
        )
        if report.source == "SYNTHETIC_SOFTWARE_ONLY":
            meta["kind"] = report.source
        records = [{"t": report.started_at.timestamp(), "timestamp": report.started_at.isoformat()}]
        for event in report.connection_events:
            if not report.started_at <= event.at <= report.ended_at:
                raise ValueError("connection event outside experiment")
            records.append(
                {
                    "t": event.at.timestamp(),
                    "timestamp": event.at.isoformat(),
                    "network_status": "CONNECTED" if event.ready else "DISCONNECTED",
                    "event": "PHASE",
                }
            )
        records.append(
            {
                "t": report.ended_at.timestamp(),
                "timestamp": report.ended_at.isoformat(),
                "received": metrics.received,
                "duplicates": metrics.duplicate,
                "reordered": metrics.reordered,
                "queued": metrics.queue_remaining_at_stop,
                "storage_bytes": metrics.sqlite_bytes,
            }
        )
    meta.update(log_sha256=sha256(data).hexdigest(), observations=records)
    return GroundRun.model_validate(meta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("gga", "bench"))
    for key in ("setup", "input", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    if args.input.stat().st_size > 8 * 1024**2 or args.setup.stat().st_size > 16384:
        parser.error("source or setup exceeds limit")
    result = convert(args.input.read_bytes(), json.loads(args.setup.read_bytes()), args.kind)
    raw = result.model_dump_json(exclude_none=True).encode()
    if len(raw) > 8 * 1024**2:
        parser.error("split the input into smaller sessions")
    with args.output.open("xb") as output:
        output.write(raw)
    print(result.experiment, result.session, len(result.observations), sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
