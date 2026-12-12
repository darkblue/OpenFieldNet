"""Immutable ground runs and passive plan overlays for Review."""

import json
import shutil
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Query, Request, Response
from ofn_mavlink.logs import MAX_BYTES
from ofn_protocol.ground import GroundRun
from ofn_protocol.lineage import content_identity

from .flight_replay import finite, position
from .ground_analysis import analyze, from_log, overview, replay_track, topic_groups
from .ground_export import encoded, export_files, packed, summary_rows, table

MAX_RUNS = 256
MAX_RAW = 512 * 1024**2
EXPORT_SLOT = BoundedSemaphore(1)
SAMPLES = Path("fixtures/flight-review")
EXAMPLES = ("ground-a", "ground-b")


def connect(root: Path):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(root / "ground.sqlite")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, experiment TEXT, meta TEXT, digest TEXT, raw BLOB, plan BLOB);
    CREATE TABLE IF NOT EXISTS derived(identity TEXT PRIMARY KEY,session TEXT UNIQUE,source TEXT,series TEXT,part INTEGER,first REAL,last REAL,bytes INTEGER);
    CREATE INDEX IF NOT EXISTS derived_range ON derived(series,first,last);
    CREATE INDEX IF NOT EXISTS derived_origin ON derived(source);
    CREATE INDEX IF NOT EXISTS runs_experiment ON runs(experiment);
    CREATE TABLE IF NOT EXISTS samples(session TEXT, t REAL, idx INTEGER, sample TEXT, PRIMARY KEY(session,t,idx));
    """)
    return db


def save(root: Path, data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "ground_size")
    try:
        run = GroundRun.model_validate_json(data)
    except ValueError as exc:
        raise HTTPException(422, "ground_schema_or_clock") from exc
    meta = run.model_dump(mode="json", exclude={"observations"})
    digest = sha256(data).hexdigest()
    key = str(run.session)
    identity = content_identity(meta) or key
    with closing(connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT digest FROM runs WHERE id=?", (key,)).fetchone()
        if prior and prior[0] != digest:
            raise HTTPException(409, "session_conflict")
        existing = db.execute(
            "SELECT r.id,r.digest,r.raw FROM derived d JOIN runs r ON r.id=d.session WHERE d.identity=?",
            (identity,),
        ).fetchone()
        if existing and existing[0] != key:
            prior_run = GroundRun.model_validate_json(existing[2])
            if prior_run.observations != run.observations:
                raise HTTPException(409, "derivation_conflict")
            return {
                "mode": "REPLAY",
                "session": existing[0],
                "sha256": existing[1],
                "duplicate": True,
            }
        if not prior:
            if (
                run.series_id
                and db.execute(
                    "SELECT 1 FROM derived WHERE series=? AND part=?",
                    (str(run.series_id), run.part),
                ).fetchone()
            ):
                raise HTTPException(409, "part_conflict")
            if db.execute("SELECT coalesce(sum(length(raw)),0) FROM runs").fetchone()[0] + len(
                data
            ) > MAX_RAW or shutil.disk_usage(root).free < 64 * 1024**2 + 4 * len(data):
                raise HTTPException(507, "archive_budget")
            db.execute(
                "INSERT INTO derived VALUES(?,?,?,?,?,?,?,?)",
                (
                    identity,
                    key,
                    run.log_sha256,
                    str(run.series_id) if run.series_id else None,
                    run.part,
                    run.observations[0].t,
                    run.observations[-1].t,
                    len(data),
                ),
            )
            if db.execute("SELECT count(*) FROM runs").fetchone()[0] >= MAX_RUNS:
                raise HTTPException(409, "ground_quota")
            db.execute(
                "INSERT INTO runs VALUES(?,?,?,?,?,NULL)",
                (key, str(run.experiment), encoded(meta), digest, data),
            )
            db.executemany(
                "INSERT INTO samples VALUES(?,?,?,?)",
                (
                    (key, p.t, i, p.model_dump_json(exclude_none=True))
                    for i, p in enumerate(run.observations)
                ),
            )
    return {"mode": "REPLAY", "session": key, "sha256": digest, "duplicate": bool(prior)}


def read(root: Path, key: UUID, lo: float | None = None, hi: float | None = None):
    with closing(connect(root)) as db:
        item = db.execute(
            "SELECT meta,digest,raw,plan FROM runs WHERE id=?", (str(key),)
        ).fetchone()
        if not item:
            raise HTTPException(404, "ground_not_found")
        meta, digest, raw, plan = item
        if sha256(raw).hexdigest() != digest:
            raise HTTPException(409, "ground_digest_mismatch")
        run = GroundRun.model_validate_json(raw)
        if lo is not None or hi is not None:
            run.observations = [
                p
                for p in run.observations
                if (lo is None or p.t >= lo) and (hi is None or p.t <= hi)
            ]
            if not run.observations:
                raise HTTPException(422, "empty_interval")
        return json.loads(meta), analyze(run), digest, plan


def replay(root: Path, key: UUID):
    meta, analysis, _, _ = read(root, key)
    return replay_track(meta, analysis["points"]) | {"time_limit_s": meta.get("time_limit_s", 1)}


def parse_plan(data: bytes) -> dict:
    """Read simple global waypoint references only. Never interpret other commands as positions."""
    lines = data.decode("utf-8-sig").splitlines()
    if lines and lines[0].strip() in {"QGC WPL 110", "QGC WPL 120"}:
        kind = "WPL"
        records = []
        for line in lines[1:]:
            if not line.strip():
                continue
            fields = line.split()
            if len(fields) != 12:
                raise ValueError("WPL columns")
            records.append((int(fields[3]), int(fields[2]), [float(x) for x in fields[8:11]]))
    else:
        kind = "QGC Plan"
        plan = json.loads(data)
        if plan.get("fileType") != "Plan":
            raise ValueError("unsupported plan")
        records = [
            (p.get("command"), p.get("frame"), p.get("params", [])[4:7])
            for p in plan["mission"]["items"]
        ]
    if not 1 <= len(records) <= 2000:
        raise ValueError("plan size")
    result = []
    refs = {0: "MSL", 3: "RELATIVE", 10: "TERRAIN"}
    for index, (command, frame, coords) in enumerate(records):
        geo = None
        if command == 16 and frame in refs and len(coords) == 3:
            lat, lon, alt = coords
            geo = position(lon, lat, finite(alt), refs[frame])
        result.append({"index": index, "position": geo})
    return {
        "format": kind,
        "sha256": sha256(data).hexdigest(),
        "references": result,
        "mode": "REPLAY",
    }


async def body(request: Request, limit: int = MAX_BYTES) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "ground_size")
        data.extend(chunk)
    return bytes(data)


def attach(root: Path, key: UUID, data: bytes):
    try:
        result = parse_plan(data)
    except (KeyError, AttributeError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise HTTPException(422, "unsupported_plan") from exc
    with closing(connect(root)) as db, db:
        changed = db.execute(
            "UPDATE runs SET plan=? WHERE id=? AND (plan IS NULL OR plan=?)", (data, str(key), data)
        )
        if not changed.rowcount:
            raise HTTPException(409, "missing_run_or_existing_plan")
    return result


def download(name: str, data: bytes):
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


def routes(require, operator, root, report_for):
    from . import series

    router = APIRouter(prefix="/ground")
    router.include_router(series.routes(require, root))

    @router.get("")
    def catalogue(request: Request):
        require(request)
        with closing(connect(root())) as db:
            return {
                "mode": "REPLAY",
                "runs": [
                    json.loads(raw)
                    for (raw,) in db.execute("SELECT meta FROM runs ORDER BY rowid DESC")
                ],
            }

    @router.post("")
    async def upload(request: Request):
        require(request)
        operator(request)
        return await anyio.to_thread.run_sync(save, root(), await body(request))

    @router.post("/examples")
    def examples(request: Request):
        require(request)
        operator(request)
        return [save(root(), (SAMPLES / (name + ".json")).read_bytes()) for name in EXAMPLES]

    @router.get("/logs/{identifier}/topics")
    def topics(request: Request, identifier: UUID):
        require(request)
        report = report_for(identifier)
        return [
            {"topic": topic, "epoch": epoch, "count": len(rows)}
            for (topic, epoch), rows in topic_groups(report).items()
        ]

    @router.post("/logs/{identifier}")
    def import_log(request: Request, identifier: UUID, topic: str | None = None, epoch: int = 0):
        require(request)
        operator(request)
        try:
            run = from_log(report_for(identifier), identifier, topic, epoch)
        except ValueError as exc:
            raise HTTPException(422, "no_valid_log_projection") from exc
        return save(root(), run.model_dump_json(exclude_none=True).encode())

    @router.get("/summary.csv")
    def summary(request: Request, ids: Annotated[list[UUID], Query(min_length=1, max_length=6)]):
        require(request)
        rows = []
        seen = set()
        for key in dict.fromkeys(ids):
            meta, analysis, _, _ = read(root(), key)
            series_id = meta.get("series_id")
            if series_id and series_id in seen:
                raise HTTPException(409, "use_series_summary_for_multiple_parts")
            seen.add(series_id)
            rows.extend(summary_rows(meta, analysis))
        return download("multi-run.csv", table(rows))

    @router.get("/series/{series}")
    def series_parts(request: Request, series: UUID, start: float = 0, end: float = 1e12):
        require(request)
        with closing(connect(root())) as db:
            parts = db.execute(
                "SELECT session,part,first,last,bytes FROM derived WHERE series=? AND last>=? AND first<=? ORDER BY part",
                (str(series), start, end),
            )
            return {
                "mode": "REPLAY",
                "parts": [
                    dict(zip(("session", "part", "start", "end", "bytes"), row, strict=True))
                    for row in parts
                ],
            }

    @router.get("/{key}")
    def detail(request: Request, key: UUID, start: float | None = None, end: float | None = None):
        require(request)
        meta, analysis, digest, plan = read(root(), key, start, end)
        points = overview(analysis.pop("points"))
        return {
            "meta": meta,
            "sha256": digest,
            "points": points,
            "plan": parse_plan(plan) if plan else None,
            **analysis,
        }

    @router.get("/{key}/samples")
    def page(
        request: Request,
        key: UUID,
        start: float = 0,
        end: float = 1e12,
        offset: Annotated[int, Query(ge=0, le=20000)] = 0,
        limit: Annotated[int, Query(ge=1, le=500)] = 500,
    ):
        require(request)
        with closing(connect(root())) as db:
            records = db.execute(
                "SELECT sample FROM samples WHERE session=? AND t BETWEEN ? AND ? ORDER BY t,idx LIMIT ? OFFSET ?",
                (str(key), start, end, limit, offset),
            )
            return {"mode": "REPLAY", "rows": [json.loads(sample) for (sample,) in records]}

    @router.post("/{key}/plan")
    async def upload_plan(request: Request, key: UUID):
        require(request)
        operator(request)
        return await anyio.to_thread.run_sync(attach, root(), key, await body(request, 512 * 1024))

    @router.get("/{key}/export/{name}")
    def export(
        request: Request, key: UUID, name: str, start: float | None = None, end: float | None = None
    ):
        require(request)
        if not EXPORT_SLOT.acquire(blocking=False):
            raise HTTPException(429, "export_busy")
        try:
            meta, analysis, digest, _ = read(root(), key, start, end)
            bundle = name == "evidence.zip"
            files = export_files(meta, analysis, digest, None if bundle else name)
            if bundle:
                return download(name, packed(files))
            if name not in files:
                raise HTTPException(404, "unsupported_export")
            return download(name, files[name])
        finally:
            EXPORT_SLOT.release()

    return router
