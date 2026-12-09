"""One synthetic station per process and per durable volume."""

import math
import os
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from ofn_protocol import STATIONS, Station
from ofn_transport import Publisher, start, stop

from ofn_simulator.__main__ import next_generation


def observation(identity: str, seq: int, generation: int, session: UUID, now: datetime) -> Station:
    index = STATIONS.index(identity)
    lon, lat = [(-0.0042, 0.0026), (0.0046, -0.0021), (0, 0.0008)][index]
    mobile = index == 2
    if mobile:
        lon += 0.003 * math.sin(seq * math.tau / 300)
    return Station.model_validate(
        {
            "schema_version": 1,
            "source": "simulator",
            "device_id": identity,
            "kind": "mobile_station" if mobile else "fixed_station",
            "session_id": session,
            "message_id": uuid5(session, str(seq)),
            "generation": generation,
            "sequence": seq,
            "captured_at": now,
            "clock_quality": "simulated",
            "position_valid": True,
            "position": {
                "latitude_deg": lat,
                "longitude_deg": lon,
                "height_agl_m": 0,
                "accuracy_m": 2.5 if mobile else 0.5,
            },
            "crs": "EPSG:4326",
            "calibration": "synthetic",
            "observation_source": "synthetic_station_self",
            "link_path": "sim-local",
        }
    )


def record(db: sqlite3.Connection, event: Station) -> None:
    with db:
        db.execute("INSERT INTO readings(payload) VALUES (?)", (event.model_dump_json(),))
        db.execute("DELETE FROM readings WHERE id <= (SELECT max(id)-3600 FROM readings)")


def main() -> None:
    directory = Path(os.environ["OFN_SIM_STATE"])
    generation = next_generation(directory)
    session = uuid4()
    identity = os.environ["OFN_STATION_ID"]
    db = sqlite3.connect(directory / "station.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS readings(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    publisher = Publisher(identity)
    start(publisher.client)
    try:
        seq = 0
        while True:
            event = observation(identity, seq, generation, session, datetime.now(UTC))
            record(db, event)
            if publisher.publish_state(identity, event.model_dump_json().encode()):
                (directory / "heartbeat").touch()
            seq += 1
            time.sleep(1)
    finally:
        db.close()
        stop(publisher.client)


if __name__ == "__main__":
    main()
