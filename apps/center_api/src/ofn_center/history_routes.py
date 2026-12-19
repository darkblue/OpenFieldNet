"""Authenticated historical browsing, streaming export and explicit storage administration."""

import asyncio
import csv
import hashlib
import hmac
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from ofn_edge import history_bundle as bundle
from ofn_edge.history_lifecycle import lease
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .edge_history import records
from .history_catalogue import (
    DIGEST,
    HistoryStore,
    actions,
    archive_where,
    archives,
    cutoffs,
    records_from_index,
)
from .telemetry_observation import utc_key

KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
FIELD = re.compile(r"[A-Za-z0-9_.-]{1,64}")
Identity = Annotated[str | None, Query(pattern=KEY.pattern)]
Protocol = Literal["gnss", "crsf", "mavlink"]
Kind = Literal["archives", "protocol_observation"]


class Cleanup(BaseModel):
    kind: Kind
    before: AwareDatetime
    approve: bool = False


def configuration():
    raw = os.getenv("OFN_HISTORY_DIR")
    if raw and not Path(raw).is_absolute():
        raise ValueError("OFN_HISTORY_DIR must be absolute")
    policy = json.loads(os.getenv("OFN_HISTORY_POLICY") or "{}")
    limits = {
        "archives_days": (0, 36500),
        "protocol_observation_days": (0, 36500),
        "max_archive_mib": (512, 10_000_000),
        "interval_s": (30, 86400),
    }
    if not isinstance(policy, dict) or policy.keys() - limits.keys():
        raise ValueError("invalid center history policy")
    for name, value in policy.items():
        low, high = limits[name]
        if type(value) is not int or not low <= value <= high:
            raise ValueError("invalid center history policy value")
    if policy.get("archives_days") and not raw:
        raise ValueError("center raw retention needs OFN_HISTORY_DIR")
    return Path(raw) if raw else None, policy


def export_fields(value: str | None):
    names = value.split(",") if value else []
    if (
        len(names) > 30
        or len(set(names)) != len(names)
        or any(not FIELD.fullmatch(k) for k in names)
    ):
        raise HTTPException(422, "invalid_export_fields")
    return names


def csv_value(value):
    if isinstance(value, (dict, list)):
        value = bundle.encode(value).decode() if isinstance(value, dict) else json.dumps(value)
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


def encoded_export(rows, format, fields, provenance):
    if format == "json":
        yield b'{"metadata":' + bundle.encode(provenance) + b',"observations":['
        delim = b""
        for row in rows:
            selected = {key: row.get(key) for key in fields} if fields else row
            yield delim + bundle.encode(selected)
            delim = b","
        yield b"]}\n"
        return
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    columns = fields or ["record"]
    writer.writerow(["scope", "integrity", "time_basis", "software", *columns])
    yield buffer.getvalue()
    for row in rows:
        buffer.seek(0)
        buffer.truncate()
        writer.writerow(
            [
                provenance["scope"],
                provenance["integrity"],
                provenance["time_basis"],
                csv_value(provenance.get("software")),
                *(csv_value(row.get(k) if fields else row) for k in columns),
            ]
        )
        yield buffer.getvalue()


@contextmanager
def selected(store, digest):
    folder = store.folder(digest)
    with lease(folder):
        meta = store.entry(digest)
        yield folder, meta


def sample_query(node, protocol, session, topic, start, end):
    query = select(records).where(records.c.record_kind == "protocol_observation")
    for column, value in (
        (records.c.node_id, node),
        (records.c.protocol, protocol),
        (records.c.collector_session, session),
        (records.c.message_type, topic),
    ):
        if value:
            query = query.where(column == value)
    if start:
        query = query.where(records.c.observed_at >= utc_key(start))
    if end:
        query = query.where(records.c.observed_at <= utc_key(end))
    return query


