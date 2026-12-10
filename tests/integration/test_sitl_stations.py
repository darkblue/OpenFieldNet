from datetime import UTC, datetime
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
