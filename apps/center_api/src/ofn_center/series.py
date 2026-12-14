"""Read-only, bounded queries on the existing GroundRun archive."""

import json
import shutil
import tempfile
import zipfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from .flight_replay import row, track
from .ground import EXPORT_SLOT, connect, read
from .ground_analysis import GROUPS
from .ground_export import encoded, export_files, table

METRICS = {m for fields in GROUPS.values() for m in fields}
MAX_OUTPUT = 512 * 1024**2


def index(db, key: UUID):
    parts: list[dict] = []
    condition = None
    gaps = []
    for payload, session, part, first, last, size, digest in db.execute(
        "SELECT r.meta,d.session,d.part,d.first,d.last,d.bytes,r.digest FROM derived d JOIN runs r ON r.id=d.session WHERE d.series=? ORDER BY d.part",
        (str(key),),
    ):
        meta = json.loads(payload)
        identity = {k: v for k, v in meta.items() if k not in {"session", "part", "videos"}}
        if not all(meta.get(k) for k in ("log_sha256", "config_sha256", "converter", "topic")) or (
            meta["basis"] in {"monotonic", "flight_boot"} and not meta.get("boot_session")
        ):
            raise HTTPException(409, "missing_series_provenance")
        if condition is None:
            condition = identity
        if identity != condition or (
            parts and (first < parts[-1]["end"] or part <= parts[-1]["part"])
        ):
            raise HTTPException(409, "incompatible_series")
        if parts and (part != parts[-1]["part"] + 1 or first - parts[-1]["end"] > meta["gap_s"]):
            gaps.append([parts[-1]["end"], first])
        parts.append(
            {
                "session": session,
                "part": part,
                "start": first,
                "end": last,
                "bytes": size,
                "sha256": digest,
            }
        )
    if not parts or not condition:
        raise HTTPException(404, "unknown_series")
    total = condition.get("part_count")
    missing = sorted(set(range(total or parts[-1]["part"] + 1)) - {p["part"] for p in parts})
    return {
        "mode": "REPLAY",
        "parts": parts,
        "meta": condition,
        "missing": missing,
        "gaps": gaps,
        "extent_known": total is not None,
    }


def timeline(root: Path, key: UUID):
    with closing(connect(root)) as db:
        info = index(db, key)
    m = info["meta"]
    if m["basis"] == "unknown":
        raise HTTPException(422, "untimed_series")
    marks = [
        row("volume", {"session": p["session"], "part": p["part"]}, at)
        for p in info["parts"]
        for at in (p["start"], p["end"])
    ]
    return track(
        "series-" + str(key), "ground", m["hardware"], m["basis"], m["kind"], marks, local=True
    ) | {"series": info, "time_limit_s": m["time_limit_s"]}


def query(db, key, start, end, metric, offset, limit):
    if metric not in METRICS or start > end:
        raise HTTPException(422, "invalid_metric_or_range")
    data = index(db, key)
    # Indexed range per volume. Count every source observation once.
    args = (str(key), start, end)
    clause = " FROM derived d JOIN samples s ON d.session=s.session WHERE d.series=? AND s.t BETWEEN ? AND ?"
    count, n, avg, lo, hi = db.execute(
        "SELECT count(*),count(x),avg(x),min(x),max(x) FROM (SELECT CASE WHEN json_type(sample,?) IN ('integer','real') THEN json_extract(sample,?) END x"
        + clause
        + ")",
        ("$." + metric, "$." + metric, *args),
    ).fetchone()
    rows = db.execute(
        "SELECT d.part,s.session,s.idx,s.sample"
        + clause
        + " ORDER BY d.part,s.t,s.idx LIMIT ? OFFSET ?",
        (*args, limit, offset),
    )
    return data | {
        "metric": metric,
        "count": count,
        "valid": n,
        "mean": avg,
        "min": lo,
        "max": hi,
        "valid_ratio": n / count if count else None,
        "rows": [
            {"part": part, "session": session, "index": idx, "sample": json.loads(raw)}
            for part, session, idx, raw in rows
        ],
    }


def export(root: Path, key: UUID, start: float, end: float, metric: str | None):
    if start > end or metric and metric not in METRICS:
        raise HTTPException(422, "invalid_metric_or_range")
    with closing(connect(root)) as db:
        info = index(db, key)
    selected = [p for p in info["parts"] if p["end"] >= start and p["start"] <= end]
    if not selected:
        raise HTTPException(422, "empty_interval")
    tmp = tempfile.TemporaryFile(dir=root)  # noqa: SIM115
    try:
        checks = {}
        total = 0
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:

            def put(name, blob):
                nonlocal total
                total += len(blob)
                if total > MAX_OUTPUT:
                    raise HTTPException(413, "split_export_interval")
                if shutil.disk_usage(root).free < 64 * 1024**2 + len(blob):
                    raise HTTPException(507, "export_disk")
                checks[name] = sha256(blob).hexdigest()
                z.writestr(name, blob)

            exported = []
            for p in selected:
                try:
                    meta, analysis, digest, _ = read(root, UUID(p["session"]), start, end)
                except HTTPException as exc:
                    if exc.detail == "empty_interval":
                        continue
                    raise
                prefix = f"part-{p['part']:04d}/"
                files = export_files(meta, analysis, digest, "events.json" if metric else None)
                if metric:
                    files = {
                        k: v
                        for k, v in files.items()
                        if k
                        in {
                            "source-index.json",
                            "events.json",
                            "clock-evidence.json",
                            "time-anchors.json",
                            "experiment.json",
                            "export-metadata.json",
                        }
                    }
                    files["metric.csv"] = table(
                        [{"t": x["t"], metric: x.get(metric)} for x in analysis["points"]]
                    )
                for name, blob in files.items():
                    put(prefix + name, blob)
                exported.append(p["session"])
                del files, analysis
            if not exported:
                raise HTTPException(422, "empty_interval")
            put(
                "series.json",
                encoded(info | {"exported": exported, "range": [start, end], "metric": metric}),
            )
            put("SHA256SUMS", "".join(f"{v}  {k}\n" for k, v in checks.items()).encode())
        tmp.seek(0)
        return tmp
    except BaseException:
        tmp.close()
        raise


def routes(require, root):
    router = APIRouter()

    @router.get("/series/{key}/samples")
    def samples(
        request: Request,
        key: UUID,
        start: float = 0,
        end: float = 1e12,
        metric: str = "temperature_c",
        offset: Annotated[int, Query(ge=0, le=5120000)] = 0,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ):
        require(request)
        with closing(connect(root())) as db:
            db.execute("BEGIN")
            return query(db, key, start, end, metric, offset, limit)

    @router.get("/series/{key}/archive")
    def archive(
        request: Request, key: UUID, start: float = 0, end: float = 1e12, metric: str | None = None
    ):
        require(request)
        if not EXPORT_SLOT.acquire(blocking=False):
            raise HTTPException(429, "export_busy")
        try:
            tmp = export(root(), key, start, end, metric)
        except BaseException as exc:
            EXPORT_SLOT.release()
            if isinstance(exc, OSError):
                raise HTTPException(507, "export_disk") from exc
            raise
        size = tmp.seek(0, 2)
        tmp.seek(0)

        def release():
            tmp.close()
            EXPORT_SLOT.release()

        def chunks():
            try:
                while block := tmp.read(1024 * 256):
                    yield block
            finally:
                tmp.close()

        return StreamingResponse(
            chunks(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="series-{key}.zip"',
                "Content-Length": str(size),
            },
            background=BackgroundTask(release),
        )

    return router
