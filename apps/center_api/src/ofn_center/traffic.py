"""Read-only traffic projection of opted-in bench observations."""

from datetime import datetime, timedelta

from .telemetry_observation import current, query_history


def traffic(engine, records, node: str, now: datetime) -> dict:
    summary = current(engine, records, node, now)["collectors"]["remoteid"]
    collector = summary.get("summary") or {}
    data = collector.get("data", {})
    active: dict[str, dict] = {}
    session = data.get("collector_session")
    if summary["mode"] == "LIVE" and data.get("state") == "CONNECTED" and session:
        recent = query_history(
            engine,
            records,
            node,
            "remoteid",
            session,
            "LOCATION",
            now - timedelta(seconds=15),
            now,
            None,
            100,
        )
        for record in recent["records"]:
            evidence = record["data"]
            value = evidence["measurements"]
            alias = value["alias_code"]
            active.setdefault(
                f"{alias:012x}",
                {
                    "alias": f"{alias:012x}",
                    "observed_utc": evidence["host_utc"],
                    "mode": "LIVE",
                    "identity": "UNVERIFIED_BROADCAST",
                    **{k: v for k, v in value.items() if k != "alias_code"},
                },
            )
    return {
        "node_id": node,
        "as_of": now.isoformat(),
        "collector": summary,
        "observations": list(active.values()),
    }
