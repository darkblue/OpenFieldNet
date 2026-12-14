"""Offline conversion from archived GGA text or an existing Phase 7.5 BenchReport."""

import argparse
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

from ofn_edge.gnss import gga
from ofn_edge.nmea_history import decode
from ofn_edge.recorder import digest, verify
from ofn_protocol.bench import BenchReport
from ofn_protocol.ground import GroundRun, Observation
from ofn_protocol.lineage import lineage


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
            **lineage(sha256(data).hexdigest(), setup, "GGA"),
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
    if kind == "bench":
        meta.update(lineage(sha256(data).hexdigest(), setup, "bench"))
        meta.update(original_session=report.node_session, session=report.node_session)
    meta.update(log_sha256=sha256(data).hexdigest(), observations=records)
    return GroundRun.model_validate(meta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("gga", "bench", "nmea", "recorder", "jsonl"))
    for key in ("setup", "input", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    if args.kind in ("nmea", "recorder", "jsonl"):
        if args.setup.stat().st_size > 16384:
            parser.error("setup too large")
        result_index = segments(
            args.input, json.loads(args.setup.read_bytes()), args.kind, args.output
        )
        print(len(result_index), "segments")
        return
    if args.input.stat().st_size > 8 * 1024**2 or args.setup.stat().st_size > 16384:
        parser.error("source or setup exceeds limit")
    result = convert(args.input.read_bytes(), json.loads(args.setup.read_bytes()), args.kind)
    if args.kind == "bench":
        result.session = lineage(result.log_sha256, json.loads(args.setup.read_bytes()), "bench")[
            "session"
        ]
    raw = result.model_dump_json(exclude_none=True).encode()
    if len(raw) > 8 * 1024**2:
        parser.error("split the input into smaller sessions")
    with args.output.open("xb") as output:
        output.write(raw)
    print(result.experiment, result.session, len(result.observations), sha256(raw).hexdigest())


def nmea_stream(path: Path, audit):
    """Maintain independent acquisition clocks. A duplicate sentence is evidence, not another sample."""
    previous = {}
    seen = {}
    day = defaultdict(int)
    generation = defaultdict(int)
    invalid_count = 0
    last_error = {}
    with path.open("rb") as stream:
        index = 0
        while line := stream.readline(130):
            index += 1
            if len(line) > 129:
                raise ValueError("oversized NMEA sentence")
            checksum = "OK"
            try:
                topic, rows = decode(line, index)
                for observation in rows:
                    Observation.model_validate(observation)
            except (ValueError, IndexError, UnicodeError) as exc:
                invalid_count += 1
                checksum = "INVALID" if "checksum" in str(exc) else "UNKNOWN"
                topic = "ERROR"
                rows = [
                    {
                        "t": index,
                        "raw_index": index,
                        "event": "ALERT",
                        "quality": "INVALID",
                        "checksum": checksum,
                    }
                ]
            timed = topic in {"GGA", "RMC", "GST"}
            key = line.strip()
            duplicate = timed and seen.get(topic) == key
            audit.write(
                json.dumps(
                    {
                        "line": index,
                        "sha256": sha256(line).hexdigest(),
                        "topic": topic,
                        "checksum": checksum,
                        "duplicate": duplicate,
                        "parsed": bool(rows),
                    }
                )
                + "\n"
            )
            if duplicate or not rows:
                continue
            seen[topic] = key
            if topic == "UNTIMED":
                invalid_count += 1
            for row in rows:
                if timed:
                    last = previous.get(topic)
                    value = row["t"]
                    if last is not None and value < last:
                        if last >= 23 * 3600 and value < 3600:
                            day[topic] += 1
                            row["event"] = "MIDNIGHT"
                        else:
                            generation[topic] += 1
                            day[topic] = 0
                            row["event"] = "CLOCK_CHANGE"
                    if last_error.get(topic, 0) != invalid_count:
                        row.setdefault("event", "GAP")
                    last_error[topic] = invalid_count
                    previous[topic] = value
                    row["t"] += day[topic] * 86400
                group = topic
                if topic in {"GSV", "GSA"}:
                    suffix = row.get("signal_id" if topic == "GSV" else "state_code") or "unknown"
                    group = f"{topic}.{row['constellation']}.{suffix}"
                yield (
                    group,
                    generation[topic],
                    row,
                    {
                        "basis": "utc_time_of_day" if timed else "unknown",
                        "clock_quality": "DATE_UNVERIFIED" if timed else "UNTIMED",
                        "altitude_reference": "MSL" if topic == "GGA" else "UNKNOWN",
                    },
                )


def raw_lines(path):
    with path.open("rb") as stream:
        while line := stream.readline(65537):
            if len(line) > 65536:
                raise ValueError("oversized JSONL row")
            yield json.loads(line)


def recording_stream(path: Path, setup: dict):
    boot = None
    for index, item in enumerate(raw_lines(path)):
        if item["kind"] == "start":
            boot = item["boot_session"]
        if item["kind"] not in {"sample", "note", "stop", "unclean_exit", "storage_limit"}:
            continue
        row = {"t": item["mono"], "timestamp": item["utc"], "raw_index": index}
        if item["kind"] == "sample":
            row.update(
                clock=item["clock"],
                cpu_pct=item["cpu_pct"],
                peak_rss_kib=item["peak_rss_kib"],
                disk_free_bytes=item["disk_free_bytes"],
                serial_state=item["serial_state"],
                camera_state=item["camera_state"],
            )
            for field in ("slot", "missed_before", "lateness_s", "read_s", "clock_probe"):
                row[field] = item.get(field)
            if item.get("error") or item.get("missed_before"):
                row["event"] = "GAP"
            if item["temperature"]:
                row.update(temperature_c=item["temperature"][0]["value"])
            for network in item["network"]:
                if network["name"] == setup.get("network_interface"):
                    row.update(
                        rx_bytes=network["rx_bytes"],
                        tx_bytes=network["tx_bytes"],
                        state_code=network["operstate"],
                    )
        elif item["kind"] in {"storage_limit", "unclean_exit"}:
            row.update(event="ALERT", note=item["kind"])
        else:
            row.update(
                event="NOTE" if item["kind"] == "note" else "PHASE",
                note=item.get("text", "Recorder stopped"),
            )
        yield "resources", 0, row, {"basis": "monotonic", "boot_session": boot}


def segments(path: Path, setup: dict, kind: str, output: Path, limit: int = 5000):
    if not 1 <= limit <= 10000:
        raise ValueError("part budget")
    if kind == "recorder":
        manifest = verify(path)
        meta = json.loads((path / "experiment.json").read_bytes())
        if str(setup["experiment"]) != meta["experiment"]:
            raise ValueError("experiment mismatch")
        setup = setup | {
            "original_session": meta["session"],
            "source": meta["device"],
            "evidence_files": manifest,
        }
        path = path / "events.jsonl"
    if not path.is_file() or path.stat().st_size > 512 * 1024**2:
        raise ValueError("input exceeds 512 MiB")
    fingerprint = digest(path)
    output.mkdir(mode=0o700, exist_ok=False)
    parts = defaultdict(int)
    buffers = defaultdict(list)
    sizes = defaultdict(int)
    result = []

    def flush(topic):
        rows = buffers.pop(topic, [])
        if not rows:
            return
        epoch, extra = contexts[topic]
        n = parts[topic, epoch]
        trace = lineage(fingerprint, setup | {"segment_limit": limit}, topic, epoch, n)
        meta = {"source": "NMEA" if kind == "nmea" else "historical"} | setup | extra | trace
        run = GroundRun.model_validate(meta | {"observations": rows})
        raw = run.model_dump_json(exclude_none=True).encode()
        if len(raw) > 8 * 1024**2 or len(result) >= 256:
            raise ValueError("archive quota exceeded")
        name = f"{run.session}.json"
        with (output / (name + ".pending")).open("xb") as f:
            f.write(raw)
        result.append(
            {
                "file": name,
                "sha256": sha256(raw).hexdigest(),
                "topic": topic,
                "epoch": epoch,
                "part": n,
                "start": rows[0]["t"],
                "end": rows[-1]["t"],
                "count": len(rows),
            }
        )
        sizes[topic] = 0
        parts[topic, epoch] += 1

    contexts = {}
    with (output / "audit.jsonl").open("x") as audit:
        if kind == "nmea":
            stream = nmea_stream(path, audit)
        elif kind == "recorder":
            stream = recording_stream(path, setup)
        elif kind == "jsonl":
            stream = (("observations", 0, row, {}) for row in raw_lines(path))
        else:
            raise ValueError(kind)
        for topic, epoch, row, extra in stream:
            if topic not in contexts and len(contexts) >= 32:
                raise ValueError("too many independent source streams")
            size = len(json.dumps(row, ensure_ascii=True))
            if topic in contexts and (
                contexts[topic][0] != epoch
                or len(buffers[topic]) >= limit
                or sizes[topic] + size > 5 * 1024**2
            ):
                flush(topic)
            contexts[topic] = epoch, extra
            buffers[topic].append(row)
            sizes[topic] += size
        for name in list(buffers):
            flush(name)
    if not result or digest(path) != fingerprint:
        raise ValueError("empty or changed source")
    for volume in result:
        pending = output / (volume["file"] + ".pending")
        document = GroundRun.model_validate_json(pending.read_bytes())
        document.part_count = parts[volume["topic"], volume["epoch"]]
        payload = document.model_dump_json(exclude_none=True).encode()
        if len(payload) > 8 * 1024**2:
            raise ValueError("volume too large")
        with (output / volume["file"]).open("xb") as stream_out:
            stream_out.write(payload)
        volume["sha256"] = sha256(payload).hexdigest()
        pending.unlink()
    with (output / "index.json").open("x") as f:
        json.dump({"source_sha256": fingerprint, "parts": result}, f, indent=2)
    return result


if __name__ == "__main__":
    main()
