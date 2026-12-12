"""Operator ingest and viewer-only offline log and reference-frame analysis."""

import csv
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Annotated
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, HTTPException, Query, Request, Response
from ofn_mavlink.alignment import Anchor, align
from ofn_mavlink.logs import MAX_BYTES, Format
from ofn_mavlink.registration import FrameName, SceneReference, coordinates, model_direction_enu
from pydantic import BaseModel, ConfigDict

from . import communication_archive, ground, physical_bench, recorded_media
from .flight_replay import (
    DEMO_ID,
    FlightSelection,
    build,
    center_tracks,
    demo,
    experiment_tracks,
    fixture_tracks,
    log_track,
)

ARCHIVE_LOCK = Lock()
MAX_FILES = 16


class AlignInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    source: UUID
    target: UUID
    seconds: float
    anchor: Anchor | None = None


class RegisterInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    point: tuple[float, float, float]
    source: FrameName
    target: FrameName
    vertical_datum: str | None = None
    pose: tuple[float, float, float] | None = None


def root() -> Path:
    value = os.getenv("OFN_REVIEW_DIR")
    if not value:
        raise HTTPException(503, "review_profile_disabled")
    return Path(value)


def report_for(identifier: UUID) -> dict:
    path = root() / str(identifier) / "report.json"
    if not path.is_file():
        raise HTTPException(404, "log_not_found")
    return json.loads(path.read_text())


def save(
    format: Format,
    body: bytes,
    experiment: str,
    vehicle: str,
    source: str,
) -> dict:
    directory = root()
    identifier = uuid4()
    folder = directory / str(identifier)
    with ARCHIVE_LOCK:
        directory.mkdir(parents=True, exist_ok=True)
        if (
            sum(
                path.is_dir() and path.name not in {"media", "bench", "ground"}
                for path in directory.iterdir()
            )
            >= MAX_FILES
        ):
            raise HTTPException(409, "review_archive_quota")
        folder.mkdir()
    original = folder / "original"
    original.write_bytes(body)
    original.chmod(0o440)
    report = folder / "report.json"
    staged = folder / "report.partial"
    args = [
        sys.executable,
        "-m",
        "ofn_mavlink.review_cli",
        format,
        str(original),
        str(staged),
        "--id",
        str(identifier),
        f"--experiment={experiment}",
        f"--vehicle={vehicle}",
        f"--source={source}",
    ]
    failure = None
    try:
        subprocess.run(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=12,
            env=os.environ | {"OPENBLAS_NUM_THREADS": "1"},
        )
    except subprocess.TimeoutExpired:
        failure = "parser_timeout"
    except subprocess.CalledProcessError:
        failure = "parser_process_failed"
    if failure:
        staged.write_text(
            json.dumps(
                {
                    "log_id": str(identifier),
                    "experiment_id": experiment,
                    "vehicle_id": vehicle,
                    "source_id": source,
                    "format": format,
                    "firmware_version": None,
                    "schema_version": 1,
                    "timestamp_basis": "unknown",
                    "coordinate_frame": None,
                    "data_provenance": "UNVERIFIED_IMPORT",
                    "file_hash": sha256(body).hexdigest(),
                    "parsing_status": "invalid",
                    "issues": [failure],
                    "topics": [],
                    "points": [],
                }
            )
        )
    staged.rename(report)
    result = json.loads(report.read_text())
    result.pop("points")
    return result


