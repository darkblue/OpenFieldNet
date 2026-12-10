"""Durable reachability, access and topology projection for isolated SITL stations."""

from datetime import datetime, timedelta
from threading import Lock

from ofn_mavlink.evidence import STATIONS
from ofn_mavlink.membership import PRESENCE_LEASE_S, Presence, StationNotice
from sqlalchemy import JSON, Boolean, Column, Integer, String, Table, func, insert, select, update
from sqlalchemy.engine import Connection, Engine

from .op_tables import metadata

members = Table(
    "sitl_station_membership",
    metadata,
    Column("station_id", String(32), primary_key=True),
    Column("allowed", Boolean, nullable=False),
    Column("state", JSON, nullable=False),
)
topology = Table(
    "sitl_station_topology",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("station_id", String(32), nullable=False),
    Column("at", String(40), nullable=False),
    Column("event", String(32), nullable=False),
    Column("payload", JSON, nullable=False),
)
notices = Table(
    "sitl_station_journal",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("station_id", String(32), nullable=False),
    Column("payload", JSON, nullable=False),
)


class MembershipManager:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.lock = Lock()

    def read(self, db: Connection, identity: str):
        return (
            db.execute(select(members).where(members.c.station_id == identity)).mappings().first()
        )

    def allowed(self, db: Connection, identity: str) -> bool:
        row = self.read(db, identity)
        return bool(row["allowed"]) if row else identity in STATIONS

    def change(self, db: Connection, identity: str, at: datetime, event: str, payload: dict):
        db.execute(
            insert(topology).values(
                station_id=identity, at=at.isoformat(), event=event, payload=payload
            )
        )

    def set_access(self, identity: str, allowed: bool, now: datetime) -> None:
        with self.lock, self.engine.begin() as db:
            current = self.read(db, identity)
            if current is not None and current["allowed"] == allowed:
                return
            state: dict = {"access_at": now.isoformat()}
            if current is None:
                db.execute(
                    insert(members).values(station_id=identity, allowed=allowed, state=state)
                )
            else:
                state = current["state"] | {
                    "online": False,
                    "lost": True,
                    "access_at": now.isoformat(),
                }
                db.execute(
                    update(members)
                    .where(members.c.station_id == identity)
                    .values(allowed=allowed, state=state)
                )
            self.change(
                db,
                identity,
                now,
                "registered" if allowed else "revoked",
                state | {"allowed": allowed},
            )

    def apply(self, msg: Presence, now: datetime) -> None:
        identity = msg.station_id
        with self.lock, self.engine.begin() as db:
            current = self.read(db, identity)
            if not self.allowed(db, identity):
                raise ValueError("Station has not been admitted")
            state = current["state"] if current else {}
            previous = state.get("report")
            terminal = msg.event != "heartbeat"
            incoming = (msg.incarnation, msg.connection)
            if previous:
                present = (previous["incarnation"], previous["connection"])
                same_session = str(msg.session_id) == previous["session_id"]
                if incoming < present or (msg.incarnation == present[0] and not same_session):
                    return
                if terminal and incoming != present:
                    return
                if incoming == present and (
                    state["lost"] or (not terminal and msg.sequence <= previous["sequence"])
                ):
                    return
            elif terminal:
                return

            encoded = msg.model_dump(mode="json")
            new_state = {
                "report": previous if terminal else encoded,
                "received_at": now.isoformat(),
                "online": not terminal,
                "lost": terminal,
                "access_at": state.get("access_at"),
            }
            if current:
                db.execute(
                    update(members).where(members.c.station_id == identity).values(state=new_state)
                )
            else:
                db.execute(
                    insert(members).values(station_id=identity, allowed=True, state=new_state)
                )

            event: str | None = msg.event if terminal else None
            if not previous:
                event = "joined"
            elif not terminal:
                if msg.incarnation != previous["incarnation"]:
                    event = "restarted"
                elif not state["online"] or msg.connection != previous["connection"]:
                    event = "reconnected"
                elif any(encoded[key] != previous[key] for key in ("observation", "storage")):
                    event = "status_changed"
            if event:
                self.change(db, identity, now, event, new_state)

    def expire(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=PRESENCE_LEASE_S)
        with self.lock, self.engine.begin() as db:
            for row in db.execute(select(members)).mappings():
                state = row["state"]
                if state.get("online") and datetime.fromisoformat(state["received_at"]) <= cutoff:
                    # A lease is not a terminal broker event. The same connection may resume.
                    expired = state | {"online": False}
                    identity = row["station_id"]
                    db.execute(
                        update(members)
                        .where(members.c.station_id == identity)
                        .values(state=expired)
                    )
                    self.change(db, identity, now, "lease_expired", expired)

    def archive(self, db: Connection, notice: StationNotice) -> None:
        key = str(notice.id)
        payload = notice.model_dump(mode="json")
        existing = db.scalar(select(notices.c.payload).where(notices.c.id == key))
        if existing is None:
            db.execute(
                insert(notices).values(id=key, station_id=notice.station_id, payload=payload)
            )
        elif existing != payload:
            raise ValueError("Conflicting station journal identity")

    def summary(self, *, connected: bool, now: datetime, limit: int, before: int | None) -> dict:
        with self.engine.connect() as db:
            nodes = [node(row, connected, now) for row in db.execute(select(members)).mappings()]
            query = select(topology).order_by(topology.c.id.desc()).limit(limit)
            if before is not None:
                query = query.where(topology.c.id < before)
            events = [dict(row) for row in db.execute(query).mappings()]
            journal = (
                db.execute(
                    select(notices.c.payload)
                    .order_by(notices.c.payload["at"].as_string().desc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
        return {
            "mode": "SITL",
            "nodes": nodes,
            "events": events,
            "recent_journal": journal,
            "next_before": events[-1]["id"] if len(events) == limit else None,
        }

    def replay(self, event_id: int) -> dict | None:
        with self.engine.connect() as db:
            target = (
                db.execute(select(topology).where(topology.c.id == event_id)).mappings().first()
            )
            if target is None:
                return None
            latest = (
                select(func.max(topology.c.id))
                .where(topology.c.id <= event_id)
                .group_by(topology.c.station_id)
            )
            states = db.execute(
                select(topology).where(topology.c.id.in_(latest)).order_by(topology.c.station_id)
            ).mappings()
            at = datetime.fromisoformat(target["at"])
            return {
                "mode": "REPLAY",
                "at": target["at"],
                "at_event": event_id,
                "nodes": [
                    node(
                        {
                            "station_id": row["station_id"],
                            "allowed": row["payload"].get("allowed", True),
                            "state": row["payload"],
                        },
                        True,
                        at,
                        replay=True,
                    )
                    for row in states
                ],
            }


def node(row, connected: bool, now: datetime, *, replay: bool = False) -> dict:
    saved = row["state"]
    report = saved.get("report") or {}
    seen = saved.get("received_at")
    usable = bool(
        seen
        and (replay or datetime.fromisoformat(seen) > now - timedelta(seconds=PRESENCE_LEASE_S))
    )
    current = connected and usable and bool(saved.get("online")) and row["allowed"]
    station = report.get("station")

    def dimension(value, source, at):
        return {"state": value, "source": source, "observed_at": at, "valid": value != "UNKNOWN"}

    observed = {"observed": "ONLINE", "unavailable": "OFFLINE"}
    storage = {"available": "ONLINE", "full": "DEGRADED"}
    return {
        "station_id": row["station_id"],
        "session_id": report.get("session_id"),
        "station": station,
        "position_at": report.get("at"),
        "position_status": "SYNTHETIC"
        if current and station
        else "LAST_KNOWN"
        if station
        else "UNKNOWN",
        "last_observed_at": report.get("last_observed_at"),
        "pending": report.get("pending") if current else None,
        "dimensions": {
            "membership": dimension(
                "REVOKED"
                if not row["allowed"]
                else "JOINED"
                if current
                else "INACTIVE"
                if seen
                else "REGISTERED",
                "center_registry",
                saved.get("access_at") if not row["allowed"] or not seen else seen,
            ),
            "process": dimension(
                "ONLINE" if current else "UNKNOWN", "station_heartbeat", report.get("at")
            ),
            "backhaul": dimension(
                "ONLINE" if current else "OFFLINE" if connected and seen else "UNKNOWN",
                "center_mqtt_presence",
                seen,
            ),
            "observation": dimension(
                observed.get(report.get("observation", ""), "UNKNOWN") if current else "UNKNOWN",
                "station_mqtt_receipts",
                report.get("last_observed_at") or report.get("at"),
            ),
            "storage": dimension(
                storage.get(report.get("storage", ""), "UNKNOWN") if current else "UNKNOWN",
                "station_sqlite",
                report.get("at"),
            ),
            "media": dimension("UNKNOWN", "independent_media", None),
            "clock": dimension(
                "UNVERIFIED_UTC" if current else "UNKNOWN", "station_heartbeat", report.get("at")
            ),
        },
        "edges": [
            {
                "target": "center",
                "kind": "backhaul",
                "evidence": "OBSERVED" if current else "EXPIRED" if seen else "UNKNOWN",
            },
            {
                "target": "arducopter",
                "kind": "observation",
                "evidence": "OBSERVED"
                if current and report.get("observation") == "observed"
                else "CONFIGURED"
                if current
                and station
                and station["capabilities"]["observation"] == "arducopter_mqtt"
                else "UNKNOWN",
            },
        ],
    }
