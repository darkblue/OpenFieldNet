from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ofn_center.risk_events import history as risk_history
from ofn_center.store import Store, metadata
from ofn_simulator.__main__ import sample
from sqlalchemy.exc import SQLAlchemyError

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def test_batch_preserves_history_projection_and_risk_order(tmp_path):
    serial = Store(f"sqlite:///{tmp_path / 'serial.db'}")
    batch = Store(f"sqlite:///{tmp_path / 'batch.db'}")
    for store in (serial, batch):
        metadata.create_all(store.engine)
    a, b, next_session = uuid4(), uuid4(), uuid4()
    first = sample(0, 0, 1, a, NOW)
    second = sample(1, 0, 1, b, NOW)
    alarm = sample(0, 2, 1, a, NOW + timedelta(seconds=2)).model_copy(
        update={"position_valid": False, "position": None}
    )
    old = sample(0, 1, 1, a, NOW + timedelta(seconds=1))
    reboot = sample(0, 0, 2, next_session, NOW + timedelta(seconds=4))
    stale = sample(0, 3, 1, a, NOW + timedelta(seconds=3))
    arrivals = [
        (row, NOW + timedelta(seconds=4, milliseconds=i))
        for i, row in enumerate(
            [
                first,
                second,
                alarm,
                second,
                old,
                second.model_copy(update={"device_id": "sim-03"}),
                reboot,
                stale,
            ]
        )
    ]
    expected = [serial.save(*row) for row in arrivals]
    assert expected == [True, True, True, False, True, False, True, True]
    assert batch.save_many(arrivals) == expected
    assert batch.snapshot(include_previous=True) == serial.snapshot(include_previous=True)
    assert batch.history() == serial.history()
    assert risk_history(batch, None) == risk_history(serial, None)
    assert {row["sequence"] for row in batch.snapshot()} == {0}


def test_failed_write_rolls_back_whole_batch(tmp_path, monkeypatch):
    store = Store(f"sqlite:///{tmp_path / 'rollback.db'}")
    metadata.create_all(store.engine)

    def fail(*args):
        raise SQLAlchemyError("fixture write failure")

    monkeypatch.setattr(store, "_record_risks", fail)
    with pytest.raises(SQLAlchemyError):
        store.save_many(
            [(sample(0, 0, 1, uuid4(), NOW), NOW), (sample(1, 0, 1, uuid4(), NOW), NOW)]
        )
    assert store.snapshot() == [] and store.history() == []
