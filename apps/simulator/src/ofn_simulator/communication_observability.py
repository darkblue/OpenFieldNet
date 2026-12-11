"""Reproducible synthetic station observations and measured local persistence."""

import json
import resource
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter_ns, process_time
from uuid import UUID, uuid5

from .network import NetworkProfile, NetworkSimulation, Outage
from .quality import CommunicationQuality, Delivery, percentiles

SCENARIOS = ("single", "multipath", "outages", "unknown-clock")
INTERVAL_MS = 25
DURATION = 6.0
EMIT_UNTIL = 5.0
VALID_FOR = 0.75


def within_windows(at: float, windows: Iterable[tuple[float, float]]) -> bool:
    return any(first <= at < last for first, last in windows)


def coverage_status(at: float, last: dict | None, outage: bool, *, impaired: bool) -> str:
    if outage:
        return "OUTAGE"
    if last is None or at - last["observed_s"] > VALID_FOR:
        return "UNKNOWN"
    return "DEGRADED" if impaired else "COVERED"


@dataclass
class StationPath:
    site: str
    kind: str
    origin: tuple[float, float]
    dependencies: tuple[str, ...]
    outages: tuple[tuple[float, float], ...]
    backhaul_outages: tuple[tuple[float, float], ...]
    wire: NetworkSimulation
    probe_forward: NetworkSimulation
    probe_reverse: NetworkSimulation
    generations: dict[int, CommunicationQuality] = field(default_factory=dict)
    archive_queue: list[dict] = field(default_factory=list)
    rtt: list[dict] = field(default_factory=list)
    last: dict | None = None
    last_known: dict | None = None
    generation: int = 1
    previous_topology: tuple | None = None
    backlog_peak: int = 0
    backlog_drops: int = 0

    def position(self, at: float) -> list[float]:
        lon, lat = self.origin
        if self.kind == "vehicle":
            lon += at * 0.001
        elif self.kind == "vessel":
            lat += at * 0.0008
        return [round(lon, 6), round(lat, 6)]

    def session(self, number=None) -> str:
        return f"{self.site}:{self.generation if number is None else number}"


def station_paths(scenario: str) -> list[StationPath]:
    positions = (
        ("fixed", "fixed", (0.012, 0.012)),
        ("vehicle", "vehicle", (0.021, 0.018)),
        ("vessel", "vessel", (0.035, 0.008)),
        ("portable", "portable", (0.04, 0.022)),
    )
    shared_broker = ((2.5, 3.5),) if scenario == "outages" else ()
    paths = []
    for i, (site, kind, origin) in enumerate(positions[:1] if scenario == "single" else positions):
        own = ((3.75, 4.25),) if site == "portable" and scenario == "outages" else ()
        backhaul = ((1.25, 2.5),) if site == "vehicle" and scenario == "outages" else ()
        platform = "simulated-broker-a" if i < 2 else "simulated-broker-b"
        outages = (shared_broker if i < 2 else ((2.75, 3.25),) if shared_broker else ()) + own
        outage_models = tuple(Outage(start_s=a, duration_s=b - a) for a, b in outages)
        impaired = i in (1, 2) and scenario != "single"
        profile = NetworkProfile(
            seed=74 + i,
            fixed_delay_ms=25 + i * 25,
            jitter_ms=20 if impaired else 0,
            duplicate=0.45 if impaired else 0.0,
            reorder=0.25 if impaired else 0.0,
            reorder_hold_ms=350,
            loss=0.1 if impaired else 0.0,
            outages=outage_models,
            capacity=24,
        )
        paths.append(
            StationPath(
                site,
                kind,
                origin,
                (platform, "synthetic-host", "synthetic-interface"),
                outages,
                backhaul,
                NetworkSimulation(profile),
                NetworkSimulation(profile.model_copy(update={"seed": 124 + i, "duplicate": 0})),
                NetworkSimulation(profile.model_copy(update={"seed": 224 + i, "duplicate": 0})),
            )
        )
    return paths


