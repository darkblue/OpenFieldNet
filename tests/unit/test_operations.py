from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from ofn_center.operations import Conflict, Operations
from ofn_center.store import Store, metadata
from ofn_protocol.operations import Command, Intent, Patrol, SafetyNotice, Status
from ofn_simulator.patrol import Ledger, transition
from pydantic import ValidationError

NOW = datetime(2026, 12, 9, tzinfo=UTC)
EPOCH = uuid4()


def intent(action="pause", **overrides):
    return Intent.model_validate(
        {
            "action": action,
            "device_id": "sim-01",
            "epoch": EPOCH,
            "expires_at": NOW + timedelta(seconds=8),
            "request_id": uuid4(),
        }
        | overrides
    )


def command(action="pause", **values):
    return Command(**intent(action, **values).model_dump(), actor="alice")


def test_lifecycle():
    s = Patrol()
    for action, phase in [
        ("pause", "paused"),
        ("start", "running"),
        ("end", "ended"),
        ("start", "running"),
        ("inspection", "running"),
    ]:
        s = transition(s, action)
        assert s.phase == phase
    assert s.mode == "inspection"


@pytest.mark.parametrize(
    "fault", ["link_outage", "position_jump", "time_discontinuity", "missing_position"]
)
def test_latched_fault(fault):
    held = transition(Patrol(), fault)
    with pytest.raises(ValueError, match="fault_latched"):
        transition(held, "start")
    assert transition(held, "clear_fault") == Patrol(phase="paused")
    assert held.phase == "paused"


@pytest.mark.parametrize(
    "overrides",
    [
        {"device_id": "station-mobile-01"},
        {"device_id": "hardware-01"},
        {"action": "arm"},
        {"route": []},
        {"expires_at": "2026-01-01T00:00:00"},
    ],
)
def test_real_targets_and_untyped_operations_rejected(overrides):
    with pytest.raises(ValidationError):
        Intent.model_validate(intent().model_dump() | overrides)


def test_atomic_effect_restart_and_receipt_recovery(tmp_path):
    ledger = Ledger(tmp_path)
    cmd = command()
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: ledger.apply(cmd, EPOCH, NOW), range(4)))
    assert len({r.model_dump_json() for r in results}) == 1
    assert ledger.state("sim-02") == Patrol()
    assert ledger.apply(command("start"), EPOCH, NOW).outcome == "applied"
    reboot = Ledger(tmp_path)
    assert reboot.state("sim-01").fault == "restarted"
    assert reboot.apply(cmd, uuid4(), NOW + timedelta(days=1)) == results[0]
    assert len(reboot.pending("sim-01")) == 2
    reboot.settle("sim-02", cmd.request_id)
    assert len(reboot.pending("sim-01")) == 2
    reboot.settle("sim-01", cmd.request_id)
    assert len(reboot.pending("sim-01")) == 1
    with pytest.raises(ValueError, match="request_id_conflict"):
        reboot.apply(cmd.model_copy(update={"action": "start"}), EPOCH, NOW)


def test_expiry_and_epoch_at_receiver(tmp_path):
    ledger = Ledger(tmp_path)
    assert ledger.apply(command(), uuid4(), NOW).reason == "session_changed"
    assert (
        ledger.apply(command(), EPOCH, NOW + timedelta(seconds=9)).reason
        == "expired_or_invalid_deadline"
    )
    assert ledger.state("sim-01") == Patrol()


