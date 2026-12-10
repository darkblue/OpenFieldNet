"""Local simulation state and immutable receipts share a SQLite transaction."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from ofn_protocol import DEVICES
from ofn_protocol.operations import Action, Aircraft, Command, Fault, Patrol, Receipt, SafetyNotice


def transition(state: Patrol, action: Action) -> Patrol:
    if action in (
        "link_outage",
        "position_jump",
        "time_discontinuity",
        "missing_position",
        "gnss_degraded",
        "sensor_inconsistent",
    ):
        if state.fault:
            raise ValueError("clear_existing_fault")
        return Patrol(phase="paused", mode=state.mode, fault=action)
    if action == "clear_fault":
        if not state.fault:
            raise ValueError("no_active_fault")
        return Patrol(phase="paused", mode=state.mode)
    if state.fault:
        raise ValueError("fault_latched")
    if action in ("survey", "inspection"):
        return Patrol(phase=state.phase, mode=action)
    phase = {"start": "running", "pause": "paused", "end": "ended"}[action]
    if phase == state.phase or (action == "pause" and state.phase != "running"):
        raise ValueError("invalid_transition")
    return Patrol.model_validate({"phase": phase, "mode": state.mode})


class Ledger:
    def __init__(self, directory: Path, devices: tuple[Aircraft, ...] = DEVICES):
        self.devices = devices
        self.path = directory / "patrols.db"
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS patrol(device TEXT PRIMARY KEY,state TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS receipt(id TEXT PRIMARY KEY,device TEXT NOT NULL,command TEXT NOT NULL,result TEXT NOT NULL, settled INTEGER NOT NULL DEFAULT 0)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS safety_notice(id TEXT PRIMARY KEY,device TEXT NOT NULL,result TEXT NOT NULL,settled INTEGER NOT NULL DEFAULT 0)"
            )
            for device in self.devices:
                cur = db.execute(
                    "INSERT OR IGNORE INTO patrol VALUES (?,?)",
                    (device, Patrol().model_dump_json()),
                )
                if cur.rowcount == 0:
                    self._hold(db, device, "restarted")

    def _read(self, db, device: str) -> Patrol:
        return Patrol.model_validate_json(
            db.execute("SELECT state FROM patrol WHERE device=?", (device,)).fetchone()[0]
        )

    def _write(self, db, device: str, state: Patrol) -> None:
        db.execute("UPDATE patrol SET state=? WHERE device=?", (state.model_dump_json(), device))

    def _hold(self, db, device: str, fault: Fault) -> None:
        state = self._read(db, device)
        if not state.fault and state.phase != "ended":
            held = Patrol(phase="paused", mode=state.mode, fault=fault)
            self._write(db, device, held)
            notice = SafetyNotice.model_validate(
                {"event_id": uuid4(), "device_id": device, "state": held, "at": datetime.now(UTC)}
            )
            db.execute(
                "INSERT INTO safety_notice(id,device,result) VALUES(?,?,?)",
                (str(notice.event_id), device, notice.model_dump_json()),
            )

    def hold(self, device: str) -> None:
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            self._hold(db, device, "center_lost")

    def state(self, device: str) -> Patrol:
        with sqlite3.connect(self.path) as db:
            return self._read(db, device)

    def apply(self, command: Command, epoch: UUID, now: datetime) -> Receipt:
        if command.device_id not in self.devices:
            raise ValueError("simulation_identity_required")
        key = str(command.request_id)
        with sqlite3.connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            state = self._read(db, command.device_id)
            row = db.execute("SELECT command,result FROM receipt WHERE id=?", (key,)).fetchone()
            if row:
                if Command.model_validate_json(row[0]) != command:
                    raise ValueError("request_id_conflict")
                return Receipt.model_validate_json(row[1])
            try:
                if command.epoch != epoch:
                    raise ValueError("session_changed")
                if not command.valid_at(now):
                    raise ValueError("expired_or_invalid_deadline")
                state = transition(state, command.action)
                self._write(db, command.device_id, state)
                outcome, reason = "applied", "confirmed"
            except ValueError as exc:
                outcome, reason = "rejected", str(exc)
            result = Receipt.model_validate(
                {
                    "request_id": key,
                    "device_id": command.device_id,
                    "epoch": command.epoch,
                    "outcome": outcome,
                    "reason": reason,
                    "state": state,
                    "at": now,
                }
            )
            db.execute(
                "INSERT INTO receipt (id,device,command,result) VALUES(?,?,?,?)",
                (key, command.device_id, command.model_dump_json(), result.model_dump_json()),
            )
            return result

    def settle(self, device: str, request_id: UUID) -> None:
        with sqlite3.connect(self.path) as db:
            db.execute(
                "UPDATE receipt SET settled=1 WHERE device=? AND id=?", (device, str(request_id))
            )

            db.execute(
                "UPDATE safety_notice SET settled=1 WHERE device=? AND id=?",
                (device, str(request_id)),
            )

    def pending_notices(self, device: str) -> list[str]:
        with sqlite3.connect(self.path) as db:
            return [
                r[0]
                for r in db.execute(
                    "SELECT result FROM safety_notice WHERE device=? AND settled=0 ORDER BY rowid LIMIT 4",
                    (device,),
                )
            ]

    def pending(self, device: str) -> list[str]:
        with sqlite3.connect(self.path) as db:
            return [
                row[0]
                for row in db.execute(
                    "SELECT result FROM receipt WHERE device=? AND settled=0 ORDER BY rowid LIMIT 4",
                    (device,),
                )
            ]
