"""Historical bench evidence. This module does not import live-state services."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from .flight_replay import row, track

MAX_BYTES = 64 * 1024
MAX_REPORTS = 384
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
SHA = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Count = Annotated[int, Field(ge=0)]
Bitmap = Annotated[str, Field(pattern=r"^[a-f0-9]{15000}$")]
Status = Literal["OBSERVED", "BLOCKED", "NOT_RUN"]
Scope = Literal[
    "SYNTHETIC_SOFTWARE_ONLY",
    "PHYSICAL_LAN_SYNTHETIC_PAYLOAD",
    "PHYSICAL_SENSOR_OBSERVATION",
    "RECORDED_DATA",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Build(StrictModel):
    git_commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
    build_id: ID
    software_version: ID
    architecture: ID
    python: ID
    manifest_sha256: SHA
    signature: Literal["UNSIGNED"]


class Connection(StrictModel):
    at: AwareDatetime
    ready: bool


class Metrics(StrictModel):
    offered: Count | None = None
    accepted_by_adapter: Count | None = None
    received: Count | None = None
    duplicate: Count | None = None
    reordered: Count | None = None
    invalid: Count | None = None
    queue_overflow: Count | None = None
    queue_remaining_at_stop: Count | None = None
    sqlite_integrity: bool | None = None
    sqlite_bytes: Count | None = None
    wal_bytes: Count | None = None
    cpu_seconds: float | None = Field(default=None, ge=0)
    peak_rss_kib: Count | None = None
    temperature_c_before: list[float] = Field(default_factory=list, max_length=32)
    temperature_c_after: list[float] = Field(default_factory=list, max_length=32)
    tcp_connect_ms: list[Annotated[float, Field(ge=0)]] = Field(default_factory=list, max_length=3)
    interface_bytes_delta: dict[Literal["rx", "tx"], Count] | None = None
    disk_free_bytes: Count | None = None


class BenchReport(StrictModel):
    schema_version: Literal[1]
    experiment: UUID
    node: ID
    node_session: UUID
    role: Literal["publisher", "receiver-a", "receiver-b"]
    transport: Literal["mqtt", "zenoh"]
    source_session: UUID | None = None
    status: Status
    source: Scope
    payload: Literal["synthetic-temperature", "sensor-observation", "recorded"]
    clock_quality: Literal["UNVERIFIED_ACROSS_NODES"]
    device_model: str = Field(max_length=128)
    system_version: str = Field(max_length=160)
    interface: ID | None = None
    build: Build
    started_at: AwareDatetime
    ended_at: AwareDatetime
    seconds: float = Field(ge=0)
    sequence_map: Bitmap | None = None
    connection_events: list[Connection] = Field(max_length=128)
    metrics: Metrics

    @model_validator(mode="after")
    def validate_evidence(self) -> "BenchReport":
        if self.ended_at < self.started_at:
            raise ValueError("end precedes start")
        payload = {
            "SYNTHETIC_SOFTWARE_ONLY": "synthetic-temperature",
            "PHYSICAL_LAN_SYNTHETIC_PAYLOAD": "synthetic-temperature",
            "PHYSICAL_SENSOR_OBSERVATION": "sensor-observation",
            "RECORDED_DATA": "recorded",
        }
        if self.payload != payload[self.source]:
            raise ValueError("payload does not match evidence source")
        if self.source.startswith("PHYSICAL") and (
            not self.device_model.startswith("Raspberry Pi ") or self.interface is None
        ):
            raise ValueError("physical Pi evidence requires a board model and interface")
        if self.status != "OBSERVED" or self.payload != "synthetic-temperature":
            return self
        m = self.metrics
        count = cardinality(self.sequence_map)
        if self.role == "publisher":
            if (
                self.source_session is None
                or m.offered is None
                or m.accepted_by_adapter is None
                or not count == m.accepted_by_adapter <= m.offered <= 60_000
            ):
                raise ValueError("inconsistent publisher acceptance evidence")
            assert self.sequence_map is not None
            for index, byte in enumerate(bytes.fromhex(self.sequence_map)):
                if byte >> min(8, max(0, m.offered - index * 8)):
                    raise ValueError("accepted sequence exceeds the offered range")
        elif (
            m.received is None
            or m.duplicate is None
            or m.reordered is None
            or m.duplicate > m.received
            or m.reordered > m.received - m.duplicate
            or (self.source_session is None and self.sequence_map is not None)
            or (self.source_session is not None and count != m.received - m.duplicate)
        ):
            raise ValueError("inconsistent durable reception evidence")
        return self


def cardinality(bitmap: str | None) -> int | None:
    return None if bitmap is None else sum(byte.bit_count() for byte in bytes.fromhex(bitmap))


def correlate(reports: list[dict]) -> dict:
    """Compare exact accepted and persisted ID sets for one publisher session."""
    publisher = next((report for report in reports if report["role"] == "publisher"), None)
    comparisons = []
    for receiver in (report for report in reports if report["role"] != "publisher"):
        result: dict = {
            "node": receiver["node"],
            "role": receiver["role"],
            "accepted_absent_from_ledger": None,
            "persisted_outside_accepted": None,
            "status": "UNKNOWN",
        }
        if (
            publisher
            and publisher["status"] == receiver["status"] == "OBSERVED"
            and publisher["source"] == receiver["source"]
            and publisher["transport"] == receiver["transport"]
            and publisher["build"]["git_commit"] == receiver["build"]["git_commit"]
            and publisher["build"]["build_id"] == receiver["build"]["build_id"]
            and publisher["source_session"] == receiver["source_session"]
            and publisher["node"] != receiver["node"]
            and publisher["sequence_map"] is not None
            and receiver["sequence_map"] is not None
            and receiver["metrics"]["sqlite_integrity"] is True
        ):
            accepted = bytes.fromhex(publisher["sequence_map"])
            persisted = bytes.fromhex(receiver["sequence_map"])
            pairs = list(zip(accepted, persisted, strict=True))
            result.update(
                accepted_absent_from_ledger=sum((sent & ~got).bit_count() for sent, got in pairs),
                persisted_outside_accepted=sum((got & ~sent).bit_count() for sent, got in pairs),
                status="CORRELATED_LEDGER",
            )
        comparisons.append(result)
    correlated_ledger = len(comparisons) == 2 and all(
        item["status"] == "CORRELATED_LEDGER" for item in comparisons
    )
    good_counts = correlated_ledger and all(
        item["accepted_absent_from_ledger"] == item["persisted_outside_accepted"] == 0
        for item in comparisons
    )
    blocked = any(item["status"] != "OBSERVED" for item in reports)
    failed = any(
        item["metrics"]["sqlite_integrity"] is False
        or (item["metrics"]["queue_overflow"] or 0) > 0
        or (item["metrics"]["queue_remaining_at_stop"] or 0) > 0
        or (item["metrics"]["invalid"] or 0) > 0
        for item in reports
    )
    execution = "BLOCKED" if blocked else "PASS" if correlated_ledger else "NOT_RUN"
    acceptance = "FAIL" if failed else "BLOCKED"
    if good_counts and not failed and publisher:
        published = publisher["metrics"]["accepted_by_adapter"] == publisher["metrics"]["offered"]
        acceptance = "PASS" if published else "FAIL"
    elif correlated_ledger:
        acceptance = "FAIL"
    return {
        "execution": execution,
        "acceptance": acceptance,
        "comparisons": comparisons,
        "status": "CORRELATED_LEDGER" if correlated_ledger else "UNKNOWN",
        "one_way_delay_ms": None,
        "protocol_rtt_ms": None,
        "network_loss_rate": None,
    }


def connect(root: Path) -> sqlite3.Connection:
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return sqlite3.connect(root / "reports.sqlite", timeout=5)


def save(root: Path, original: bytes) -> dict:
    if len(original) > MAX_BYTES:
        raise HTTPException(413, "bench_report_size_limit")
    try:
        report = BenchReport.model_validate_json(original)
    except ValidationError as exc:
        issues = [
            {"field": ".".join(map(str, item["loc"])), "type": item["type"]}
            for item in exc.errors()
        ]
        raise HTTPException(422, {"reason": "invalid_bench_report", "issues": issues}) from exc
    digest = sha256(original).hexdigest()
    experiment = str(report.experiment)
    with closing(connect(root)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                experiment TEXT, role TEXT, node TEXT, digest TEXT, original BLOB,
                PRIMARY KEY (experiment, role), UNIQUE (experiment, node)
            )
        """)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute(
            "SELECT digest FROM reports WHERE experiment=? AND (role=? OR node=?)",
            (experiment, report.role, report.node),
        ).fetchall()
        if prior and prior != [(digest,)]:
            raise HTTPException(409, "bench_report_identity_conflict")
        if not prior:
            if db.execute("SELECT count(*) FROM reports").fetchone()[0] >= MAX_REPORTS:
                raise HTTPException(409, "bench_archive_quota")
            db.execute(
                "INSERT INTO reports VALUES (?,?,?,?,?)",
                (experiment, report.role, report.node, digest, original),
            )
    return {"experiment": experiment, "sha256": digest, "duplicate": bool(prior), "mode": "REPLAY"}