def test_center_dispatch_once_and_receipt_idempotence(tmp_path):
    store = Store("sqlite:///" + str(tmp_path / "center.db"))
    metadata.create_all(store.engine)
    ops = Operations(store.engine)
    ops.observe(Status(device_id="sim-01", epoch=EPOCH, at=NOW))
    request = intent()
    send = Mock(return_value=True)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: ops.submit("alice", request, send, NOW), range(4)))
    send.assert_called_once()
    with pytest.raises(Conflict):
        ops.submit("alice", request.model_copy(update={"action": "end"}), send, NOW)
    sim = Ledger(tmp_path)
    ack = sim.apply(send.call_args.args[0], EPOCH, NOW)
    assert not ops.confirm(ack.model_copy(update={"device_id": "sim-02"}))
    after_restart = Operations(store.engine)
    assert (
        after_restart.submit("alice", request, send, NOW + timedelta(seconds=12))["outcome"]
        == "unconfirmed"
    )
    assert after_restart.confirm(ack) and after_restart.confirm(ack)
    assert [r["outcome"] for r in after_restart.snapshot()["audit"]] == ["applied", "pending"]
    sim.hold("sim-02")
    notice = SafetyNotice.model_validate_json(sim.pending_notices("sim-02")[0])
    after_restart.notice(notice)
    after_restart.notice(notice)
    assert [r["action"] for r in after_restart.snapshot()["audit"]].count("safe_hold") == 1
    sim.settle("sim-02", notice.event_id)
    assert not sim.pending_notices("sim-02")


def test_offline_reconnect_does_not_republish(tmp_path):
    store = Store("sqlite:///" + str(tmp_path / "center.db"))
    metadata.create_all(store.engine)
    ops = Operations(store.engine)
    send = Mock()
    request = intent()
    assert ops.submit("alice", request, send, NOW)["outcome"] == "rejected"
    ops.observe(Status(device_id="sim-01", epoch=EPOCH, at=NOW))
    ops.submit("alice", request, send, NOW)
    ops.submit("alice", intent(epoch=uuid4()), send, NOW)
    ops.submit("alice", intent(expires_at=NOW), send, NOW)
    ops.disconnect()
    ops.submit("alice", intent(), send, NOW)
    send.assert_not_called()


def test_receiver_requires_live_lease_and_rejects_replayed_frames(tmp_path):
    import time

    from ofn_protocol.operations import channel
    from ofn_simulator import control
    from ofn_transport import Frame, MockTransport

    runtime = control.VirtualPatrol("sim-01", Ledger(tmp_path), MockTransport())

    def deliver(cmd, **overrides):
        envelope = {
            "topic": channel("sim-01", "request"),
            "qos": 0,
            "retained": False,
            "received_at": datetime.now(UTC),
            "payload": cmd.model_dump_json().encode(),
        }
        runtime.message(Frame(**(envelope | overrides)))

    now = datetime.now(UTC)
    first = command(epoch=runtime.epoch, expires_at=now + timedelta(seconds=9))
    lease = Status(device_id="sim-01", epoch=runtime.epoch, at=now)
    deliver(first)
    assert runtime.ledger.state("sim-01").phase == "running"
    deliver(lease, topic=channel("sim-01", "lease"))
    for overrides in [{"retained": True}, {"qos": 1}, {"topic": channel("sim-02", "request")}]:
        deliver(first, **overrides)
    assert runtime.ledger.state("sim-01").phase == "running"
    deliver(first)
    assert runtime.ledger.state("sim-01").phase == "paused"
    runtime.lease_until = time.monotonic() - 0.01
    deliver(lease, topic=channel("sim-01", "lease"))
    assert runtime.epoch != first.epoch
    assert runtime.ledger.state("sim-01").fault == "center_lost"
    assert not runtime.lease_received
    deliver(lease.model_copy(update={"epoch": runtime.epoch}), topic=channel("sim-01", "lease"))
    deliver(command("clear_fault", epoch=first.epoch, expires_at=first.expires_at))
    assert runtime.ledger.state("sim-01").fault == "center_lost"
    assert runtime.ledger.state("sim-01").phase == "paused"
    renewed = command("clear_fault", epoch=runtime.epoch, expires_at=first.expires_at)
    deliver(renewed)
    assert runtime.ledger.state("sim-01").phase == "paused"
    assert runtime.ledger.state("sim-01").fault is None
    deliver(command("start", epoch=runtime.epoch, expires_at=first.expires_at))
    assert runtime.ledger.state("sim-01").phase == "running"
