import json
import math
import os
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from ofn_protocol import DEVICES, Telemetry

from .control import VirtualPatrol
from .node import NodeConfig, load_config, next_generation, ticks
from .patrol import Ledger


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
    phase = ((seq if tick is None else tick) % 240) * math.tau / 240 + index * math.tau / 3
    # Fictional offshore coordinate grid. Values describe an animation.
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
            "position": {
                "latitude_deg": 0.0020 * math.sin(phase) + origin_lat,
                "longitude_deg": 0.0040 * math.cos(phase) + origin_lon,
                "height_agl_m": 68 + index * 8 + 3 * math.sin(phase),
                "accuracy_m": 1.2,
            },
            "battery_pct": 96 - (index % 3) * 7 - (seq % 600) / 100,
            "heading_deg": math.degrees(math.atan2(-2 * math.sin(phase), math.cos(phase))) % 360,
            "roll_deg": 2 * math.cos(phase),
            "pitch_deg": 1.5,
            "speed_mps": math.hypot(2 * math.sin(phase), math.cos(phase)) * 5.82,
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
