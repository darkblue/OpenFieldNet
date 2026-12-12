"""Historical bench evidence. This module does not import live-state services."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Request
from ofn_protocol.bench import MAX_REPORT_BYTES, BenchReport
from pydantic import ValidationError

from .flight_replay import row, track

MAX_REPORTS = 384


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
            "reception_evidence_complete": False,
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
                reception_evidence_complete=all(
                    receiver["metrics"][key] == 0
                    for key in ("queue_overflow", "queue_remaining_at_stop", "invalid")
                ),
            )
        comparisons.append(result)
    correlated_ledger = len(comparisons) == 2 and all(
        item["status"] == "CORRELATED_LEDGER" for item in comparisons
    )
    good_counts = correlated_ledger and all(
        item["accepted_absent_from_ledger"] == item["persisted_outside_accepted"] == 0
        for item in comparisons
    )
    blocked = any(item["status"] == "BLOCKED" for item in reports)
    failed = any(
        item["metrics"]["sqlite_integrity"] is False
        or (item["metrics"]["queue_overflow"] or 0) > 0
        or (item["metrics"]["queue_remaining_at_stop"] or 0) > 0
        or (item["metrics"]["invalid"] or 0) > 0
        for item in reports
    )
    observed = len(reports) == 3 and all(item["status"] == "OBSERVED" for item in reports)
    execution = "BLOCKED" if blocked else ("PASS" if observed else "NOT_RUN")
    acceptance = "FAIL" if failed else "BLOCKED"
    if correlated_ledger and not good_counts:
        acceptance = "FAIL"
    if good_counts and not failed and publisher:
        published = publisher["metrics"]["accepted_by_adapter"] == publisher["metrics"]["offered"]
        if not published:
            acceptance = "FAIL"
        elif all(item["reception_evidence_complete"] for item in comparisons):
            acceptance = "PASS"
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
    db = sqlite3.connect(root / "reports.sqlite", timeout=5)
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                experiment TEXT, role TEXT, node TEXT, digest TEXT, original BLOB,
                PRIMARY KEY (experiment, role), UNIQUE (experiment, node)
            )
        """)
    except sqlite3.Error:
        db.close()
        raise
    return db


def save(root: Path, original: bytes) -> dict:
    if len(original) > MAX_REPORT_BYTES:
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


def catalogue(root: Path) -> list[dict[str, str]]:
    if not (root / "reports.sqlite").is_file():
        return []
    with closing(connect(root)) as db:
        records = db.execute("""
            SELECT DISTINCT experiment,
                json_extract(CAST(original AS TEXT), '$.transport') AS transport,
                json_extract(CAST(original AS TEXT), '$.source') AS source
            FROM reports ORDER BY experiment, transport, source
        """)
        return [
            {"experiment": identifier, "transport": transport, "source": source}
            for identifier, transport, source in records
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
        entries = catalogue(root())
        return {
            "mode": "REPLAY",
            "experiments": list(dict.fromkeys(item["experiment"] for item in entries)),
            "entries": entries,
        }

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
            if len(body) + len(chunk) > MAX_REPORT_BYTES:
                raise HTTPException(413, "bench_report_size_limit")
            body.extend(chunk)
        return await anyio.to_thread.run_sync(save, root(), bytes(body))

    return router