class ReceptionArchive:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.local_history: list[dict] = []
        self.live_sequence: dict[str, int] = {}
        self.import_duplicates = 0
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE events(id TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE receptions(id TEXT PRIMARY KEY, event_id TEXT NOT NULL, body TEXT NOT NULL);
        """)

    def store(self, record: dict, source: dict, at: float, historical: bool) -> bool:
        start = perf_counter_ns()
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO events VALUES (?,?)",
                (
                    source["event_id"],
                    json.dumps(source),
                ),
            )
            inserted = self.db.execute(
                "INSERT OR IGNORE INTO receptions VALUES (?,?,?)",
                (
                    record["id"],
                    source["event_id"],
                    json.dumps(record),
                ),
            ).rowcount
        elapsed = (perf_counter_ns() - start) / 1e6
        if not inserted:
            self.import_duplicates += 1
            return False
        session = record["session"]
        projected = not historical and source["sequence"] > self.live_sequence.get(session, -1)
        if projected:
            self.live_sequence[session] = source["sequence"]
        self.local_history.append(
            {
                "reception_id": record["id"],
                "event_id": source["event_id"],
                "center_s": at,
                "archive_mode": "HISTORY" if historical else "LIVE",
                "updated_live_projection": projected,
                "persist_elapsed_ms": elapsed,
            }
        )
        return True


def telemetry_trial(directory: Path, experiment_id: UUID, scenario: str) -> dict:
    paths = station_paths(scenario)
    cpu = process_time()
    start = perf_counter_ns()
    clock_known = scenario != "unknown-clock"
    centers_off = ((3.75, 4.25),) if scenario == "outages" else ()
    originals: list[dict] = []
    records: list[dict] = []
    topology: list[dict] = []
    evidence: list[dict] = []
    generation_ms: list[float] = []
    center_health: list[dict] = []
    latest_at = None
    file = directory / "receptions.sqlite"

    with closing(sqlite3.connect(file)) as db:
        archive = ReceptionArchive(db)
        for tick in range(int(DURATION * 1000 / INTERVAL_MS) + 1):
            at = tick * INTERVAL_MS / 1000
            offer = None
            if tick % 10 == 0 and at < EMIT_UNTIL:
                stage = perf_counter_ns()
                sequence = len(originals)
                item = {
                    "event_id": str(uuid5(experiment_id, f"sensor:{sequence}")),
                    "source": "synthetic-sensor",
                    "source_session": str(uuid5(experiment_id, "source-session")),
                    "sequence": sequence,
                    "generation_s": at,
                    "validity": "SYNTHETIC",
                    "measurement": {"temperature_c": 20 + sequence / 20},
                }
                originals.append(item)
                offer = json.dumps(item, separators=(",", ":")).encode()
                generation_ms.append((perf_counter_ns() - stage) / 1e6)
            for path in paths:
                if scenario == "outages" and path.site == "vehicle" and at == 4.5:
                    path.generation += 1
                    path.last = None
                path.generations.setdefault(path.generation, CommunicationQuality())
                station_down = within_windows(at, path.outages)
                backhaul_down = within_windows(at, path.backhaul_outages) or (
                    "simulated-broker-a" in path.dependencies
                    and scenario == "outages"
                    and 2.5 <= at < 3.5
                )
                center_down = within_windows(at, centers_off)
                signature = path.session(), station_down, backhaul_down, center_down
                if signature != path.previous_topology:
                    previous = path.previous_topology
                    topology.append(
                        {
                            "at_s": at,
                            "kind": "topology",
                            "station_id": path.site,
                            "session": path.session(),
                            "event": "JOIN"
                            if previous is None
                            else "LEAVE"
                            if path.site == "portable" and at == 3.75
                            else "JOIN"
                            if path.site == "portable" and at == 4.25
                            else "RESTART"
                            if previous[0] != signature[0]
                            else "LINK_CHANGE",
                            "observation": "OUTAGE" if station_down else "AVAILABLE",
                            "backhaul": "OUTAGE" if backhaul_down else "AVAILABLE",
                            "center": "OUTAGE" if center_down else "AVAILABLE",
                            "dependencies": path.dependencies,
                        }
                    )
                    path.previous_topology = signature

                def receive(payload, site=path, now=at, blocked=station_down):
                    if blocked:
                        return False
                    raw = json.loads(payload)
                    quality = site.generations.setdefault(site.generation, CommunicationQuality())
                    seq = raw["sequence"]
                    duplicate = seq in quality.unique
                    reordered = (
                        not duplicate
                        and quality.latest is not None
                        and raw["generation_s"] < quality.latest
                    )
                    quality.accept(Delivery(seq, raw["generation_s"], now, len(payload)))
                    observation: dict = {
                        "id": str(uuid5(experiment_id, f"reception:{len(records)}")),
                        "at_s": now,
                        "observed_s": now,
                        "station_id": site.site,
                        "path": site.site,
                        "station_kind": site.kind,
                        "session": site.session(),
                        "event_id": raw["event_id"],
                        "sequence": seq,
                        "validity": "SYNTHETIC",
                        "independent_sensor": False,
                        "clock_quality": "shared_virtual_clock" if clock_known else "UNKNOWN",
                        "delay_ms": round((now - raw["generation_s"]) * 1000, 3)
                        if clock_known
                        else None,
                        "aoi_s": quality.age(now) if clock_known else None,
                        "duplicate": duplicate,
                        "reordered": reordered,
                        "position": site.position(now),
                    }
                    if not duplicate and not reordered:
                        site.last = observation
                        site.last_known = observation
                    records.append(observation)
                    if len(site.archive_queue) == 32:
                        site.backlog_drops += 1
                    else:
                        site.archive_queue.append(observation)
                        site.backlog_peak = max(site.backlog_peak, len(site.archive_queue))
                    return True

                if offer is None:
                    path.wire.advance(at, receive)
                else:
                    path.wire.submit(offer, at, receive)

                def probe_result(payload, site=path, now=at, blocked=station_down):
                    if blocked:
                        return False
                    site.rtt.append({"at_s": now, "ms": round((now - float(payload)) * 1000, 3)})
                    return True

                def reflect(
                    payload, site=path, now=at, blocked=station_down, response=probe_result
                ):
                    if blocked:
                        return False
                    site.probe_reverse.submit(payload, now, response)
                    return True

                if tick % 40 == 0 and at < EMIT_UNTIL:
                    path.probe_forward.submit(str(at).encode(), at, reflect)
                else:
                    path.probe_forward.advance(at, reflect)
                path.probe_reverse.advance(at, probe_result)

                if not backhaul_down and not center_down:
                    for reception in path.archive_queue:
                        historical = (
                            reception["observed_s"] < at or reception["session"] != path.session()
                        )
                        archive.store(reception, originals[reception["sequence"]], at, historical)
                    path.archive_queue.clear()
                if tick % 20 == 0:
                    last = path.last
                    status = coverage_status(
                        at,
                        last,
                        station_down,
                        impaired=bool(
                            last
                            and ((last["delay_ms"] or 0) >= 150 or at - last["observed_s"] > 0.4)
                        ),
                    )
                    last_known = path.last_known
                    observed_at = last_known["observed_s"] if last_known else None
                    evidence.append(
                        {
                            "at_s": at,
                            "kind": "coverage",
                            "station_id": path.site,
                            "station_kind": path.kind,
                            "session": path.session(),
                            "status": status,
                            "position": last_known["position"] if last_known else path.position(at),
                            "position_basis": "last_observed"
                            if last_known
                            else "synthetic_station_plan",
                            "last_valid_observation_s": observed_at,
                            "valid_until_s": observed_at + VALID_FOR
                            if observed_at is not None
                            else None,
                            "spatial_support": "POINT_ONLY",
                            "observation": "OUTAGE" if station_down else "AVAILABLE",
                            "backhaul": "OUTAGE" if backhaul_down else "AVAILABLE",
                        }
                    )
            if tick % 20 == 0:
                snapshot = evidence[-len(paths) :]
                valid = any(
                    row["status"] in ("COVERED", "DEGRADED") and row["backhaul"] == "AVAILABLE"
                    for row in snapshot
                )
                center_up = not within_windows(at, centers_off)
                live = [
                    r["center_s"] for r in archive.local_history if r["updated_live_projection"]
                ]
                latest_at = max(live) if live else latest_at
                stale = latest_at is None or at - latest_at > VALID_FOR
                center_health.append(
                    {
                        "at_s": at,
                        "status": "OBSERVED" if valid and center_up and not stale else "UNKNOWN",
                        "last_live_center_s": latest_at,
                        "stale": stale,
                    }
                )

        if records and archive.local_history:
            first_log = archive.local_history[0]
            first = next(record for record in records if record["id"] == first_log["reception_id"])
            archive.store(first, originals[first["sequence"]], DURATION, True)
        archived = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        persisted = archive.local_history
        import_duplicates = archive.import_duplicates
        wal = file.with_name(file.name + "-wal")
        sqlite_sizes = {
            "database": file.stat().st_size,
            "wal": wal.stat().st_size if wal.exists() else 0,
        }
    metrics = []
    for path in paths:
        for generation, stats in path.generations.items():
            start_s = 0.0 if generation == 1 else 4.5
            stop_s = 4.5 if generation == 1 and path.generation > 1 else DURATION
            count = sum(start_s <= event["generation_s"] < stop_s for event in originals)
            period = [
                Delivery(p.sequence, p.sent_s - start_s, p.received_s - start_s, p.size)
                for p in stats.deliveries
            ]
            normalized = CommunicationQuality()
            for packet in period:
                normalized.accept(packet)
            report = normalized.report(
                count,
                stop_s - start_s,
                len(path.wire.queue) if generation == path.generation else 0,
                (),
            )
            # Incoming delayed packets from an older emitting interval can still be received.
            report["not_received_fraction"] = (
                None if path.generation > 1 else report["not_received_fraction"]
            )
            report["delay_max_ms"] = max(
                ((p.received_s - p.sent_s) * 1000 for p in stats.deliveries), default=None
            )
            report["rtt_ms"] = percentiles(
                [p["ms"] for p in path.rtt if start_s <= p["at_s"] < stop_s]
            )
            report["rtt_samples"] = [p for p in path.rtt if start_s <= p["at_s"] < stop_s]
            report["one_way_clock"] = "shared_virtual_clock" if clock_known else "UNKNOWN"
            report["path"] = path.site
            report["session"] = path.session(generation)
            report["window_origin_s"] = start_s
            report["queue_peak"] = path.backlog_peak
            report["queue_drops"] = path.backlog_drops
            report["disconnect_s"] = sum(
                max(0, min(b, stop_s) - max(a, start_s)) for a, b in path.outages
            )
            report["validity"] = "SYNTHETIC"
            # Per-reception raw evidence is in records with the proper clock tag.
            report.pop("delivery_sample")
            if not clock_known:
                report.update(
                    delay_ms=None,
                    delay_max_ms=None,
                    aoi_s=None,
                    jitter_mean_absolute_delay_change_ms=None,
                )
                for window in report["windows"]:
                    window.update(delay_ms=None, aoi_s=None)
            metrics.append(report)

    return {
        "originals": originals,
        "receptions": records,
        "persisted": persisted,
        "topology": topology,
        "coverage": evidence,
        "center_health": center_health,
        "paths": metrics,
        "summary": {
            "original_events": len(originals),
            "archived_unique_events": archived,
            "receptions": len(records),
            "archive_import_duplicates": import_duplicates,
            "historical_receptions": sum(r["archive_mode"] == "HISTORY" for r in persisted),
        },
        "resources": {
            "elapsed_ms": (perf_counter_ns() - start) / 1e6,
            "cpu_ms": (process_time() - cpu) * 1000,
            "peak_rss_kib_process": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "sqlite_bytes": sqlite_sizes,
        },
        "stages": {
            "generation": {"clock": "shared_virtual_clock"},
            "local_encode_ms": percentiles(generation_ms) | {"samples": len(generation_ms)},
            "station_receive": {"clock": "shared_virtual_clock" if clock_known else "UNKNOWN"},
            "center_receive": {
                "clock": "shared_virtual_clock",
                "model": "periodic simulation flush",
            },
            "persist_ms": percentiles([r["persist_elapsed_ms"] for r in persisted])
            | {"samples": len(persisted)},
            "browser_display_ms": None,
        },
    }
