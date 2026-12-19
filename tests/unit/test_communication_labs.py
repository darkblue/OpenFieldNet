from datetime import UTC, datetime, timedelta
from itertools import groupby
from uuid import UUID, uuid4

import pytest
from ofn_protocol.operations import Command
from ofn_simulator.command_consistency import (
    CounterLedger,
    CounterRequest,
    command_trial,
    latency_trial,
)
from ofn_simulator.communication_observability import (
    ReceptionArchive,
    coverage_status,
    telemetry_trial,
)
from ofn_simulator.patrol import Ledger

NAMESPACE = UUID("d5d7a264-774f-4c09-8433-31cfcd01873f")


def test_counter_c01_c10_and_receiver_process_restart(tmp_path, monkeypatch):
    apply = CounterLedger.apply

    def apply_with_runner_budget(self, *args, **kwargs):
        # Exercise serializable duplicate detection even on slow CI disk. The separate
        # no-wait test exercises the lock timeout and UNCONFIRMED return path.
        kwargs.setdefault("lock_timeout_s", 5)
        return apply(self, *args, **kwargs)

    monkeypatch.setattr(CounterLedger, "apply", apply_with_runner_budget)
    report = command_trial(tmp_path, NAMESPACE)
    totals = report["summary"]
    assert totals == {
        "logical_requests": 8,
        "delivery_attempts": 14,
        "reception_records": 14,
        "duplicate_deliveries": 4,
        "conflicts": 1,
        "committed_transactions": 7,
        "state_changes": 4,
        "counter_value": 4,
        "confirmed_results": 6,
        "unknown_results": 2,
    }
    assert report["unknown_before_recovery"] == 1
    assert report["recovery"] == {
        "rolled_back": True,
        "crash_exit_code": 71,
        "crash_rolled_back": True,
        "restarted_exit_code": 0,
    }
    original, repeat, conflict = report["deliveries"][:3]
    assert original["receipt"] == repeat["receipt"] == report["deliveries"][0]["receipt"]
    assert conflict["receipt"] is None
    assert conflict["attempted"]["amount"] != original["attempted"]["amount"]
    assert len({row["id"] for row in report["deliveries"]}) == 14
    assert {"expired", "not_authorized", "session_changed"} <= {
        delivery["receipt"]["reason"]
        for delivery in report["deliveries"]
        if delivery["receipt"] is not None
    }