def routes(require):
    router = APIRouter(prefix="/api/v1/data-center")
    upload_lock = asyncio.Lock()

    def store(request) -> HistoryStore:
        require(request)
        return request.app.state.history_store

    def admin(request) -> HistoryStore:
        require(request)
        secret = os.getenv("OFN_HISTORY_ADMIN_TOKEN", "")
        credential = request.headers.get("Authorization", "")
        if len(secret) < 24 or not hmac.compare_digest(
            credential.encode(), ("Bearer " + secret).encode()
        ):
            raise HTTPException(403, "history_administrator_required")
        return request.app.state.history_store

    def range_check(start, end):
        if start and end and start > end:
            raise HTTPException(422, "invalid_time_range")

    @router.get("/catalogue")
    def catalogue(
        request: Request,
        node: Identity = None,
        device: Identity = None,
        protocol: Protocol | None = None,
        session: Identity = None,
        experiment: Identity = None,
        tag: Identity = None,
        state: Literal["ARCHIVED_VERIFIED", "EXPIRED"] | None = None,
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        before: AwareDatetime | None = None,
        digest: Annotated[str | None, Query(pattern=DIGEST.pattern)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ):
        service = store(request)
        range_check(start, end)
        if bool(before) != bool(digest):
            raise HTTPException(422, "incomplete_cursor")
        anchor = (utc_key(before), digest) if before and digest else None
        return service.entries(
            archive_where(node, device, protocol, session, experiment, tag, state, start, end),
            anchor,
            limit,
        )

    @router.get("/sample-sessions")
    def sample_sessions(
        request: Request,
        protocol: Protocol | None = None,
        node: Identity = None,
        session: Identity = None,
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    ):
        service = store(request)
        range_check(start, end)
        base = sample_query(node, protocol, session, None, start, end).subquery()
        grouped = select(
            base.c.node_id,
            base.c.protocol,
            base.c.collector_session,
            func.count().label("samples"),
            func.min(base.c.observed_at).label("start"),
            func.max(base.c.observed_at).label("end"),
        ).group_by(base.c.node_id, base.c.protocol, base.c.collector_session)
        with service.engine.connect() as db:
            page = [
                dict(row)
                for row in db.execute(
                    grouped.order_by(
                        func.max(base.c.observed_at).desc(),
                        base.c.node_id,
                        base.c.protocol,
                        base.c.collector_session,
                    )
                    .offset(offset)
                    .limit(101)
                ).mappings()
            ]
            cutoff = db.scalar(
                select(cutoffs.c.before).where(cutoffs.c.kind == "protocol_observation")
            )
        return {
            "entries": page[:100],
            "next_offset": offset + 100 if len(page) > 100 else None,
            "scope": "CENTER_SAMPLES",
            "archive_state": "PARTIAL_ARCHIVE",
            "retained_after": cutoff,
        }

    @router.post("/import")
    async def import_archive(request: Request, experiment: Identity = None, tag: Identity = None):
        service = admin(request)
        if service.root is None:
            raise HTTPException(404, "archive_disabled")
        digest = request.headers.get("X-Content-SHA256", "")
        if not DIGEST.fullmatch(digest):
            raise HTTPException(422, "sha256_required")
        if upload_lock.locked():
            raise HTTPException(429, "archive_import_busy")
        async with upload_lock:
            declared = request.headers.get("Content-Length", "")
            size = int(declared) if declared.isdecimal() and len(declared) <= 10 else 0
            if size > bundle.MAX_BYTES:
                raise HTTPException(413, "archive_upload_limit")
            if shutil.disk_usage(service.root).free < 2 * size + 64 * 1024**2:
                raise HTTPException(507, "insufficient_archive_space")
            stage = Path(tempfile.mkdtemp(prefix=".upload-", dir=service.root))
            written = 0
            observed = hashlib.sha256()
            try:
                with (stage / "capture.zip").open("xb") as dest:
                    async with asyncio.timeout(180):
                        async for block in request.stream():
                            written += len(block)
                            if written > bundle.MAX_BYTES:
                                raise HTTPException(413, "archive_upload_limit")
                            observed.update(block)
                            await run_in_threadpool(dest.write, block)
                if observed.hexdigest() != digest:
                    raise HTTPException(422, "archive_upload_checksum")
                return await run_in_threadpool(service.register, stage, digest, experiment, tag)
            except TimeoutError as exc:
                raise HTTPException(408, "archive_upload_timeout") from exc
            except IntegrityError as exc:
                raise HTTPException(409, "archive_session_conflict") from exc
            except (
                ValueError,
                KeyError,
                TypeError,
                OverflowError,
                sqlite3.Error,
                zipfile.BadZipFile,
                OSError,
            ) as exc:
                raise HTTPException(422, "archive_verification_failed") from exc
            finally:
                if stage.exists():
                    await run_in_threadpool(shutil.rmtree, stage)

    @router.get("/archives/{digest}/rows")
    def frame_page(
        request: Request,
        digest: str,
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        topic: Identity = None,
        after: Annotated[int, Query(ge=-1)] = -1,
        limit: Annotated[int, Query(ge=1, le=500)] = 200,
    ):
        service = store(request)
        range_check(start, end)
        try:
            with selected(service, digest) as (folder, data):
                rows = list(
                    records_from_index(
                        folder, after=after, limit=limit + 1, start=start, end=end, topic=topic
                    )
                )
                return {
                    "rows": rows[:limit],
                    "next_after": rows[limit - 1]["sequence_number"] if len(rows) > limit else None,
                    "scope": "FULL_SEALED_SESSION",
                    "session": data["manifest"]["session"],
                }
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(404, "archive_missing_or_expired") from exc

    @router.get("/archives/{digest}/raw")
    def raw_frame(
        request: Request,
        digest: str,
        segment: Annotated[str, Query(pattern=r"^segment-[0-9]{7,12}$")],
        offset: Annotated[int, Query(ge=0)],
        length: Annotated[int, Query(ge=1, le=16384)],
    ):
        service = store(request)
        try:
            with (
                selected(service, digest) as (folder, data),
                zipfile.ZipFile(folder / "capture.zip") as archive,
            ):
                manifest = data["manifest"]
                name = next(
                    name
                    for name in manifest["members"]
                    if name.rsplit(".", 1)[0] == "session/" + segment
                    and name.endswith((".ubx", ".crsf", ".mavlink"))
                )
                if offset + length > manifest["members"][name]["bytes"]:
                    raise HTTPException(416, "raw_frame_outside_segment")
                with archive.open(name) as stream:
                    stream.seek(offset)
                    return {"hex": stream.read(length).hex(" "), "integrity": "ARCHIVED_VERIFIED"}
        except (OSError, StopIteration, zipfile.BadZipFile) as exc:
            raise HTTPException(404, "archive_segment_missing") from exc

    @router.get("/archives/{digest}/export")
    def full_export(
        request: Request,
        digest: str,
        format: Literal["json", "csv", "zip", "raw", "raw-gzip"] = "json",
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        topic: Identity = None,
        fields: Annotated[str | None, Query(max_length=1300)] = None,
    ):
        service = store(request)
        range_check(start, end)
        names = export_fields(fields)
        try:
            data = service.entry(digest)
        except OSError as exc:
            raise HTTPException(404, "archive_missing_or_expired") from exc
        binary = format in ("zip", "raw", "raw-gzip")
        if binary and any((start, end, topic, fields)):
            raise HTTPException(422, "binary_export_requires_full_session")

        def stream():
            import zlib

            with selected(service, digest) as (folder, meta):
                if format == "zip":
                    with (folder / "capture.zip").open("rb") as zipped:
                        yield from iter(lambda: zipped.read(128 * 1024), b"")
                elif format in ("raw", "raw-gzip"):
                    compressor = (
                        zlib.compressobj(level=1, wbits=31) if format == "raw-gzip" else None
                    )
                    with zipfile.ZipFile(folder / "capture.zip") as source:
                        for name in sorted(meta["manifest"]["members"]):
                            if name.endswith((".ubx", ".crsf", ".mavlink")):
                                with source.open(name) as raw:
                                    for block in iter(lambda: raw.read(128 * 1024), b""):
                                        yield compressor.compress(block) if compressor else block
                    if compressor:
                        yield compressor.flush()
                else:
                    entry = meta["manifest"]["session"]
                    yield from encoded_export(
                        records_from_index(folder, start=start, end=end, topic=topic),
                        format,
                        names,
                        entry | {"scope": "FULL_SEALED_SESSION", "software": entry.get("version")},
                    )

        ext = {"raw": "bin", "raw-gzip": "bin.gz"}.get(format, format)
        types = {
            "csv": "text/csv",
            "json": "application/json",
            "zip": "application/zip",
            "raw-gzip": "application/gzip",
        }
        headers = {
            "Content-Disposition": f'attachment; filename="{data["session"]}.{ext}"',
            "X-OFN-Archive": digest,
            "X-OFN-Scope": "FULL_SEALED_SESSION",
        }
        return StreamingResponse(
            stream(), media_type=types.get(format, "application/octet-stream"), headers=headers
        )

    @router.get("/samples/export")
    def sample_export(
        request: Request,
        format: Literal["csv", "json"] = "json",
        node: Identity = None,
        protocol: Protocol | None = None,
        session: Identity = None,
        topic: Identity = None,
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        fields: Annotated[str | None, Query(max_length=1300)] = None,
    ):
        service = store(request)
        range_check(start, end)
        names = export_fields(fields)
        query = sample_query(node, protocol, session, topic, start, end)

        def stream():
            with service.engine.connect() as db:
                events = (
                    db.execution_options(yield_per=256)
                    .execute(query.order_by(records.c.observed_at, records.c.id))
                    .mappings()
                )
                rows = (row["payload"] | row["payload"]["data"] for row in events)
                yield from encoded_export(
                    rows,
                    format,
                    names,
                    {
                        "scope": "CENTER_SAMPLES",
                        "integrity": "PARTIAL_ARCHIVE",
                        "software": None,
                        "time_basis": "HOST_UTC_RECORDED",
                    },
                )

        return StreamingResponse(
            stream(),
            media_type="text/csv" if format == "csv" else "application/json",
            headers={"Content-Disposition": f'attachment; filename="center-samples.{format}"'},
        )

    @router.get("/storage")
    def storage(request: Request):
        service = store(request)
        disk = shutil.disk_usage(service.root) if service.root else None
        with service.engine.connect() as db:
            states = {
                kind: {"count": count, "bytes": size}
                for kind, count, size in db.execute(
                    select(archives.c.state, func.count(), func.sum(archives.c.bytes)).group_by(
                        archives.c.state
                    )
                )
            }
            accepted = dict(db.execute(select(cutoffs.c.kind, cutoffs.c.before)).tuples().all())
        return {
            "root_enabled": bool(disk),
            "disk_free_bytes": disk.free if disk else None,
            "disk_total_bytes": disk.total if disk else None,
            "policy": service.policy,
            "states": states,
            "retained_after": accepted,
        }

    @router.get("/audit")
    def audit(request: Request):
        service = store(request)
        with service.engine.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    select(actions).order_by(actions.c.id.desc()).limit(100)
                ).mappings()
            ]

    @router.post("/cleanup")
    def cleanup(request: Request, selection: Cleanup):
        service = admin(request)
        before = utc_key(selection.before)
        if selection.before.timestamp() > time.time():
            raise HTTPException(422, "cleanup_cutoff_in_future")
        if selection.kind == "archives" and service.root is None:
            raise HTTPException(404, "archive_disabled")
        if selection.approve:
            return service.retire(selection.kind, before)
        return service.plan(selection.kind, before)

    return router
