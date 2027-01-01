"""Validate and query observation records without publishing realtime device state."""

import re
from datetime import UTC, datetime
from typing import Literal

from ofn_edge.link_health import LinkReport, view
from ofn_edge.observatory import FIELDS, STORAGE_COUNTS, STORAGE_LABELS
from sqlalchemy import and_, or_, select

Protocol = Literal["gnss", "crsf", "mavlink", "remoteid"]
KINDS = ("protocol_summary", "protocol_observation")
IDENTITY = re.compile(r"[A-Za-z0-9_-]{1,63}")
SAMPLE_KEYS = {
    "message_type",
    "sequence",
    "host_utc",
    "host_monotonic_ns",
    "timestamp_source",
    "timestamp_uncertainty",
    "raw_ref",
    "quality",
    "measurements",
}
SUMMARY_KEYS = {
    "enabled",
    "state",
    "fresh",
    "running",
    "software",
    "build_id",
    "bytes_received",
    "valid_frames",
    "checksum_failures",
    "sqlite",
    "free_bytes",
    *STORAGE_COUNTS,
    *STORAGE_LABELS,
}
COMMON = {"schema_version", "protocol", "collector_session", "boot_id", "source_mode"}


def utc_key(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="microseconds")


def observation_columns(kind, data):
    protocol = data.get("protocol")
    if protocol not in FIELDS or data.get("schema_version") != 1:
        raise ValueError("Invalid observation protocol or schema")
    modes = (
        ("LINUX_BLE", "UNKNOWN")
        if protocol == "remoteid"
        else ("SYNTHETIC", "LINUX_SERIAL", "UNKNOWN")
    )
    if data.get("source_mode") not in modes:
        raise ValueError("Invalid source mode")
    session, boot = data.get("collector_session"), data.get("boot_id")
    if any(value is not None and not IDENTITY.fullmatch(value) for value in (session, boot)):
        raise ValueError("Invalid capture identity")
    sample = kind == "protocol_observation"
    if data.keys() - COMMON - (SAMPLE_KEYS if sample else SUMMARY_KEYS):
        raise ValueError("Unexpected observation fields")
    topic = None
    if sample:
        topic = data["message_type"]
        values = data["measurements"]
        ref = data["raw_ref"]
        if (
            not session
            or not boot
            or not IDENTITY.fullmatch(topic)
            or data["source_mode"] == "UNKNOWN"
            or data["timestamp_source"] != "LINUX_READ"
            or data["timestamp_uncertainty"] is not None
            or data["quality"] != "OBSERVED"
            or not re.fullmatch(r"[0-9]{1,20}", data["host_monotonic_ns"])
            or type(data["sequence"]) is not int
            or not 0 <= data["sequence"] < 2**63
            or not isinstance(values, dict)
            or not values
            or values.keys() - FIELDS[protocol]
            or any(type(value) not in (float, int) for value in values.values())
            or set(ref) != {"segment", "offset", "length"}
            or not re.fullmatch(r"segment-[0-9]{7,12}", ref["segment"])
            or type(ref["offset"]) is not int
            or ref["offset"] < 0
            or type(ref["length"]) is not int
            or not 1 <= ref["length"] <= 8192
        ):
            raise ValueError("Invalid observation or non-exportable measurement")
        if protocol == "remoteid" and (
            topic != "LOCATION"
            or type(values.get("alias_code")) is not int
            or not 0 <= values["alias_code"] < 2**48
            or not -90 <= values.get("latitude_deg", 100) <= 90
            or not -180 <= values.get("longitude_deg", 200) <= 180
        ):
            raise ValueError("Invalid Remote ID aircraft observation")
    else:
        for key, value in data.items():
            if (
                key in SUMMARY_KEYS
                and value is not None
                and (
                    type(value) not in (bool, str, int)
                    or isinstance(value, str)
                    and len(value) > 80
                )
            ):
                raise ValueError("Invalid collector summary")
    return {
        "protocol": protocol,
        "collector_session": session,
        "message_type": topic,
        "record_kind": kind,
    }


def query_history(engine, records, node, protocol, session, message, start, end, cursor, limit):
    query = select(records.c.payload).where(
        records.c.node_id == node,
        records.c.record_kind == "protocol_observation",
    )
    if protocol:
        query = query.where(records.c.protocol == protocol)
    if session:
        query = query.where(records.c.collector_session == session)
    if message:
        query = query.where(records.c.message_type == message)
    if start:
        query = query.where(records.c.observed_at >= utc_key(start))
    if end:
        query = query.where(records.c.observed_at <= utc_key(end))
    with engine.connect() as db:
        if cursor:
            path = db.execute(
                select(records.c.observed_at).where(
                    records.c.id == cursor,
                    records.c.node_id == node,
                    records.c.record_kind == "protocol_observation",
                )
            ).first()
            if path is None:
                raise ValueError("Unknown observation cursor")
            query = query.where(
                or_(
                    records.c.observed_at < path[0],
                    and_(records.c.observed_at == path[0], records.c.id < cursor),
                )
            )
        rows = list(
            db.scalars(
                query.order_by(records.c.observed_at.desc(), records.c.id.desc()).limit(limit + 1)
            )
        )
    return {
        "mode": "RECORDED",
        "records": rows[:limit],
        "next_before": rows[limit - 1]["id"] if len(rows) > limit else None,
    }


def current(engine, records, node, now):
    collectors = {}
    with engine.connect() as db:
        for protocol in FIELDS:
            row = db.scalar(
                select(records.c.payload)
                .where(
                    records.c.node_id == node,
                    records.c.protocol == protocol,
                    records.c.record_kind == "protocol_summary",
                    records.c.observed_at <= utc_key(now),
                )
                .order_by(records.c.observed_at.desc(), records.c.id.desc())
                .limit(1)
            )
            if row is None:
                collectors[protocol] = {"mode": "UNKNOWN", "summary": None}
                continue
            age = (now - datetime.fromisoformat(row["at"])).total_seconds()
            data = row["data"]
            mode = (
                "STALE"
                if age > 30
                else "SYNTHETIC"
                if data["source_mode"] == "SYNTHETIC"
                else "LIVE"
                if data.get("fresh") and data["source_mode"] in ("LINUX_SERIAL", "LINUX_BLE")
                else "UNKNOWN"
            )
            collectors[protocol] = {
                "mode": mode,
                "summary": row,
                "age_s": age,
                "age_basis": "SOURCE_UTC_UNVERIFIED",
                "center_arrival_age_s": None,
            }
        health = list(
            db.scalars(
                select(records.c.payload)
                .where(
                    records.c.node_id == node,
                    records.c.record_kind == "link_health",
                    records.c.observed_at <= utc_key(now),
                )
                .order_by(records.c.observed_at.desc(), records.c.id.desc())
                .limit(12)
            )
        )
    health = [row | {"data": row["data"]["link_health"]} for row in health]
    latest = health[0] if health else None
    return {
        "node_id": node,
        "collectors": collectors,
        "link_health": {
            "source": latest["source"],
            "session_id": latest["session_id"],
            "at": latest["at"],
            **view(
                LinkReport.model_validate(latest["data"]), datetime.fromisoformat(latest["at"]), now
            ),
        }
        if latest
        else None,
        "link_history": health,
    }
