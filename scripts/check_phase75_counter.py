"""Measure the software counter ledger while a SQLite reader pins a snapshot."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ofn_simulator.command_consistency import CounterLedger, CounterRequest
from ofn_simulator.quality import percentiles


def footprint(path: Path, db: sqlite3.Connection) -> dict:
    busy, pages, checkpointed = db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    wal = path.with_name(path.name + "-wal")
    return {
        "database_bytes": path.stat().st_size,
        "wal_bytes": wal.stat().st_size if wal.exists() else 0,
        "checkpoint_busy": busy,
        "wal_pages": pages,
        "checkpointed_pages": checkpointed,
    }


def exercise(path: Path, requests: int) -> dict:
    ledger = CounterLedger(path)
    operations = [
        CounterRequest(str(uuid4()), "lab-operator", "counter-sustain", 1, 60)
        for _ in range(requests)
    ]
    elapsed, commits = [], []
    with closing(sqlite3.connect(path)) as reader, closing(sqlite3.connect(path)) as monitor:
        before = footprint(path, monitor)
        reader.execute("BEGIN")
        assert reader.execute("SELECT value FROM counter WHERE id=1").fetchone()[0] == 0
        for operation in operations:
            result = ledger.apply(operation, "counter-sustain", 1)
            assert result["receipt"]["outcome"] == "applied"
            elapsed.append(result["timings_ms"]["elapsed"])
            commits.append(result["timings_ms"]["commit"])
        pinned = footprint(path, monitor)
        reader.rollback()
        released = footprint(path, monitor)
        compacted = ledger.compact(120, 30)
        after_compaction = footprint(path, monitor)
    reopened = CounterLedger(path)
    last_result = reopened.result(operations[-1].request_id)
    first = reopened.apply(operations[0], "counter-sustain", 120)
    final = reopened.inspect()
    assert pinned["checkpointed_pages"] < pinned["wal_pages"]
    assert released["checkpointed_pages"] == released["wal_pages"]
    assert compacted == requests and final["retained_details"] == 0
    assert first["status"] == "DUPLICATE" and last_result["value"] == requests
    assert final["receipts"] == final["counter"] == requests
    return {
        "scope": "SYNTHETIC_SOFTWARE_ONLY",
        "execution": "PASS",
        "acceptance": "PASS",
        "sqlite_version": sqlite3.sqlite_version,
        "logical_requests": requests,
        "committed_mutations": final["counter"],
        "durable_identities_after_compaction": final["receipts"],
        "retained_details": final["retained_details"],
        "response_ms": percentiles(elapsed),
        "sqlite_commit_ms": percentiles(commits),
        "footprint": {
            "initial": before,
            "reader_pinned": pinned,
            "reader_released": released,
            "compacted": after_compaction,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=2048)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.requests <= 4096:
        parser.error("requests must be in 1..4096")
    with TemporaryDirectory(prefix="ofn-phase75-counter-") as temp:
        result = exercise(Path(temp) / "counter.sqlite", args.requests)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
