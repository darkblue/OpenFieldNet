"""Exercise batched projections on PostgreSQL with connection-local tables."""

import os
from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import uuid4

from ofn_center.risk_events import history as risk_history
from ofn_center.store import Store, metadata
from ofn_simulator.__main__ import sample
from sqlalchemy import create_engine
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


if __name__ == "__main__":
    test_store()
