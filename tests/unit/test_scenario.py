from pathlib import Path

import pytest
from ofn_simulator.scenario import Scenario, SimulationController


def test_pause_resume_and_reset_preserve_the_seeded_result():
    config = Scenario.model_validate_json(
        Path("configs/scenarios/intermittent-link.json").read_text()
    )
    controller = SimulationController(config)
    controller.start()
    controller.advance(8)
    controller.pause()
    with pytest.raises(ValueError):
        controller.advance(9)
    controller.start()
    controller.advance(20)
    result = controller.report()
    assert result["state"] == "ended"
    metrics = result["nodes"]["edge-impaired"]["counters"]
    assert metrics["dropped_outage"] > 0
    assert metrics["reordered"] > 0
    controller.reset()
    controller.start()
    controller.advance(20)
    assert controller.report() == result


def test_restore_reconstructs_paused_experiment():
    from ofn_simulator.lab import restore

    config = Scenario.model_validate_json(
        Path("configs/scenarios/intermittent-link.json").read_text()
    )
    controller = SimulationController(config)
    controller.start()
    controller.advance(12)
    controller.pause()
    restored = restore(controller.report())
    assert restored.report() == controller.report()
    for experiment in (controller, restored):
        experiment.start()
        experiment.advance(20)
    assert restored.report() == controller.report()
