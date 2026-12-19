"""Immutable upload registration, bounded archive indexes and center retention."""

import fcntl
import json
import os
import re
import shutil
import sqlite3
import zipfile
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ofn_edge import history_bundle as bundle
from ofn_edge.gnss_store import MIB, private_directory, sha, syncdir
from ofn_edge.history_lifecycle import lease
from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    Index,
    Integer,
    String,
    Table,
    delete,
    func,
    literal,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .op_tables import metadata
from .telemetry_observation import utc_key

DIGEST = re.compile(r"[a-f0-9]{64}")
DELETE_BATCH = 1000
INDEX_MAX = 512 * MIB
ARCHIVE_QUOTA = 8 * 1024 * MIB

archives = Table(
    "history_archives",
    metadata,
    Column("digest", String(64), primary_key=True),
    Column("node", String(63), nullable=False),
    Column("device", String(63), nullable=False),
    Column("protocol", String(12), nullable=False),
    Column("session", String(63), nullable=False),
    Column("experiment", String(64)),
    Column("tag", String(64)),
    Column("start", String(40), nullable=False),
    Column("end", String(40), nullable=False),
    Column("registered_at", String(40), nullable=False),
    Column("bytes", BigInteger, nullable=False),
    Column("state", String(24), nullable=False),
    Column("manifest", JSON, nullable=False),
)
Index(
    "ix_history_archives_session",
    archives.c.node,
    archives.c.protocol,
    archives.c.session,
    unique=True,
)
Index("ix_history_archives_end", archives.c.end, archives.c.digest)
cutoffs = Table(
    "history_cutoffs",
    metadata,
    Column("kind", String(24), primary_key=True),
    Column("before", String(40), nullable=False),
)
actions = Table(
    "history_actions",
    metadata,
    Column(
        "id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    ),
    Column("at", String(40), nullable=False),
    Column("operation", String(24), nullable=False),
    Column("data", JSON, nullable=False),
)


def key(value):
    return utc_key(bundle.parse_time(value))


def archive_where(node, device, protocol, session, experiment, tag, state, start, end):
    filters = []
    for column, value in (
        (archives.c.node, node),
        (archives.c.device, device),
        (archives.c.protocol, protocol),
        (archives.c.session, session),
        (archives.c.experiment, experiment),
        (archives.c.tag, tag),
        (archives.c.state, state),
    ):
        if value:
            filters.append(column == value)
    if start:
        filters.append(archives.c.end >= utc_key(start))
    if end:
        filters.append(archives.c.start <= utc_key(end))
    return filters


def archive_index(path: Path, original: Path, count: int):
    with closing(sqlite3.connect(path)) as conn, zipfile.ZipFile(original) as archive:
        conn.execute(f"PRAGMA max_page_count={INDEX_MAX // 4096}")
        conn.execute(
            "CREATE TABLE frames(seq INTEGER PRIMARY KEY, utc TEXT, topic TEXT NOT NULL, payload TEXT NOT NULL)"
        )

        def entries():
            seen = last = 0
            for row in bundle.rows(archive):
                seq = row.get("sequence_number")
                topic = row.get("topic") or row.get("message_type")
                if (
                    type(seq) is not int
                    or not 0 <= seq < 2**63
                    or (seen and seq <= last)
                    or not isinstance(topic, str)
                    or not 1 <= len(topic) <= 80
                ):
                    raise ValueError("invalid frame identity or ordering")
                last = seq
                seen += 1
                utc = key(row["host_utc"]) if row.get("host_utc") else None
                yield seq, utc, topic, bundle.encode(row).decode()
            if seen != count:
                raise ValueError("frame count differs from seal")

        with conn:
            conn.executemany("INSERT INTO frames VALUES(?,?,?,?)", entries())
            conn.execute("CREATE INDEX frames_utc ON frames(utc,seq)")
            conn.execute("CREATE INDEX frames_topic ON frames(topic,seq)")


class HistoryStore:
    def __init__(self, engine, root: Path | None, policy: dict):
        self.engine = engine
        self.root = root
        self.policy = policy
        self.insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
        if self.root:
            private_directory(self.root, create=True)

    def folder(self, digest: str) -> Path:
        if self.root is None or not DIGEST.fullmatch(digest):
            raise FileNotFoundError("archive unavailable")
        return self.root / digest

    @contextmanager
    def archive_mutation(self):
        if self.root is None:
            raise FileNotFoundError("archive unavailable")
        fd = os.open(self.root / ".catalogue.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def audit(self, connection, operation: str, **details):
        connection.execute(
            actions.insert().values(
                at=utc_key(datetime.now(UTC)),
                operation=operation,
                data=details,
            )
        )

    def register(self, stage: Path, digest: str, experiment: str | None, tag: str | None):
        with self.engine.connect() as db:
            previous = (
                db.execute(select(archives).where(archives.c.digest == digest))
                .mappings()
                .one_or_none()
            )
        if previous:
            if previous["state"] in ("EXPIRED", "DELETING"):
                raise ValueError("archive retired by retention")
            with lease(self.folder(digest)):
                if sha(self.folder(digest) / "capture.zip") != digest:
                    raise ValueError("registered archive missing or changed")
            return {"state": "ARCHIVED_VERIFIED", "digest": digest, "duplicate": True}
        wire = stage / "capture.zip"
        manifest = bundle.verify_bundle(wire)
        session = manifest["session"]
        start, end = key(session["started_at"]), key(session["ended_at"])
        with self.engine.connect() as db:
            cutoff = db.scalar(select(cutoffs.c.before).where(cutoffs.c.kind == "archives"))
        if cutoff and end < cutoff:
            raise ValueError("archive is outside the center retention window")
        archive_index(stage / "index.db", wire, session["rows"])
        size = wire.stat().st_size + (stage / "index.db").stat().st_size
        for path in (wire, stage / "index.db"):
            with path.open("rb") as item:
                os.fsync(item.fileno())
        syncdir(stage)
        target = self.folder(digest)
        with self.archive_mutation(), self.engine.begin() as db:
            cutoff = db.scalar(select(cutoffs.c.before).where(cutoffs.c.kind == "archives"))
            if cutoff and end < cutoff:
                raise ValueError("archive is outside the center retention window")
            total = db.scalar(
                select(func.coalesce(func.sum(archives.c.bytes), 0)).where(
                    archives.c.state.in_(("ARCHIVED_VERIFIED", "DELETING"))
                )
            )
            if total + size > self.policy.get("max_archive_mib", ARCHIVE_QUOTA // MIB) * MIB:
                raise ValueError("center archive quota exceeded")
            db.execute(
                archives.insert().values(
                    digest=digest,
                    node=session["node_id"],
                    device=session["device_id"],
                    protocol=session["protocol"],
                    session=session["session_id"],
                    experiment=experiment,
                    tag=tag,
                    start=start,
                    end=end,
                    registered_at=utc_key(datetime.now(UTC)),
                    bytes=size,
                    state="ARCHIVED_VERIFIED",
                    manifest=manifest,
                )
            )
            if target.is_dir():
                # The directory rename may outlive an interrupted SQL transaction.
                if sha(target / "capture.zip") != digest or sha(target / "index.db") != sha(
                    stage / "index.db"
                ):
                    raise ValueError("unregistered archive differs from upload")
            else:
                stage.rename(target)
                syncdir(target.parent)
            self.audit(db, "IMPORT", digest=digest, bytes=size, node=session["node_id"])
        return {"state": "ARCHIVED_VERIFIED", "digest": digest, "duplicate": False}

    def entries(self, filters: list, cursor: tuple[str, str] | None, limit: int) -> dict:
        count_query = select(
            func.count(),
            func.coalesce(func.sum(archives.c.bytes), 0),
            func.min(archives.c.start),
            func.max(archives.c.end),
        ).where(*filters)
        query = select(archives).where(*filters)
        if cursor:
            end, digest = cursor
            query = query.where(
                (archives.c.end < end) | ((archives.c.end == end) & (archives.c.digest < digest))
            )
        with self.engine.connect() as db:
            count, size, earliest, latest = db.execute(count_query).one()
            page = [
                dict(row)
                for row in db.execute(
                    query.order_by(archives.c.end.desc(), archives.c.digest.desc()).limit(limit + 1)
                ).mappings()
            ]
        next_cursor = (
            [page[limit - 1]["end"], page[limit - 1]["digest"]] if len(page) > limit else None
        )
        for entry in page:
            entry["metadata"] = entry.pop("manifest")["session"]
            entry["availability"] = entry["state"]
            if entry["state"] == "ARCHIVED_VERIFIED":
                try:
                    folder = self.folder(entry["digest"])
                    if (
                        not (folder / "capture.zip").is_file()
                        or not (folder / "index.db").is_file()
                    ):
                        entry["availability"] = "MISSING"
                except FileNotFoundError:
                    entry["availability"] = "UNKNOWN"
        return {
            "entries": page[:limit],
            "next": next_cursor,
            "count": count,
            "bytes": size,
            "earliest": earliest,
            "latest": latest,
            "scope": "CENTER_SEALED_SESSIONS",
        }

    def entry(self, digest: str):
        with self.engine.connect() as db:
            row = (
                db.execute(select(archives).where(archives.c.digest == digest))
                .mappings()
                .one_or_none()
            )
        if row is None or row["state"] != "ARCHIVED_VERIFIED":
            raise FileNotFoundError("archive missing or expired")
        return row

    def plan(self, kind, before):
        if kind == "archives":
            query = select(func.count(), func.coalesce(func.sum(archives.c.bytes), 0)).where(
                archives.c.state == "ARCHIVED_VERIFIED",
                archives.c.end < before,
                archives.c.tag.is_(None),
            )
        else:
            from .edge_history import records

            query = select(func.count(), literal(0)).where(
                records.c.record_kind == kind,
                records.c.observed_at < before,
            )
        with self.engine.connect() as db:
            count, size = db.execute(query).one()
        return {"kind": kind, "before": before, "candidates": count, "archive_bytes": size}

    def retire(self, kind, before):
        with self.archive_mutation() if kind == "archives" else nullcontext():
            return self._retire(kind, before)

    def _retire(self, kind, before):
        with self.engine.begin() as db:
            statement = self.insert(cutoffs).values(kind=kind, before=before)
            db.execute(
                statement.on_conflict_do_update(
                    index_elements=[cutoffs.c.kind],
                    set_={"before": before},
                    where=cutoffs.c.before < before,
                )
            )
            before = db.scalar(select(cutoffs.c.before).where(cutoffs.c.kind == kind))
            if kind != "archives":
                from .edge_history import records

                old = (
                    select(records.c.id)
                    .where(
                        records.c.record_kind == kind,
                        records.c.observed_at < before,
                    )
                    .order_by(records.c.observed_at, records.c.id)
                    .limit(DELETE_BATCH)
                )
                removed = db.execute(delete(records).where(records.c.id.in_(old))).rowcount
                if removed:
                    self.audit(db, "EXPIRE", kind=kind, before=before, count=removed)
                return {"kind": kind, "before": before, "removed": removed}
            candidates = list(
                db.execute(
                    select(archives.c.digest, archives.c.state)
                    .where(
                        (archives.c.state == "DELETING")
                        | (
                            (archives.c.state == "ARCHIVED_VERIFIED")
                            & (archives.c.end < before)
                            & archives.c.tag.is_(None)
                        )
                    )
                    .order_by(archives.c.end)
                    .limit(4)
                )
            )
        removed = 0
        for digest, state in candidates:
            folder = self.folder(digest)
            try:
                if state == "DELETING" and not folder.exists():
                    self.complete_retire(digest)
                else:
                    with lease(folder, exclusive=True):
                        with self.engine.begin() as db:
                            db.execute(
                                update(archives)
                                .where(archives.c.digest == digest)
                                .values(state="DELETING")
                            )
                        shutil.rmtree(folder)
                        syncdir(folder.parent)
                        self.complete_retire(digest)
                removed += 1
            except (BlockingIOError, FileNotFoundError):
                continue
        return {"kind": kind, "before": before, "removed": removed}

    def complete_retire(self, digest: str):
        with self.engine.begin() as db:
            db.execute(
                update(archives).where(archives.c.digest == digest).values(state="EXPIRED", bytes=0)
            )
            self.audit(db, "EXPIRE", kind="archives", digest=digest)

    def automatic(self):
        for kind in ("protocol_observation", "archives"):
            if days := self.policy.get(kind + "_days", 0):
                self.retire(kind, utc_key(datetime.now(UTC) - timedelta(days=days)))
            else:
                # Finish bounded batches from an already authorized manual cutoff.
                with self.engine.connect() as db:
                    before = db.scalar(select(cutoffs.c.before).where(cutoffs.c.kind == kind))
                if before:
                    self.retire(kind, before)


def records_from_index(folder: Path, *, after=-1, limit=None, start=None, end=None, topic=None):
    predicates = ["seq > ?"]
    values: list[str | int] = [after]
    for column, op, value in (
        ("utc", ">=", utc_key(start) if start else None),
        ("utc", "<=", utc_key(end) if end else None),
        ("topic", "=", topic),
    ):
        if value is not None:
            predicates.append(f"{column} {op} ?")
            values.append(value)
    query = "SELECT payload FROM frames WHERE " + " AND ".join(predicates) + " ORDER BY seq"
    if limit is not None:
        query += " LIMIT ?"
        values.append(limit)
    with closing(sqlite3.connect((folder / "index.db").as_uri() + "?mode=ro", uri=True)) as db:
        for (payload,) in db.execute(query, values):
            yield json.loads(payload)
