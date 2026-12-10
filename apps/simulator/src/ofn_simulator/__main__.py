import json
import os
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from ofn_protocol import DEVICES, Telemetry

from .control import VirtualPatrol
from .node import NodeConfig, load_config, next_generation, ticks
from .patrol import Ledger
from .world import aircraft_pose


def sample(
    index: int,
    seq: int,
    generation: int,
    session: UUID,
    now: datetime,
    tick: float | None = None,
    config: NodeConfig | None = None,
) -> Telemetry:
    origin_lat = config.latitude_deg if config else 0.0015 * (index - 1)
    origin_lon = config.longitude_deg if config else 0.002 * (index - 1)
    pose = aircraft_pose(index, seq if tick is None else tick, origin_lat, origin_lon, seq)
    return Telemetry.model_validate(
        {
            "schema_version": 1,
            "source": "simulator",
            "device_id": config.device_id if config else DEVICES[index],
            "node_id": config.node_id if config else None,
            "session_id": session,
            "generation": generation,
            "message_id": uuid5(session, f"{index}/{seq}"),
            "sequence": seq,
            "captured_at": now,
            "clock_quality": "simulated",
            "position_valid": True,
            "position": pose.position() | {"accuracy_m": 1.2},
            "battery_pct": pose.battery_pct,
            "heading_deg": pose.heading_deg,
            "roll_deg": pose.roll_deg,
            "pitch_deg": pose.pitch_deg,
            "speed_mps": pose.speed_mps,
            "mode": "survey",
            "navigation": {"fix": "3d", "receiver_health": "normal", "sensor_health": "normal"},
            "link_path": "sim-local" if index % 3 == 2 else "sim-public",
        }
    )


def main() -> None:
    directory = Path(os.environ["OFN_SIM_STATE"])
    config = load_config()
    identities = DEVICES
    if config:
        if config.kind != "aircraft":
            raise ValueError("Aircraft entry point requires aircraft kind")
        identities = (config.device_id,)
    generation = next_generation(directory, config.generation_floor if config else 1)
    ledger = Ledger(directory, identities)
    patrols = [
        VirtualPatrol(identity, ledger, network=config.network if config else None)
        for identity in identities
    ]
    sessions = [uuid4() for _ in patrols]
    for patrol in patrols:
        patrol.start()
    try:
        for seq, interval in ticks(config.hz if config else 1):
            now = datetime.now(UTC)
            sent = sum(
                p.step(
                    partial(
                        sample,
                        config.phase_index if config else i,
                        seq,
                        generation,
                        sessions[i],
                        now,
                        config=config,
                    ),
                    now,
                    interval,
                    seq * interval,
                )
                for i, p in enumerate(patrols)
            )
            if sent == len(patrols):
                (directory / "heartbeat").touch()
            elif seq % 10 == 0:
                print(
                    json.dumps({"event": "sim_publish_unavailable", "count": len(patrols) - sent}),
                    flush=True,
                )
    finally:
        for p in patrols:
            p.transport.stop()
            if p.network:
                print(
                    json.dumps(
                        {
                            "event": "network_totals",
                            "device_id": p.device,
                            "counts": p.network.counts,
                        }
                    ),
                    flush=True,
                )


if __name__ == "__main__":
    main()
