"""Bounded experiment archive isolated from application telemetry storage."""

import csv
import io
import json
import os
import platform
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import UUID, uuid4

from .scenario import SimulationController


def metadata() -> dict:
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "software_version": version("ofn-simulator"),
        "git_commit": os.getenv("OFN_GIT_COMMIT", "unknown"),
    }


def stamp() -> str:
    return datetime.now(UTC).isoformat()


def export_csv(report: dict) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "experiment_id",
            "scenario_id",
            "seed",
            "node_id",
            "offered",
            "received_unique",
            "delay_p50_ms",
            "delay_p95_ms",
            "delay_p99_ms",
            "aoi_s",
            "tp",
            "fp",
            "tn",
            "fn",
        ]
    )
    for node, quality in report["communication"].items():
        nav = report["navigation"].get(node, {})
        writer.writerow(
            [
                report["experiment_id"],
                report["scenario_id"],
                report["config"]["seed"],
                node,
                quality["offered_original"],
                quality["received_unique"],
                quality["delay_ms"]["p50"],
                quality["delay_ms"]["p95"],
                quality["delay_ms"]["p99"],
                quality["aoi_s"],
                nav.get("tp"),
                nav.get("fp"),
                nav.get("tn"),
                nav.get("fn"),
            ]
        )
    return output.getvalue()


class ExperimentArchive:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS experiments (id TEXT PRIMARY KEY, updated_at TEXT NOT NULL, body TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS active (slot INTEGER PRIMARY KEY CHECK(slot=1), id TEXT NOT NULL)"
            )

    def load(self, identifier: UUID) -> dict | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT body FROM experiments WHERE id=?", (str(identifier),)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def active(self) -> dict | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT body FROM experiments JOIN active USING(id)").fetchone()
        return json.loads(row[0]) if row else None

    def list(self) -> list[dict]:
        with closing(sqlite3.connect(self.path)) as db:
            return [
                json.loads(row[0])
                for row in db.execute("""
                SELECT json_object('experiment_id',id,'scenario_id',json_extract(body,'$.scenario_id'),
                                   'name',json_extract(body,'$.config.name'),'seed',json_extract(body,'$.config.seed'),
                                   'state',json_extract(body,'$.state'),'recorded_at',updated_at,
                                   'summary',json_extract(body,'$.summary'))
                FROM experiments ORDER BY updated_at DESC,id DESC LIMIT 40
            """)
            ]

    def save(
        self,
        controller: SimulationController,
        identifier: UUID,
        created_at: str,
        environment: dict,
        controller_inputs: Sequence[dict] | None = None,
    ) -> dict:
        report = controller.report()
        quality = report["communication"].values()
        report.update(
            experiment_id=str(identifier),
            scenario_id=controller.scenario.scenario_id or controller.scenario.name,
            created_at=created_at,
            recorded_at=stamp(),
            environment=environment,
            scope="SIMULATION",
            controller_inputs=list(controller_inputs or ()),
            summary={
                "offered": sum(x["offered_original"] for x in quality),
                "received_unique": sum(x["received_unique"] for x in quality),
                "detections": sum(x["tp"] for x in report["navigation"].values()),
                "false_alarms": sum(x["fp"] for x in report["navigation"].values()),
            },
        )
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT INTO experiments VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at,body=excluded.body",
                (str(identifier), report["recorded_at"], json.dumps(report, separators=(",", ":"))),
            )
            db.execute(
                "INSERT INTO active VALUES (1,?) ON CONFLICT(slot) DO UPDATE SET id=excluded.id",
                (str(identifier),),
            )
            db.execute(
                "DELETE FROM experiments WHERE id IN (SELECT id FROM experiments WHERE id!=? ORDER BY updated_at DESC,id DESC LIMIT -1 OFFSET 39)",
                (str(identifier),),
            )
        return report

    def create(self, controller: SimulationController) -> dict:
        return self.save(controller, uuid4(), stamp(), metadata())
