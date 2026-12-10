import pytest
from ofn_simulator.network import NetworkProfile, NetworkSimulation, Outage


def run_fixture():
    link = NetworkSimulation(
        NetworkProfile(
            seed=42,
            loss=0.15,
            duplicate=0.5,
            reorder=0.5,
            fixed_delay_ms=30,
            random_delay_ms=750,
            jitter_ms=100,
            reorder_hold_ms=1500,
            outages=(Outage(start_s=5, duration_s=2),),
            capacity=32,
        )
    )
    observed = []
    for tick in range(130):
        link.submit(str(tick).encode(), tick / 10, lambda packet: not observed.append(packet))
    return observed, link.counts


def test_network_trace_is_repeatable_with_real_losses_and_reordering():
    trace, counts = run_fixture()
    assert run_fixture() == (trace, counts)
    assert len(trace) == counts["published"]
    assert all(
        counts[key] > 0 for key in ("dropped_loss", "dropped_outage", "duplicates", "reordered")
    )
    assert not any(str(tick).encode() in trace for tick in range(50, 70))


def test_network_pending_queue_is_bounded_and_never_replays_during_an_outage():
    link = NetworkSimulation(
        NetworkProfile(fixed_delay_ms=5000, capacity=2, outages=(Outage(start_s=2, duration_s=5),))
    )
    for i in range(12):
        link.submit(b"state", i, lambda _: True)
    assert len(link.queue) <= 2
    assert link.counts["dropped_capacity"] > 0 and link.counts["dropped_outage"] > 0
    with pytest.raises(ValueError, match="backwards"):
        link.submit(b"state", 4, lambda _: True)
