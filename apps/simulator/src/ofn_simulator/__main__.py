import json
import math
import os
import sqlite3
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from ofn_protocol import DEVICES, Telemetry
from ofn_transport import Transport, start, stop

from .control import VirtualPatrol
from .patrol import Ledger


def next_generation(directory: Path) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(directory / "generations.db") as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS boot (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL)"
        )
        return db.execute(
            "INSERT INTO boot VALUES(1,1) ON CONFLICT(id) DO UPDATE SET generation=generation+1 RETURNING generation"
        ).fetchone()[0]


def sample(
    index: int, seq: int, generation: int, session: UUID, now: datetime, tick: float | None = None
) -> Telemetry:
    phase = ((seq if tick is None else tick) % 240) * math.tau / 240 + index * math.tau / 3
    # Fictional offshore coordinate grid. Values describe an animation.
    return Telemetry.model_validate(
        {
            "schema_version": 1,
            "source": "simulator",
            "device_id": DEVICES[index],
            "session_id": session,
            "generation": generation,
            "message_id": uuid5(session, f"{index}/{seq}"),
            "sequence": seq,
            "captured_at": now,
            "clock_quality": "simulated",
            "position_valid": True,
            "position": {
                "latitude_deg": 0.0020 * math.sin(phase) + 0.0015 * (index - 1),
                "longitude_deg": 0.0040 * math.cos(phase) + 0.002 * (index - 1),
                "height_agl_m": 68 + index * 8 + 3 * math.sin(phase),
                "accuracy_m": 1.2,
            },
            "battery_pct": 96 - index * 7 - (seq % 600) / 100,
            "heading_deg": math.degrees(math.atan2(-2 * math.sin(phase), math.cos(phase))) % 360,
            "roll_deg": 2 * math.cos(phase),
            "pitch_deg": 1.5,
            "speed_mps": math.hypot(2 * math.sin(phase), math.cos(phase)) * 5.82,
            "mode": "survey",
            "link_path": "sim-local" if index == 2 else "sim-public",
        }
    )


def transmit(publisher: Transport, event: Telemetry) -> bool:
    return publisher.publish_state(event.device_id, event.model_dump_json().encode())


def main() -> None:
    directory = Path(os.environ["OFN_SIM_STATE"])
    generation = next_generation(directory)
    ledger = Ledger(directory)
    patrols = [VirtualPatrol(identity, ledger) for identity in DEVICES]
    sessions = [uuid4() for _ in DEVICES]
    for patrol in patrols:
        start(patrol.client)
    try:
        seq = 0
        while True:
            now = datetime.now(UTC)
            sent = sum(
                p.step(partial(sample, i, seq, generation, sessions[i], now), now)
                for i, p in enumerate(patrols)
            )
            if sent == len(patrols):
                (directory / "heartbeat").touch()
            elif seq % 10 == 0:
                print(
                    json.dumps({"event": "sim_publish_unavailable", "count": len(patrols) - sent}),
                    flush=True,
                )
            seq += 1
            time.sleep(1)
    finally:
        for p in patrols:
            stop(p.client)


if __name__ == "__main__":
    main()
