from collections.abc import Callable
from datetime import UTC, datetime
from threading import Lock
from uuid import UUID

from ofn_protocol.operations import Command, Intent, Receipt, SafetyNotice, Status
from sqlalchemy import Connection, Engine, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .op_tables import audit, requests


class Conflict(ValueError):
    pass


class Operations:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.upsert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert
        self.lock = Lock()
        self.devices: dict[str, Status] = {}

    def observe(self, status: Status) -> None:
        with self.lock:
            self.devices[status.device_id] = status

    def disconnect(self) -> None:
        with self.lock:
            self.devices.clear()

    def snapshot(self) -> dict:
        with self.lock:
            states = {k: v.model_dump(mode="json") for k, v in self.devices.items()}
        with self.engine.connect() as db:
            rows = db.execute(select(audit).order_by(audit.c.id.desc()).limit(30)).mappings()
            return {"devices": states, "audit": [dict(row) for row in rows]}

    def record(
        self,
        db: Connection,
        actor: str,
        intent: Intent,
        outcome: str,
        reason: str,
        state: dict | None = None,
    ) -> None:
        db.execute(
            audit.insert().values(
                request_id=str(intent.request_id),
                device_id=intent.device_id,
                actor=actor,
                action=intent.action,
                at=datetime.now(UTC).isoformat(),
                expires_at=intent.expires_at.isoformat(),
                outcome=outcome,
                reason=reason,
                state=state,
            )
        )

    def denied(self, actor: str, intent: Intent, reason: str = "insufficient_grant") -> None:
        with self.engine.begin() as db:
            self.record(db, actor, intent, "denied", reason)

    def submit(
        self, actor: str, intent: Intent, publish: Callable[[Command], bool], now: datetime
    ) -> dict:
        key = str(intent.request_id)
        with self.lock:
            status = self.devices.get(intent.device_id)
        reason = (
            "expired_or_invalid_deadline"
            if not intent.valid_at(now)
            else ("simulator_unavailable" if not status or not status.fresh(now) else "")
        )
        if not reason and status and status.epoch != intent.epoch:
            reason = "session_changed"
        outcome = "rejected" if reason else "pending"
        epoch = str(status.epoch) if status else None
        payload = intent.model_dump(mode="json")
        with self.engine.begin() as db:
            stmt = self.upsert(requests).values(
                id=key, actor=actor, intent=payload, epoch=epoch, outcome=outcome
            )
            created = db.execute(
                stmt.on_conflict_do_nothing().returning(requests.c.id)
            ).scalar_one_or_none()
            if created is None:
                row = db.execute(select(requests).where(requests.c.id == key)).one()
                if row.actor != actor or row.intent != payload:
                    raise Conflict("request_id_conflict")
                result = row.outcome
                if result == "pending" and now >= intent.expires_at:
                    result = "unconfirmed"
                return {"request_id": key, "outcome": result}
            self.record(db, actor, intent, outcome, reason or "dispatch_reserved")
        # There is exactly one publish attempt, after durable reservation. No outbox replays it.
        if not reason and status:
            command = Command(**intent.model_dump(), actor=actor)
            if not publish(command):
                with self.engine.begin() as db:
                    changed = db.execute(
                        update(requests)
                        .where(requests.c.id == key, requests.c.outcome == "pending")
                        .values(outcome="unconfirmed")
                    )
                    if changed.rowcount:
                        self.record(db, actor, intent, "unconfirmed", "publish_unavailable")
                outcome = "unconfirmed"
        return {"request_id": key, "outcome": outcome}

    def lookup(self, request_id: UUID, now: datetime) -> dict | None:
        with self.engine.connect() as db:
            row = db.execute(select(requests).where(requests.c.id == str(request_id))).first()
            if not row:
                return None
            intent = Intent.model_validate(row.intent)
            outcome = row.outcome
            if outcome == "pending" and now >= intent.expires_at:
                outcome = "unconfirmed"
            return {**row.intent, "actor": row.actor, "outcome": outcome}

    def confirm(self, result: Receipt) -> bool:
        key = str(result.request_id)
        with self.engine.begin() as db:
            row = db.execute(select(requests).where(requests.c.id == key)).first()
            if (
                not row
                or row.epoch != str(result.epoch)
                or row.intent["device_id"] != result.device_id
            ):
                return False
            changed = db.execute(
                update(requests)
                .where(requests.c.id == key, requests.c.outcome.in_(["pending", "unconfirmed"]))
                .values(outcome=result.outcome)
            )
            if changed.rowcount:
                self.record(
                    db,
                    row.actor,
                    Intent.model_validate(row.intent),
                    result.outcome,
                    result.reason,
                    result.state.model_dump()
                    | {"simulator_at": result.at.isoformat(), "epoch": str(result.epoch)},
                )
            return True

    def notice(self, event: SafetyNotice) -> None:
        with self.engine.begin() as db:
            stmt = self.upsert(audit).values(
                source_event_id=str(event.event_id),
                request_id=str(event.event_id),
                device_id=event.device_id,
                actor="simulator",
                action="safe_hold",
                at=event.at.isoformat(),
                outcome="applied",
                reason=event.state.fault or "safe_hold",
                state=event.state.model_dump(),
            )
            db.execute(stmt.on_conflict_do_nothing())
