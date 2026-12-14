from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from ofn_center.sitl_stations import StationArchive
from ofn_center.store import Store, metadata
from ofn_mavlink.evidence import ReceptionRecord, StationMetadata, TelemetryEvent
from ofn_mavlink.frames import decode_frame
from ofn_mavlink.station import Journal
from pymavlink.dialects.v20 import common


def test_distinct_receptions_and_durable_retries(tmp_path):
    store = Store("sqlite:///" + str(tmp_path / "center.db"))
    metadata.create_all(store.engine)
    archive = StationArchive(store.engine, None)
    sender = common.MAVLink(None, srcSystem=1, srcComponent=1)
    raw = sender.heartbeat_encode(2, 3, 0, 0, 3).pack(sender)
    observed = datetime.now(UTC)
    event = TelemetryEvent.create(uuid4(), 0, decode_frame(raw), observed)
    assert (event.system_id, event.component_id) == (1, 1)
    metadata_a = StationMetadata(
        station_id="station-fixed-a", kind="fixed", position_enu_m=(0, 0, 0)
    )
    metadata_b = StationMetadata(
        station_id="station-fixed-b", kind="fixed", position_enu_m=(3, 0, 0)
    )
    session_a = uuid4()
    a = ReceptionRecord(
        station=metadata_a, station_session=session_a, event=event, observed_at=observed
    )
    b = ReceptionRecord(
        station=metadata_b, station_session=uuid4(), event=event, observed_at=observed
    )
    path = tmp_path / "station-a.db"
    journal = Journal(path)
    assert journal.store(a)
    journal.db.close()

    restarted = Journal(path)
    assert ReceptionRecord.model_validate_json(restarted.pending(10)[0][1]) == a
    for reception in (a, a, b):
        archive.persist(reception)
    restarted.confirm(a.record_id)
    assert not restarted.pending(10)
    restarted.db.close()
    report = archive.summary(10)
    assert report["unique_events"] == 1
    assert report["station_counts"] == {"station-fixed-a": 1, "station-fixed-b": 1}
    assert len(report["records"]) == 2
    assert report["mode"] == "REPLAY"
    conflicting = a.model_copy(update={"event": event.model_copy(update={"wire_sha256": "b" * 64})})
    with pytest.raises(ValueError):
        archive.persist(conflicting)


def test_recovered_receipt_outside_latest_page(tmp_path):
    store = Store("sqlite:///" + str(tmp_path / "backlog.db"))
    metadata.create_all(store.engine)
    archive = StationArchive(store.engine, None)
    sender = common.MAVLink(None, srcSystem=1, srcComponent=1)
    frame = decode_frame(sender.heartbeat_encode(2, 3, 0, 0, 3).pack(sender))
    station = StationMetadata(station_id="station-fixed-a", kind="fixed", position_enu_m=(0, 0, 0))
    boot, session = uuid4(), uuid4()
    cutoff = datetime(2026, 1, 1, tzinfo=UTC)
    # Deliver the historical receipt last, using a different offset for the same instant.
    for index in [*range(1, 101), 0]:
        observed = cutoff + timedelta(milliseconds=index)
        if not index:
            observed = observed.astimezone(timezone(timedelta(hours=8)))
        archive.persist(
            ReceptionRecord(
                station=station,
                station_session=session,
                observed_at=observed,
                event=TelemetryEvent.create(boot, index, frame, observed),
            )
        )
    assert all(
        datetime.fromisoformat(r["observed_at"]) > cutoff for r in archive.summary(100)["records"]
    )
    history = StationArchive(store.engine, None).summary(100, observed_through=cutoff)
    assert len(history["records"]) == 1
    assert history["records"][0]["observed_at"] == "2026-01-01T08:00:00+08:00"
    assert history["station_counts"] == {"station-fixed-a": 101}
    assert history["unique_events"] == 101
    assert not archive.summary(100, observed_through=cutoff - timedelta(seconds=1))["records"]
