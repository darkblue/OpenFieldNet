"""Read the immutable Phase 7.4 experiment artifact for the lab and replay."""

import json
import os
from pathlib import Path

from fastapi import HTTPException

from .flight_replay import row, track

DEFAULT_REPORT = Path("docs/benchmarks/phase-07-4/software.json")


def report() -> dict:
    path = Path(os.getenv("OFN_COMMUNICATION_REPORT", str(DEFAULT_REPORT)))
    try:
        with path.open("rb") as source:
            contents = source.read(4 * 1024 * 1024 + 1)
        if len(contents) > 4 * 1024 * 1024:
            raise ValueError("communication report exceeds limit")
        result = json.loads(contents)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "communication_report_unavailable") from exc
    if not isinstance(result, dict) or result.get("scope") != "SYNTHETIC_SOFTWARE_ONLY":
        raise HTTPException(503, "invalid_communication_report_scope")
    browser_path = path.with_name("browser.json")
    if browser_path.is_file():
        try:
            with browser_path.open("rb") as evidence:
                browser = json.loads(evidence.read(16384))
            if isinstance(browser, dict) and browser.get("source") == "synthetic archived samples":
                result["browser"] = browser
        except (OSError, ValueError):
            pass
    return result


def scenario_tracks(scenario: str) -> list[dict]:
    experiment = next((item for item in report()["runs"] if item["scenario"] == scenario), None)
    if experiment is None:
        raise HTTPException(404, "communication_scenario_not_found")
    network = experiment["network"]
    result = []

    def add(key: str, kind: str, label: str, records: list[dict], when: str = "at_s"):
        rows = [row(key, item, item[when]) for item in records]
        result.append(
            track(key, kind, label, "simulation", "synthetic_experiment", rows, local=True)
        )

    add(
        "synthetic-telemetry",
        "telemetry",
        "合成传感器原始数据",
        network["originals"],
        "generation_s",
    )
    add("station-receptions", "station", "站点独立收件与重复记录", network["receptions"])
    add("archive-deliveries", "communication", "中心交付与持久化", network["persisted"], "center_s")
    add("topology-evidence", "topology", "站点与共同故障记录", network["topology"])
    add("coverage-evidence", "coverage", "历史覆盖证据", network["coverage"])
    add("freshness", "communication", "中心可观测性与陈旧状态", network["center_health"])
    received = [
        {
            "path": item["path"],
            "session": item["session"],
            "at_s": item["at_s"],
            "status": "UNKNOWN" if item["delay_ms"] is None else "SYNTHETIC_MEASURED",
            "delay_ms": item["delay_ms"],
            "aoi_s": item["aoi_s"],
            "event_id": item["event_id"],
        }
        for item in network["receptions"]
    ]
    add("latency", "communication", "延迟与信息新鲜度", received)
    if scenario == "unknown-clock":
        result.append(
            track(
                "unrelated-source-clock",
                "station",
                "站点原始时钟未关联",
                "unknown",
                "synthetic_unknown_clock",
                [row("unknown-clock", item) for item in received],
            )
        )
    if command := experiment.get("command"):
        command_events = command["events"]
        attempts: dict[str, float] = {}
        for delivery in command["deliveries"]:
            attempts.setdefault(delivery["request_id"], delivery["at_s"])
        add(
            "counter-requests",
            "operation",
            "原始计数器请求",
            [item | {"at_s": attempts[item["request_id"]]} for item in command["requests"]],
        )
        for kind, label in (
            ("reception", "命令交付"),
            ("transaction", "事务与冲突"),
            ("receipt", "应用回执"),
            ("topology", "计数器接收进程"),
        ):
            add(
                "counter-" + kind,
                "operation" if kind != "topology" else "topology",
                label,
                [item for item in command_events if item["kind"] == kind],
            )
    return result
