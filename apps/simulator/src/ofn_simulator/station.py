"""One synthetic station per process and per durable volume."""

import math
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from ofn_protocol import STATIONS, Station
from ofn_transport import topic
from ofn_transport.mqtt import MqttTransport

from .network import NetworkSimulation
from .node import NodeConfig, load_config, next_generation, ticks
from .observer import Observer


def observation(
    identity: str,
    seq: int,
    generation: int,
    session: UUID,
    now: datetime,
    config: NodeConfig | None = None,
    sim_time: float | None = None,
) -> Station:
    if config:
        lon, lat = config.longitude_deg, config.latitude_deg
        mobile = config.kind == "mobile_station"
    else:
        index = STATIONS.index(identity)
        lon, lat = [(-0.0042, 0.0026), (0.0046, -0.0021), (0, 0.0008)][index]
        mobile = index == 2
    if mobile:
        lon += 0.003 * math.sin((seq if sim_time is None else sim_time) * math.tau / 300)
    return Station.model_validate(
        {
            "schema_version": 1,
            "source": "simulator",
            "device_id": identity,
            "node_id": config.node_id if config else None,
            "simulation_time_s": sim_time,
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
    config = load_config()
    generation = next_generation(directory, config.generation_floor if config else 1)
    session = uuid4()
    identity = config.device_id if config else os.environ["OFN_STATION_ID"]
    db = sqlite3.connect(directory / "station.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS readings(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    publisher = MqttTransport(identity)
    observer = Observer(publisher, directory)
    publisher.start([(topic("+"), 0)], observer.receive, lambda _: None)
    network = NetworkSimulation(config.network) if config else None

    def publish(payload: bytes) -> bool:
        return publisher.publish(topic(identity), payload)

    try:
        for seq, interval in ticks(config.hz if config else 1):
            event = observation(
                identity, seq, generation, session, datetime.now(UTC), config, seq * interval
            )
            record(db, event)
            observer.at(event)
            sent = event.model_copy(update={"sent_at": datetime.now(UTC)})
            payload = sent.model_dump_json().encode()
            if network:
                network.submit(payload, seq * interval, publish)
            elif not publish(payload):
                continue
            if publisher.connected:
                (directory / "heartbeat").touch()
    finally:
        db.close()
        publisher.stop()


if __name__ == "__main__":
    main()
