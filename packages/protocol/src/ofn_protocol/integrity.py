"""Passive assessment of synthetic telemetry. Results have no command output."""

from datetime import UTC, datetime
from math import asin, cos, radians, sin, sqrt
from typing import Literal, TypedDict

IntegrityState = Literal["NORMAL", "DEGRADED", "UNTRUSTED", "UNKNOWN"]


class Finding(TypedDict):
    category: str
    code: str
    state: IntegrityState


def distance_m(first: dict, second: dict) -> float:
    lat1, lat2 = map(radians, (first["latitude_deg"], second["latitude_deg"]))
    lng = radians(second["longitude_deg"] - first["longitude_deg"])
    arc = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin(lng / 2) ** 2
    return 12_742_000 * asin(sqrt(min(1, arc)))


def assess(
    sample: dict,
    past: dict | None,
    now: datetime,
    connected: bool,
    station_evidence: list[dict] | None = None,
) -> dict:
    received = datetime.fromisoformat(sample["received_at"])
    age = (now - received.replace(tzinfo=received.tzinfo or UTC)).total_seconds()
    captured = datetime.fromisoformat(sample["captured_at"])
    capture_age = (now - captured).total_seconds()
    findings: list[Finding] = []
    point = sample.get("position")
    unknown_clock = sample.get("clock_quality") == "unknown" or capture_age < -1
    if not connected or age > 5:
        findings.append(
            {
                "category": "communication",
                "code": "telemetry_unavailable" if not connected else "telemetry_stale",
                "state": "UNKNOWN",
            }
        )
    if unknown_clock:
        findings.append({"category": "clock", "code": "capture_time_uncertain", "state": "UNKNOWN"})
    elif capture_age > 5:
        findings.append({"category": "clock", "code": "capture_delayed", "state": "UNKNOWN"})
    if not point:
        findings.append({"category": "position", "code": "position_missing", "state": "UNKNOWN"})
    elif not sample["position_valid"]:
        findings.append({"category": "position", "code": "position_invalid", "state": "UNTRUSTED"})
    elif point["accuracy_m"] > 10:
        findings.append(
            {"category": "position", "code": "horizontal_accuracy_degraded", "state": "DEGRADED"}
        )
    navigation = sample.get("navigation")
    if navigation and navigation["fix"] in {"2d", "none"}:
        findings.append(
            {
                "category": "navigation",
                "code": "receiver_fix_degraded" if navigation["fix"] == "2d" else "receiver_no_fix",
                "state": "DEGRADED" if navigation["fix"] == "2d" else "UNKNOWN",
            }
        )
    if navigation and navigation["sensor_health"] == "inconsistent":
        findings.append(
            {"category": "sensor", "code": "sensor_summary_inconsistent", "state": "UNTRUSTED"}
        )
    evidence = {
        "latest_message_id": sample["message_id"],
        "previous_message_id": None,
        "horizontal_accuracy_m": None if not point else point["accuracy_m"],
        "displacement_m": None,
    }
    if (
        not unknown_clock
        and point
        and past
        and past.get("position")
        and past.get("position_valid")
        and past.get("clock_quality") != "unknown"
    ):
        gap = (captured - datetime.fromisoformat(past["captured_at"])).total_seconds()
        evidence["previous_message_id"] = past["message_id"]
        if gap < 0:
            findings.append(
                {"category": "clock", "code": "capture_time_reversed", "state": "UNTRUSTED"}
            )
        elif gap > 0:
            displacement = distance_m(past["position"], point)
            evidence["displacement_m"] = round(displacement, 2)
            uncertainty = point["accuracy_m"] + past["position"]["accuracy_m"]
            # Threshold is a broad consistency check for the synthetic fixture speed range.
            if displacement > max(25, 35 * gap + uncertainty):
                findings.append(
                    {
                        "category": "position",
                        "code": "displacement_inconsistent",
                        "state": "UNTRUSTED",
                    }
                )
    used = []
    conflicts = []
    if point and not unknown_clock:
        for report in station_evidence or ():
            target = report.get("observed_position")
            observed = datetime.fromisoformat(report["observed_at"])
            if (
                not target
                or report.get("validity") != "valid"
                or report.get("clock_quality") != "simulated"
                or report["observed_device_id"] != sample.get("device_id")
                or abs((captured - observed).total_seconds()) > 0.5
            ):
                continue
            used.append(report["observation_id"])
            separation = distance_m(point, target)
            if separation > point["accuracy_m"] + target["accuracy_m"] + 5:
                conflicts.append(report["observation_id"])
    if conflicts:
        findings.append(
            {
                "category": "observation",
                "code": "independent_observation_conflict",
                "state": "UNTRUSTED",
            }
        )
    evidence["station_observation_ids"] = used
    evidence["conflicting_observation_ids"] = conflicts
    ranking = ("UNTRUSTED", "UNKNOWN", "DEGRADED")
    state = next(
        (level for level in ranking if any(x["state"] == level for x in findings)), "NORMAL"
    )
    if not connected or age > 5:
        state = "UNKNOWN"
    elif state == "NORMAL" and not evidence["previous_message_id"]:
        state = "UNKNOWN"
        findings.append({"category": "position", "code": "comparison_missing", "state": "UNKNOWN"})
    return {
        "state": state,
        "findings": findings,
        "received_age_s": round(max(0, age), 3),
        "capture_age_s": None if unknown_clock else round(max(0, capture_age), 3),
        "source": sample["source"],
        "observed_at": sample["captured_at"],
        "evidence": evidence,
    }
