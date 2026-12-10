"""Run deterministic network scenarios independently of the live demo."""

import argparse
import json
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .network import NetworkSimulation
from .node import NodeConfig


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    nodes: list[NodeConfig] = Field(min_length=1, max_length=100)
    duration_s: float = Field(gt=0, le=300)

    @model_validator(mode="after")
    def independent_nodes(self) -> Self:
        if len({x.node_id for x in self.nodes}) != len(self.nodes) or len(
            {x.device_id for x in self.nodes}
        ) != len(self.nodes):
            raise ValueError("scenario identities must be unique")
        if sum(node.hz * self.duration_s for node in self.nodes) > 50000:
            raise ValueError("scenario exceeds 50000 synthetic packet offers")
        return self


class SimulationController:
    def __init__(self, scenario: Scenario):
        self.scenario = scenario
        self.reset()

    def reset(self) -> None:
        self.links = {node.node_id: NetworkSimulation(node.network) for node in self.scenario.nodes}
        self.ticks = {node.node_id: 0 for node in self.scenario.nodes}
        self.clock_s = 0.0
        self.state = "ready"

    def start(self) -> None:
        if self.state not in ("ready", "paused"):
            raise ValueError("scenario must be ready or paused")
        self.state = "running"

    def pause(self) -> None:
        if self.state != "running":
            raise ValueError("scenario must be running")
        self.state = "paused"

    def end(self) -> None:
        self.state = "ended"

    def advance(self, target_s: float) -> None:
        if self.state != "running" or not self.clock_s <= target_s <= self.scenario.duration_s:
            raise ValueError("invalid scenario clock transition")
        for node in self.scenario.nodes:
            link = self.links[node.node_id]
            tick = self.ticks[node.node_id]
            while tick / node.hz < target_s:
                link.submit(str(tick).encode(), tick / node.hz, lambda _: True)
                tick += 1
            self.ticks[node.node_id] = tick
        self.clock_s = target_s
        if self.clock_s == self.scenario.duration_s:
            self.end()

    def report(self) -> dict:
        return {
            "config": self.scenario.model_dump(mode="json"),
            "state": self.state,
            "simulation_time_s": self.clock_s,
            "nodes": {
                identity: {"counters": dict(link.counts), "pending": len(link.queue)}
                for identity, link in self.links.items()
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    controller = SimulationController(Scenario.model_validate_json(args.scenario.read_text()))
    controller.start()
    controller.advance(controller.scenario.duration_s)
    report = controller.report() | {
        "executed_at": datetime.now(UTC).isoformat(),
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "scope": "Offline synthetic packet trace",
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