def test_existing_patrol_rollback_at_receipt_insert(tmp_path):
    import sqlite3

    ledger = Ledger(tmp_path)
    now = datetime.now(UTC)
    epoch = uuid4()
    command = Command(
        device_id="sim-01",
        action="pause",
        request_id=uuid4(),
        epoch=epoch,
        expires_at=now + timedelta(seconds=8),
        actor="lab-test",
    )
    with sqlite3.connect(ledger.path) as db:
        db.execute("""
            CREATE TRIGGER test_abort BEFORE INSERT ON receipt
            BEGIN SELECT RAISE(ABORT,'test receipt error'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="test receipt error"):
        ledger.apply(command, epoch, now)
    assert ledger.state("sim-01").phase == "running"
    assert ledger.pending("sim-01") == []
    with sqlite3.connect(ledger.path) as db:
        db.execute("DROP TRIGGER test_abort")
    assert ledger.apply(command, epoch, now).state.phase == "paused"


def test_retention_does_not_change_identity_or_first_commit(tmp_path):
    ledger = CounterLedger(tmp_path / "counter.sqlite")
    command = CounterRequest("reserve", "lab-operator", "current", 1, 2)
    first = ledger.apply(command, "current", 1)
    assert first["status"] == "REGISTERED"
    assert ledger.compact(3, 3600) == 0
    assert ledger.compact(3, 0) == 1
    assert ledger.apply(command, "different-epoch", 4)["receipt"] == first["receipt"]
    assert ledger.inspect() == {"counter": 1, "retained_details": 0, "receipts": 1}
    a = latency_trial(tmp_path / "short.sqlite", 1, 4, 2, 25, pressure=False)
    b = latency_trial(tmp_path / "long.sqlite", 3600, 4, 2, 25, pressure=False)
    c = latency_trial(tmp_path / "pressure.sqlite", 3600, 4, 2, 25, pressure=True)
    assert a["details_compacted"] == 48 and b["details_compacted"] == 0
    for trial in (a, b, c):
        assert trial["committed_new"] == 4
        assert trial["first_ms"]["elapsed"]["samples"] == 4
        assert trial["duplicate_ms"]["samples"] == 8


@pytest.fixture
def networks(tmp_path):
    result = {}
    for name in ("single", "multipath", "outages", "unknown-clock"):
        path = tmp_path / name
        path.mkdir()
        result[name] = telemetry_trial(path, NAMESPACE, name)
    return result


def test_n01_n05_multi_path_telemetry_keeps_identity_and_evidence(networks):
    baseline = networks["single"]
    assert baseline["summary"]["original_events"] == baseline["summary"]["receptions"] == 20
    multipath = networks["multipath"]
    assert multipath["summary"]["archived_unique_events"] == 20
    copies = [
        list(group)
        for _, group in groupby(
            sorted(multipath["receptions"], key=lambda row: row["event_id"]),
            key=lambda row: row["event_id"],
        )
    ]
    assert any(len({receipt["session"] for receipt in group}) > 1 for group in copies)
    assert len({receipt["id"] for receipt in multipath["receptions"]}) == len(
        multipath["receptions"]
    )
    assert not any(receipt["independent_sensor"] for receipt in multipath["receptions"])
    assert any(r["duplicate"] for r in multipath["receptions"])
    assert any(r["reordered"] for r in multipath["receptions"])
    assert any((r["jitter_mean_absolute_delay_change_ms"] or 0) > 0 for r in multipath["paths"])
    assert all(row["one_way_clock"] == "shared_virtual_clock" for row in multipath["paths"])


def test_n06_n08_n11_n13_stale_outage_and_clock_evidence(networks):
    outages = networks["outages"]
    assert outages["summary"]["historical_receptions"] > 0
    assert outages["summary"]["archive_import_duplicates"] == 1
    assert all(
        not row["updated_live_projection"]
        for row in outages["persisted"]
        if row["archive_mode"] == "HISTORY"
    )
    evidence = {row["station_id"]: row for row in outages["coverage"] if row["at_s"] == 3}
    assert all(row["status"] == "OUTAGE" for row in evidence.values())
    assert evidence["fixed"]["position_basis"] == "last_observed"
    at_three = next(row for row in outages["center_health"] if row["at_s"] == 3)
    assert at_three["status"] == "UNKNOWN" and at_three["last_live_center_s"] is not None
    assert any(row["event"] == "RESTART" for row in outages["topology"])
    assert any(
        row["observation"] == "AVAILABLE" and row["backhaul"] == "OUTAGE"
        for row in outages["topology"]
    )
    assert all(
        row["delay_ms"] is None and row["aoi_s"] is None
        for row in networks["unknown-clock"]["receptions"]
    )
    assert all(
        row["delay_ms"] is None and row["rtt_ms"]["p95"] is not None
        for row in networks["unknown-clock"]["paths"]
    )
    last = {"observed_s": 0.5}
    assert coverage_status(1, last, False, impaired=False) == "COVERED"
    assert coverage_status(1, last, False, impaired=True) == "DEGRADED"
    assert coverage_status(1, None, True, impaired=False) == "OUTAGE"
    assert coverage_status(2, last, False, impaired=False) == "UNKNOWN"


def test_archive_cannot_overwrite_projection_with_old_record():
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(":memory:")) as db:
        archive = ReceptionArchive(db)
        record = {"id": "r1", "session": "station:1"}
        assert archive.store(record, {"event_id": "e9", "sequence": 9}, 1, False)
        assert archive.store(record | {"id": "r2"}, {"event_id": "e3", "sequence": 3}, 2, False)
        assert archive.store(record | {"id": "r3"}, {"event_id": "e10", "sequence": 10}, 3, True)
        assert not archive.store(record, {"event_id": "e9", "sequence": 9}, 4, True)
        assert archive.live_sequence == {"station:1": 9}
        assert [row["updated_live_projection"] for row in archive.local_history] == [
            True,
            False,
            False,
        ]


def test_no_wait_write_contention_returns_unknown_without_commit(tmp_path):
    import sqlite3
    from contextlib import closing

    ledger = CounterLedger(tmp_path / "lock.sqlite")
    request = CounterRequest("busy", "lab-operator", "current", 1, 10)
    with closing(sqlite3.connect(ledger.path)) as writer, writer:
        writer.execute("BEGIN IMMEDIATE")
        assert ledger.apply(request, "current", 1, lock_timeout_s=0)["status"] == "UNCONFIRMED"
        assert ledger.result(request.request_id) is None
    applied = ledger.apply(request, "current", 2)
    assert applied["status"] == "REGISTERED"
    assert ledger.apply(request, "current", 2)["receipt"] == applied["receipt"]
    assert ledger.inspect()["counter"] == 1
