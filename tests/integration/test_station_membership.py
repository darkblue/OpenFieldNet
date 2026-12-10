from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ofn_center.sitl_stations import StationArchive
from ofn_center.store import Store, metadata
from ofn_mavlink.membership import Presence, StationConfig
from ofn_mavlink.station import Journal

NAME = "station-lab-unit"


def test_restart_revocation_and_old_will(tmp_path):
    engine = Store("sqlite:///" + str(tmp_path / "topology.db")).engine
    metadata.create_all(engine)
    archive = StationArchive(engine, None)
    manager = archive.membership
    now = datetime.now(UTC)
    config = StationConfig(station_id=NAME, kind="vessel", position_enu_m=(1, 2, 3))
    first = Presence(
        station_id=NAME,
        station=config,
        session_id=uuid4(),
        incarnation=1,
        connection=1,
        sequence=1,
        event="heartbeat",
        at=now,
        observation="observed",
        storage="available",
        pending=3,
    )
    with pytest.raises(ValueError):
        manager.apply(first, now)
    manager.set_access(NAME, True, now)
    manager.apply(first, now)
    restarted = first.model_copy(update={"session_id": uuid4(), "incarnation": 2})
    manager.apply(restarted, now)
    stale = first.model_copy(update={"event": "will"})
    manager.apply(stale, now)

    def state(at, connected=True):
        return manager.summary(connected=connected, now=at, limit=100, before=None)["nodes"][0]

    assert state(now)["session_id"] == str(restarted.session_id)
    assert state(now)["dimensions"]["backhaul"]["state"] == "ONLINE"
    manager.apply(restarted.model_copy(update={"event": "will"}), now)
    manager.apply(restarted.model_copy(update={"sequence": 2}), now)
    assert state(now)["dimensions"]["process"]["state"] == "UNKNOWN"
    assert state(now)["position_status"] == "LAST_KNOWN"
    assert state(now, connected=False)["dimensions"]["backhaul"]["state"] == "UNKNOWN"
    reconnected = restarted.model_copy(update={"connection": 2, "sequence": 3})
    manager.apply(reconnected, now)
    assert state(now)["pending"] == 3
    assert state(now + timedelta(seconds=11))["position_status"] == "LAST_KNOWN"
    manager.expire(now + timedelta(seconds=11))
    manager.apply(reconnected.model_copy(update={"sequence": 4}), now + timedelta(seconds=12))
    assert state(now + timedelta(seconds=12))["position_status"] == "SYNTHETIC"
    manager.set_access(NAME, False, now)
    with pytest.raises(ValueError):
        manager.apply(reconnected, now)
    assert state(now)["dimensions"]["membership"]["state"] == "REVOKED"
    reopened = StationArchive(engine, None).membership
    page = reopened.summary(connected=True, now=now, limit=3, before=None)
    assert [event["event"] for event in page["events"]] == [
        "revoked",
        "reconnected",
        "lease_expired",
    ]
    older = reopened.summary(connected=True, now=now, limit=100, before=page["next_before"])
    assert {row["event"] for row in older["events"]} >= {
        "joined",
        "registered",
        "will",
        "restarted",
    }

    last_will = next(event["id"] for event in older["events"] if event["event"] == "will")
    replay = reopened.replay(last_will)
    assert replay["mode"] == "REPLAY"
    assert replay["nodes"][0]["dimensions"]["membership"]["state"] == "INACTIVE"
    assert replay["nodes"][0]["position_status"] == "LAST_KNOWN"
    assert (
        reopened.replay(page["events"][0]["id"])["nodes"][0]["dimensions"]["membership"]["state"]
        == "REVOKED"
    )
    assert reopened.replay(99999) is None


def test_station_incarnation_persists(tmp_path):
    path = tmp_path / "station.db"
    journal = Journal(path)
    assert journal.next_incarnation() == 1
    journal.db.close()
    again = Journal(path)
    assert again.next_incarnation() == 2
    again.db.close()
