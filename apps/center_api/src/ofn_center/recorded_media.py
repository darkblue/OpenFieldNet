"""Authorized finite recordings served separately from live video and telemetry."""

import json
import shutil
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from .flight_replay import DEMO_ID, demo

MAX_MEDIA_BYTES = 64 * 1024 * 1024
MAX_RECORDINGS = 128
TOTAL_BYTES = 1024**3
LOCK = Lock()
EXAMPLE = Path("fixtures/flight-review/clock.webm")
TYPES = {"mp4": "video/mp4", "webm": "video/webm"}


def entry(identifier: str, root: Callable[[], Path]) -> tuple[dict, Path]:
    if identifier == DEMO_ID:
        return demo()["recording"], EXAMPLE
    try:
        folder = root() / str(UUID(identifier))
    except ValueError as exc:
        raise HTTPException(404, "recording_not_found") from exc
    manifest = folder / "media.json"
    if not manifest.is_file():
        raise HTTPException(404, "recording_not_found")
    return json.loads(manifest.read_text()), folder / "original"


def routes(
    require: Callable[[Request], None],
    operator: Callable[[Request], None],
    archive: Callable[[], Path],
) -> APIRouter:
    router = APIRouter()

    @router.get("/recordings")
    def catalogue(request: Request):
        require(request)
        paths = []
        try:
            paths = sorted(archive().glob("*/media.json"))
        except HTTPException as error:
            if error.status_code != 503:
                raise
        rows = [(demo()["recording"], EXAMPLE)]
        rows.extend((json.loads(path.read_text()), path.parent / "original") for path in paths)
        rows.sort(key=lambda pair: (pair[0].get("series") or "", pair[0].get("segment", 0)))
        previous: dict[str, int] = {}
        for item, _ in rows:
            key = item.get("series")
            if key:
                item["missing_before"] = item["segment"] - previous.get(key, -1) - 1
                previous[key] = item["segment"]
        return {
            "mode": "REPLAY",
            "recordings": [
                item | {"availability": "available" if path.is_file() else "missing"}
                for item, path in rows
            ],
        }

    @router.api_route("/recordings/{identifier}/content", methods=["GET", "HEAD"])
    def read_recording(request: Request, identifier: str):
        require(request)
        item, path = entry(identifier, archive)
        if not path.is_file():
            raise HTTPException(404, "recording_file_missing")
        return FileResponse(
            path,
            media_type=TYPES[item["format"]],
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post("/recordings/{format}", status_code=201)
    async def upload(
        request: Request,
        format: Literal["webm", "mp4"],
        source: Annotated[str, Query(min_length=1, max_length=100)],
        experiment: Annotated[str, Query(min_length=1, max_length=64)],
        device: Annotated[str, Query(pattern=r"^[a-zA-Z0-9_.-]{1,48}$")],
        duration_s: Annotated[float, Query(gt=0, le=86400, allow_inf_nan=False)],
        width: Annotated[int, Query(ge=1, le=8192)],
        height: Annotated[int, Query(ge=1, le=8192)],
        series: UUID | None = None,
        segment: Annotated[int, Query(ge=0, le=9999)] = 0,
        frame_rate: Annotated[float | None, Query(gt=0, le=480, allow_inf_nan=False)] = None,
        interrupted: bool = False,
        original_start_s: Annotated[float | None, Query(ge=0, le=1e12, allow_inf_nan=False)] = None,
    ):
        require(request)
        operator(request)
        directory = archive()
        identifier = str(uuid4())
        folder = directory / identifier
        with LOCK:
            directory.mkdir(parents=True, exist_ok=True)
            if sum(1 for path in directory.iterdir() if path.is_dir()) >= MAX_RECORDINGS:
                raise HTTPException(409, "recordings_quota")
            if segment and not series:
                raise HTTPException(422, "series_required")
            reserved = sum(
                (d / "original").stat().st_size
                if (d / "media.json").exists() and (d / "original").exists()
                else MAX_MEDIA_BYTES
                for d in directory.iterdir()
                if d.is_dir()
            )
            if (
                reserved + MAX_MEDIA_BYTES > TOTAL_BYTES
                or shutil.disk_usage(directory).free < 2 * MAX_MEDIA_BYTES
            ):
                raise HTTPException(507, "media_capacity")
            folder.mkdir()
        digest, size = sha256(), 0
        head = bytearray()
        try:
            async with await anyio.open_file(folder / "original", "xb") as output:
                async for chunk in request.stream():
                    if size + len(chunk) > MAX_MEDIA_BYTES:
                        raise HTTPException(413, "recording_too_large")
                    if len(head) < 16:
                        head.extend(chunk[: 16 - len(head)])
                    size += len(chunk)
                    digest.update(chunk)
                    await output.write(chunk)
            magic = (
                head.startswith(b"\x1a\x45\xdf\xa3") if format == "webm" else head[4:8] == b"ftyp"
            )
            if not magic:
                raise HTTPException(422, "recording_format_mismatch")
            item = {
                "id": identifier,
                "series": str(series) if series else None,
                "segment": segment,
                "frame_rate": frame_rate,
                "bytes": size,
                "interrupted": interrupted,
                "original_start_s": original_start_s,
                "original_end_s": original_start_s + duration_s
                if original_start_s is not None
                else None,
                "source": source,
                "experiment": experiment,
                "device": device,
                "format": format,
                "width": width,
                "height": height,
                "start_s": 0,
                "end_s": duration_s,
                "basis": "presentation",
                "sha256": digest.hexdigest(),
                "metadata_provenance": "operator_declared",
                "availability": "available",
                "scope": "REPLAY",
            }
            (folder / "media.pending").write_text(json.dumps(item, ensure_ascii=False))
            with LOCK:
                if series:
                    for path in directory.glob("*/media.json"):
                        other = json.loads(path.read_bytes())
                        if other.get("series") == str(series) and (
                            other["segment"] == segment
                            or any(item[k] != other[k] for k in ("device", "source", "experiment"))
                        ):
                            raise HTTPException(409, "media_segment_conflict")
                (folder / "media.pending").replace(folder / "media.json")
        finally:
            if not (folder / "media.json").is_file():
                shutil.rmtree(folder)
        return item

    return router