def experiment_ids(root: Path) -> list[str]:
    if not (root / "reports.sqlite").is_file():
        return []
    with closing(connect(root)) as db:
        return [
            item[0]
            for item in db.execute("SELECT DISTINCT experiment FROM reports ORDER BY experiment")
        ]


def experiment(root: Path, identifier: UUID) -> dict:
    reports = []
    if (root / "reports.sqlite").is_file():
        with closing(connect(root)) as db:
            for digest, original in db.execute(
                "SELECT digest, original FROM reports WHERE experiment=? ORDER BY role",
                (str(identifier),),
            ):
                model = BenchReport.model_validate_json(original)
                reports.append(model.model_dump(mode="json") | {"sha256": digest})
    if not reports:
        raise HTTPException(404, "bench_experiment_not_found")
    return {
        "mode": "REPLAY",
        "experiment": str(identifier),
        "correlation": correlate(reports),
        "reports": [{k: v for k, v in report.items() if k != "sequence_map"} for report in reports],
    }


def tracks(root: Path, identifier: UUID) -> list[dict]:
    result = []
    for report in experiment(root, identifier)["reports"]:
        node = report["node"]
        records = [
            row(
                "node-connection",
                event,
                seconds=datetime.fromisoformat(event["at"]).timestamp(),
                at=event["at"],
            )
            for event in report["connection_events"]
        ]
        records.append(
            row(
                "node-summary",
                report["metrics"] | {"source": report["source"], "status": report["status"]},
                seconds=datetime.fromisoformat(report["ended_at"]).timestamp(),
                at=report["ended_at"],
            )
        )
        result.append(
            track(f"bench-{node}", "communication", node, "utc", report["source"], records)
        )
    return result


def routes(
    require: Callable[[Request], None],
    operator: Callable[[Request], None],
    root: Callable[[], Path],
) -> APIRouter:
    router = APIRouter(prefix="/physical-bench")

    @router.get("")
    def index(request: Request):
        require(request)
        return {"mode": "REPLAY", "experiments": experiment_ids(root())}

    @router.get("/{identifier}")
    def detail(request: Request, identifier: UUID):
        require(request)
        return experiment(root(), identifier)

    @router.post("", status_code=201)
    async def ingest(request: Request):
        require(request)
        operator(request)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "bench_report_size_limit")
            body.extend(chunk)
        return await anyio.to_thread.run_sync(save, root(), bytes(body))

    return router
