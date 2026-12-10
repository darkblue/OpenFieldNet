"""Record station-local reception evidence without estimating aircraft position."""

import sqlite3
from pathlib import Path
from threading import Lock
from uuid import uuid5

from ofn_protocol import Station, Telemetry
from ofn_protocol.observation import StationObservation, observation_topic
from ofn_transport import Frame, Transport, topic


class Observer:
    def __init__(self, transport: Transport, directory: Path):
        self.transport = transport
        self.path = directory / "station.db"
        self.lock = Lock()
        self.reference: Station | None = None
        with sqlite3.connect(self.path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )

    def at(self, reference: Station) -> None:
        with self.lock:
            self.reference = reference

    def receive(self, frame: Frame) -> None:
        with self.lock:
            station = self.reference
        if (
            frame.retained
            or frame.replayed
            or len(frame.payload) > 8192
            or station is None
            or station.position is None
        ):
            return
        try:
            event = Telemetry.model_validate_json(frame.payload)
        except ValueError:
            return
        if frame.topic != topic(event.device_id):
            return
        observation = StationObservation(
            observation_id=uuid5(station.session_id, str(event.message_id)),
            station_id=station.device_id,
            observed_device_id=event.device_id,
            observed_at=frame.received_at,
            observation_type="reception",
            clock_quality="simulated",
            observer_position_quality="reported",
            station_position=station.position,
            position_uncertainty_m=station.position.accuracy_m,
            source="synthetic_telemetry_reception",
            quality="reported" if event.position_valid else "unknown",
            telemetry_message_id=event.message_id,
            station_session_id=station.session_id,
            link_path=event.link_path,
        )
        payload = observation.model_dump_json()
        try:
            with sqlite3.connect(self.path, timeout=0.25) as db:
                inserted = db.execute(
                    "INSERT OR IGNORE INTO observations VALUES (?,?)",
                    (str(observation.observation_id), payload),
                ).rowcount
                if inserted:
                    db.execute(
                        "DELETE FROM observations WHERE rowid <= (SELECT max(rowid)-3600 FROM observations)"
                    )
        except sqlite3.OperationalError as exc:
            print(f"station observation storage unavailable: {type(exc).__name__}", flush=True)
            return
        if inserted:
            self.transport.publish(observation_topic(station.device_id), payload.encode())