def routes(
    require: Callable[[Request], None],
    operator: Callable[[Request], None],
    lab_archive: Callable[..., dict],
) -> APIRouter:
    from . import acceptance

    router = APIRouter(prefix="/api/v1/review")
    router.include_router(acceptance.routes(require, operator, root))
    router.include_router(recorded_media.routes(require, operator, lambda: root() / "media"))
    router.include_router(physical_bench.routes(require, operator, lambda: root() / "bench"))

    router.include_router(ground.routes(require, operator, lambda: root() / "ground", report_for))

    @router.get("/communication")
    def communication(request: Request):
        require(request)
        return communication_archive.report()

    @router.post("/flight")
    def flight(request: Request, selection: FlightSelection):
        require(request)
        source = selection.source
        master: dict = {"log_id": source, "timestamp_basis": "simulation"}
        devices: list[str] = []
        if source == DEMO_ID:
            data = demo()
            tracks = fixture_tracks(data)
            recording = data["recording"]
        elif source.startswith("series:"):
            from .series import timeline

            try:
                tracks = [timeline(root() / "ground", UUID(source[7:]))]
            except ValueError as exc:
                raise HTTPException(422, "invalid_series") from exc
            master.update(
                timestamp_basis=tracks[0]["basis"], time_limit_s=tracks[0]["time_limit_s"]
            )
            recording = None
        elif source.startswith("ground:"):
            try:
                session = UUID(source.removeprefix("ground:"))
            except ValueError as exc:
                raise HTTPException(422, "invalid_ground_session") from exc
            tracks = [ground.replay(root() / "ground", session)]
            master["timestamp_basis"] = tracks[0]["basis"]
            master["time_limit_s"] = tracks[0]["time_limit_s"]
            recording = None
        elif source.startswith("comm:"):
            tracks = communication_archive.scenario_tracks(source.removeprefix("comm:"))
            recording = None
        elif source.startswith("bench:"):
            try:
                identifier = UUID(source.removeprefix("bench:"))
            except ValueError as exc:
                raise HTTPException(422, "invalid_bench_experiment") from exc
            tracks = physical_bench.tracks(root() / "bench", identifier)
            recording = None
        elif source == "center":
            master["timestamp_basis"] = "utc"
            tracks = center_tracks(request.app, selection.device)
            recording = None
        elif source.startswith("experiment:"):
            try:
                experiment = UUID(source.removeprefix("experiment:"))
            except ValueError as exc:
                raise HTTPException(422, "invalid_experiment") from exc
            archived = lab_archive(f"experiments/{experiment}")
            devices = [
                node["device_id"]
                for node in archived["config"]["nodes"]
                if node["kind"] == "aircraft"
            ]
            tracks = experiment_tracks(archived, selection.device)
            recording = None
        else:
            try:
                identifier = UUID(source)
            except ValueError as exc:
                raise HTTPException(422, "invalid_replay_source") from exc
            report = report_for(identifier)
            master = {"log_id": str(identifier), "timestamp_basis": report["timestamp_basis"]}
            tracks = [log_track(report, True)]
            recording = None
        for identifier in dict.fromkeys(selection.compare_logs):
            if str(identifier) != master["log_id"]:
                tracks.append(log_track(report_for(identifier), False))
        return build(master, tracks, selection.anchors) | {
            "recording": recording,
            "devices": devices,
        }

    @router.get("/gcs")
    def gcs(request: Request):
        require(request)
        path = Path("docs/results/phase-51-gcs.json")
        return {
            "mode": "REPLAY",
            "evidence": json.loads(path.read_text()) if path.is_file() else [],
        }

    @router.get("/logs")
    def logs(request: Request):
        require(request)
        if not os.getenv("OFN_REVIEW_DIR"):
            return {"mode": "REPLAY", "enabled": False, "logs": []}
        records = []
        for path in sorted(root().glob("*/report.json")):
            record = json.loads(path.read_text())
            record.pop("points")
            records.append(record)
        return {"mode": "REPLAY", "enabled": True, "logs": records}

    @router.post("/logs/{format}", status_code=201)
    async def upload(
        request: Request,
        format: Format,
        experiment: Annotated[str, Query(min_length=1, max_length=64)],
        vehicle: Annotated[str, Query(min_length=1, max_length=64)],
        source: Annotated[str, Query(min_length=1, max_length=64)],
    ):
        require(request)
        operator(request)
        root()
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "log_too_large")
            body.extend(chunk)
        if not body:
            raise HTTPException(422, "log_empty")
        return await anyio.to_thread.run_sync(
            save,
            format,
            bytes(body),
            experiment,
            vehicle,
            source,
            limiter=request.app.state.review_threads,
        )

    @router.get("/logs/{identifier}")
    def series(
        request: Request,
        identifier: UUID,
        topic: Annotated[str | None, Query(max_length=128)] = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 500,
        near: Annotated[float | None, Query(allow_inf_nan=False)] = None,
        offset: Annotated[int, Query(ge=0, le=20000)] = 0,
    ):
        require(request)
        report = report_for(identifier)
        points = report.pop("points")
        if topic is not None:
            points = [point for point in points if point["topic"] == topic]
        if near is not None:
            points = sorted(
                (point for point in points if point["seconds"] is not None),
                key=lambda point: abs(point["seconds"] - near),
            )
        end = offset + limit
        return {
            "mode": "REPLAY",
            "metadata": report,
            "points": points[offset:end],
            "next_offset": end if end < len(points) else None,
            "point_count": len(points),
        }

    @router.get("/logs/{identifier}/csv")
    def export(request: Request, identifier: UUID, topic: Annotated[str, Query(max_length=128)]):
        require(request)
        report = report_for(identifier)
        rows = [point for point in report["points"] if point["topic"] == topic]
        keys = sorted({key for point in rows for key in point["fields"]})
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["time_s", *(cell(key) for key in keys)])
        for row in rows:
            writer.writerow(
                [
                    row["seconds"],
                    *(cell(row["fields"].get(key)) for key in keys),
                ]
            )
        return Response(
            buffer.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{identifier}.csv"'},
        )

    @router.post("/align")
    def alignment(request: Request, body: AlignInput):
        require(request)
        source = report_for(body.source)
        target = report_for(body.target)
        return align(body.seconds, source, target, body.anchor)

    def reference() -> SceneReference:
        manifest = Path(os.getenv("OFN_SCENE_REFERENCE", "configs/scenes/phase51-reference.json"))
        return SceneReference.model_validate_json(manifest.read_bytes())

    @router.get("/scene")
    def scene(request: Request):
        require(request)
        return {
            "mode": "REPLAY",
            "enabled": bool(os.getenv("OFN_REVIEW_DIR")),
            "reference": reference(),
        }

    @router.post("/scene")
    def registration(request: Request, body: RegisterInput):
        require(request)
        root()
        result = coordinates(reference(), body.point, body.source, body.target, body.vertical_datum)
        if body.pose is not None and result["status"] == "registered":
            result["model_axes_enu"] = [
                model_direction_enu(axis, body.pose) for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1))
            ]
        return result

    return router


def cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value
