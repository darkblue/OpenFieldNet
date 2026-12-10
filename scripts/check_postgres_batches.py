"""Exercise batched projections on PostgreSQL with connection-local tables."""

import json
import os
import platform
import resource
from datetime import UTC, datetime, timedelta
from time import perf_counter, sleep
from uuid import uuid4

from ofn_center.edge_history import EdgeArchive, records
from ofn_center.risk_events import history as risk_history
from ofn_center.store import Store, metadata
from ofn_edge.history import topic
from ofn_simulator.__main__ import sample
from ofn_transport import Frame, MockTransport
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateIndex, CreateTable


def test_store() -> None:
    url = os.environ["DATABASE_URL"]
    store = Store(url)
    assert store.engine.dialect.name == "postgresql"
    store.engine.dispose()
    store.engine = create_engine(url, poolclass=StaticPool)
    try:
        with store.engine.begin() as db:
            # Restrict unqualified SQL references to this connection's temporary tables.
            db.exec_driver_sql("SET search_path TO pg_temp")
            for table in metadata.sorted_tables:
                ddl = str(CreateTable(table).compile(dialect=db.dialect))
                db.exec_driver_sql(ddl.replace("CREATE TABLE", "CREATE TEMPORARY TABLE", 1))
                for index in table.indexes:
                    db.execute(CreateIndex(index))

        ids = [f"sim-{1000 + index}" for index in range(100)]
        sessions = {device: uuid4() for device in ids}
        epoch = datetime(2026, 1, 1, tzinfo=UTC)
        prepared = []
        for seq in (0, 2, 1, 3):
            for device in ids:
                event = sample(0, seq, 1, sessions[device], epoch + timedelta(seconds=seq))
                prepared.append(
                    (event.model_copy(update={"device_id": device}), epoch + timedelta(seconds=4))
                )

        started = perf_counter()
        first = []
        for offset in range(0, len(prepared), 32):
            first.extend(store.save_many(prepared[offset : offset + 32]))
        elapsed = perf_counter() - started
        assert all(first) and len(first) == 400
        assert not any(store.save_many(prepared[:32]))
        projected = store.snapshot(include_previous=True)
        assert len(projected) == 100
        assert all(row["sequence"] == 3 and row["previous"]["sequence"] == 2 for row in projected)
        risk = risk_history(store, ids[0])
        assert risk and all(row["message_id"] != str(prepared[200][0].message_id) for row in risk)
        print(
            f"PostgreSQL temporary tables: {len(first)} unique events, {len(projected)} latest rows, {elapsed:.3f} s batch writes",
            flush=True,
        )
    finally:
        store.engine.dispose()


def snapshot_archive(engine, node: str) -> dict:
    with engine.connect() as db:
        count = db.scalar(
            select(func.count()).select_from(records).where(records.c.node_id == node)
        )
        size = db.scalar(text("SELECT pg_total_relation_size('edge_history')"))
        server = db.scalar(text("SHOW server_version"))
    return {"records": count, "archive_relation_bytes": size, "postgres_version": server}


def archive_trial() -> None:
    # Only the dedicated, throwaway PostgreSQL service in the reliability job uses this path.
    engine = create_engine(
        os.environ["DATABASE_URL"],
        pool_pre_ping=True,
        connect_args={"options": "-c statement_timeout=800"},
    )
    stage = os.environ.get("OFN_POSTGRES_TRIAL", "load")
    node = "phase07-postgres-lab"
    if stage == "reopen":
        limit = perf_counter() + 15
        while True:
            try:
                data = snapshot_archive(engine, node)
                break
            except DBAPIError:
                if perf_counter() >= limit:
                    raise
                sleep(0.25)
        assert data["records"] == 1025
        print(json.dumps({"stage": stage, "post_restart": data}))
        return

    records.create(engine)
    sizes_before = snapshot_archive(engine, node)
    source = MockTransport()
    source.start([], lambda frame: None, lambda ready: None)
    archive = EdgeArchive(engine, source)
    archive.start()
    began = perf_counter()
    session = str(uuid4())
    now = datetime.now(UTC)
    frames = [
        Frame(
            topic(node, "record"),
            json.dumps(
                {
                    "id": str(uuid4()),
                    "node_id": node,
                    "session_id": session,
                    "source": "MOCK",
                    "kind": "observation",
                    "at": now.isoformat(),
                    "data": {"index": index, "sensor": "synthetic", "evidence": "x" * 512},
                }
            ).encode(),
            now,
        )
        for index in range(1025)
    ]
    high_water = 0

    def wait_ack(count: int) -> None:
        limit = perf_counter() + 10
        while len(source.sent) < count and perf_counter() < limit:
            sleep(0.01)
        assert len(source.sent) == count

    try:
        for offset in range(0, 1024, 32):
            for frame in frames[offset : offset + 32]:
                archive.offer(frame)
                high_water = max(high_water, archive.inbox.qsize())
            wait_ack(offset + 32)
        unique_write_s = perf_counter() - began
        for frame in frames[:32]:
            archive.offer(frame)
        wait_ack(1056)
        # Terminate only the test transaction's backend. Its uncommitted row must roll back.
        key = json.loads(frames[-1].payload)["id"]
        with engine.connect() as victim, engine.connect() as supervisor:
            pid = victim.scalar(text("SELECT pg_backend_pid()"))
            victim.execute(
                records.insert().values(
                    id=key,
                    node_id=node,
                    observed_at=now.isoformat(),
                    payload={"uncommitted": True},
                )
            )
            assert supervisor.scalar(text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": pid})
            try:
                victim.commit()
            except DBAPIError:
                victim.rollback()
            else:
                raise AssertionError("Killed transaction unexpectedly committed")
        assert snapshot_archive(engine, node)["records"] == 1024
        with engine.begin() as locked:
            locked.execute(text("LOCK TABLE edge_history IN ACCESS EXCLUSIVE MODE"))
            archive.offer(frames[-1])
            until = perf_counter() + 3
            while not archive.inbox.empty() and perf_counter() < until:
                sleep(0.01)
            sleep(1)
            assert len(source.sent) == 1056
        archive.offer(frames[-1])
        wait_ack(1057)
    finally:
        archive.stop()
    sizes_after = snapshot_archive(engine, node)
    assert sizes_after["records"] == 1025
    print(
        json.dumps(
            {
                "stage": stage,
                "source": "MOCK",
                "architecture": platform.machine(),
                "duration_s": round(perf_counter() - began, 3),
                "unique_write_s": round(unique_write_s, 3),
                "attempts_before_fault": 1056,
                "confirmed_after_recovery": len(source.sent),
                "duplicates": 32,
                "before": sizes_before,
                "after": sizes_after,
                "synthetic_commits_per_s": round(1024 / unique_write_s, 1),
                "queue_capacity": 128,
                "queue_depth_high_water_observed": high_water,
                "peak_process_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
                "no_ack_during_failure": True,
                "retry_confirmed": True,
                "uncommitted_rollback": True,
            }
        )
    )


if __name__ == "__main__":
    if os.environ.get("OFN_POSTGRES_TRIAL"):
        archive_trial()
    else:
        test_store()
