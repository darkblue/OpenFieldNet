import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ofn_center.edge_history import EdgeArchive, records
from ofn_center.link_evidence import LinkReport, view
from ofn_center.store import Store, metadata
from ofn_center.telemetry_observation import current
from ofn_edge.history import topic
from ofn_edge.link_health import build_report
from ofn_transport import Frame, MockTransport
from pydantic import ValidationError


def test_independent_evidence_keeps_missing_sources_unknown():
    now = datetime.now(UTC)
    report = build_report(
        {},
        {
            "state": "AVAILABLE",
            "value": {
                "network": {
                    "value": [
                        {"type": "Wi-Fi", "carrier": 1, "ipv4": "192.0.2.2", "ip_observed": True}
                    ]
                }
            },
            "observed_at": now,
        },
        {"state": "UNREACHABLE", "observed_at": now},
        "CONNECTED",
        {"state": "NOT_AVAILABLE", "observed_at": now},
    )
    rows = {row["channel"]: row["state"] for row in report["evidence"]}
    assert rows["wifi"] == rows["ip"] == rows["mqtt"] == "OBSERVED_OK"
    assert rows["center"] == rows["media"] == "UNAVAILABLE"
    assert rows["cellular"] == rows["crsf"] == rows["gnss"] == rows["mavlink"] == "UNKNOWN"
    assert "192.0.2.2" not in json.dumps(report)
    stale = view(LinkReport.model_validate(report), now, now + timedelta(seconds=31))
    assert next(row for row in stale["evidence"] if row["channel"] == "wifi")["state"] == "STALE"
    assert next(row for row in stale["evidence"] if row["channel"] == "gnss")["state"] == "UNKNOWN"


def test_history_orders_reports_without_promoting_old_or_future_evidence(tmp_path):
    store = Store("sqlite:///" + str(tmp_path / "links.db"))
    metadata.create_all(store.engine)
    archive = EdgeArchive(store.engine, MockTransport())
    now = datetime.now(UTC)

    def persist(offset, state):
        at = now + timedelta(seconds=offset)
        doc = {
            "id": str(uuid4()),
            "node_id": "bench-86",
            "session_id": str(uuid4()),
            "source": "MOCK",
            "kind": "observation",
            "at": at.isoformat(),
            "data": {
                "schema_version": 1,
                "evidence": [
                    {
                        "channel": "center",
                        "source": "HTTPS_PROBE",
                        "state": state,
                        "observed_at": at.isoformat(),
                    }
                ],
            },
        }
        doc["data"] = {"link_health": doc["data"]}
        archive.persist(Frame(topic("bench-86", "record"), json.dumps(doc).encode(), now))
        return doc

    latest = persist(-1, "OBSERVED_OK")
    older = persist(-100, "UNAVAILABLE")
    persist(50, "UNAVAILABLE")
    result = current(store.engine, records, "bench-86", now)
    assert result["link_health"]["session_id"] == latest["session_id"]
    assert result["link_health"]["evidence"][0]["state"] == "OBSERVED_OK"
    assert [row["id"] for row in result["link_history"]] == [latest["id"], older["id"]]
    assert store.snapshot() == []


def test_unverified_custom_mode_preserved_and_heartbeat_ages_separately():
    now = datetime.now(UTC)
    report = LinkReport.model_validate(
        {
            "evidence": [
                {
                    "channel": "mavlink",
                    "source": "COLLECTOR",
                    "state": "OBSERVED_OK",
                    "observed_at": now,
                    "heartbeat": {
                        "observed_at": now - timedelta(seconds=4),
                        "system_id": 42,
                        "component_id": 1,
                        "autopilot": 77,
                        "custom_mode": 6,
                        "base_mode": 0,
                        "system_status": 4,
                    },
                }
            ],
        }
    )
    row = view(report, now, now)["evidence"][0]
    assert row["state"] == "OBSERVED_OK"
    assert row["heartbeat"]["state"] == "STALE"
    assert row["heartbeat"]["firmware"] == "UNKNOWN"
    assert row["heartbeat"]["custom_mode"] == 6
    with pytest.raises(ValidationError):
        LinkReport.model_validate(
            {"evidence": [{"channel": "media", "source": "COLLECTOR", "state": "OBSERVED_OK"}]}
        )


def test_mavlink_journal_publishes_only_committed_autopilot_heartbeat(tmp_path):
    import time

    from ofn_edge import acquisition
    from ofn_edge.gnss_store import Writer, exclusive
    from ofn_mavlink.journal import MAVLINK
    from pymavlink.dialects.v20 import ardupilotmega

    root = tmp_path / "capture"
    settings = {key: bounds[0] for key, bounds in acquisition.LIMITS.items()}
    settings["min_free_mib"] = 1
    autopilot = ardupilotmega.MAVLink(None, srcSystem=11, srcComponent=1)
    companion = ardupilotmega.MAVLink(None, srcSystem=11, srcComponent=7)
    with exclusive(root, MAVLINK):
        writer = Writer(
            root, {"protocol": "mavlink", "boot_id": acquisition.BOOT}, settings, MAVLINK
        )
        for device, mode in ((autopilot, 44), (companion, 55)):
            wire = device.heartbeat_encode(2, 12, 0, mode, 4).pack(device)
            writer.append((time.time_ns(), time.monotonic_ns(), 1, wire))
        assert "heartbeat" not in writer.stats
        recorded = writer.close()["heartbeat"]
        assert recorded["component_id"] == 1
        assert recorded["custom_mode"] == 44
        assert recorded["autopilot"] == 12


def test_modem_keeps_status_and_available_metrics_without_private_fields():
    from ofn_edge.modem_health import read_modem

    calls = []

    def read(selector, *args):
        calls.append((selector, args))
        if args:
            return {"modem": {"signal": {"lte": {"rsrp": "-97", "rsrq": None, "snr": "NaN"}}}}
        return {
            "modem": {
                "generic": {
                    "state": "connected",
                    "access-technologies": ["lte"],
                    "equipment-identifier": "private",
                }
            }
        }

    modem = read_modem("0", read)
    assert calls == [("0", ()), ("0", ("--signal-get",))]
    assert modem["state"] == "AVAILABLE"
    assert modem["rat"] == ["lte"]
    assert modem["radio_metrics"] == {"lte_rsrp_dbm": -97}
    assert "private" not in json.dumps(modem)
    report = build_report({}, {}, {}, "NOT_CONFIGURED", {}, modem)
    assert report["evidence"][-1]["channel"] == "modem"
    assert report["evidence"][-1]["radio_metrics"] == {"lte_rsrp_dbm": -97}
    assert read_modem("--enable", read)["reason"] == "INVALID_MODEM_SELECTOR"

    def unavailable(*args):
        raise PermissionError

    assert read_modem("0", unavailable)["state"] == "UNKNOWN"
