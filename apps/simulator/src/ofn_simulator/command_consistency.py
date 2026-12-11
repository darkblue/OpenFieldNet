"""An offline counter transaction with persistent identity and receipt evidence."""

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import perf_counter_ns
from uuid import UUID, uuid5

from .quality import percentiles


@dataclass(frozen=True)
class CounterRequest:
    request_id: str
    actor: str
    epoch: str
    amount: int
    expires_s: float


class CounterLedger:
    """The state change and application receipt have one commit boundary."""

    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS counter (id INTEGER PRIMARY KEY, value INTEGER)")
            db.execute("INSERT OR IGNORE INTO counter VALUES(1,0)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS receipts(
                    id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, result TEXT NOT NULL,
                    expires_s REAL NOT NULL, details TEXT
                )
            """)

    def inspect(self) -> dict:
        with closing(sqlite3.connect(self.path)) as db:
            return {
                "counter": db.execute("SELECT value FROM counter WHERE id=1").fetchone()[0],
                "receipts": db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0],
                "retained_details": db.execute("SELECT COUNT(details) FROM receipts").fetchone()[0],
            }

    def result(self, request_id: str) -> dict | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT result FROM receipts WHERE id=?", (request_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def compact(self, now: float, retention: float) -> int:
        # Only expire detail after the request deadline and retention interval.
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(
                "UPDATE receipts SET details=NULL WHERE details IS NOT NULL AND expires_s < ?",
                (now - retention,),
            ).rowcount

    def apply(
        self,
        request: CounterRequest,
        epoch: str,
        now: float,
        fault: str = "",
        *,
        lock_timeout_s: float = 0.25,
    ) -> dict:
        start = perf_counter_ns()
        details = json.dumps(asdict(request), sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(details.encode()).hexdigest()
        timings: dict[str, float] = {}
        try:
            with closing(sqlite3.connect(self.path, timeout=lock_timeout_s)) as db, db:
                if fault == "storage":
                    db.execute("""
                        CREATE TEMP TRIGGER fail_receipt BEFORE INSERT ON receipts
                        BEGIN SELECT RAISE(ABORT,'lab injected SQLite write error'); END
                    """)
                waiting = perf_counter_ns()
                db.execute("BEGIN IMMEDIATE")
                looked_up = perf_counter_ns()
                timings["write_lock"] = (looked_up - waiting) / 1e6
                old = db.execute(
                    "SELECT fingerprint,result FROM receipts WHERE id=?", (request.request_id,)
                ).fetchone()
                after_lookup = perf_counter_ns()
                timings["identity_lookup"] = (after_lookup - looked_up) / 1e6
                if old:
                    same = old[0] == fingerprint
                    status = "DUPLICATE" if same else "CONFLICT"
                    result = json.loads(old[1]) if same else None
                else:
                    status = "REGISTERED"
                    reason = ""
                    if request.actor != "lab-operator":
                        reason = "not_authorized"
                    elif request.epoch != epoch:
                        reason = "session_changed"
                    elif now >= request.expires_s:
                        reason = "expired"
                    elif not 1 <= request.amount <= 100:
                        reason = "invalid_increment"
                    if not reason:
                        db.execute("UPDATE counter SET value=value+? WHERE id=1", (request.amount,))
                    if fault == "crash":
                        os._exit(71)  # Only the dedicated offline subprocess calls this branch.
                    result = {
                        "request_id": request.request_id,
                        "outcome": "rejected" if reason else "applied",
                        "reason": reason or "counter_incremented",
                        "value": db.execute("SELECT value FROM counter WHERE id=1").fetchone()[0],
                    }
                    db.execute(
                        "INSERT INTO receipts VALUES(?,?,?,?,?)",
                        (
                            request.request_id,
                            fingerprint,
                            json.dumps(result),
                            request.expires_s,
                            details,
                        ),
                    )
                commit = perf_counter_ns()
                timings["transaction_work"] = (commit - after_lookup) / 1e6
                db.commit()
                timings["commit"] = (perf_counter_ns() - commit) / 1e6
        except sqlite3.Error as error:
            status = (
                "ROLLED_BACK"
                if fault == "storage"
                and getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_CONSTRAINT_TRIGGER
                else "UNCONFIRMED"
            )
            result = None
        timings["elapsed"] = (perf_counter_ns() - start) / 1e6
        return {"status": status, "receipt": result, "timings_ms": timings}


def process_delivery(path: Path, request: CounterRequest, fault: str = "") -> dict:
    start = perf_counter_ns()
    child = subprocess.run(
        [
            sys.executable,
            "-m",
            "ofn_simulator.command_consistency",
            str(path),
            json.dumps(asdict(request)),
            fault,
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    return {
        "exit_code": child.returncode,
        "process_elapsed_ms": (perf_counter_ns() - start) / 1e6,
        "delivery": json.loads(child.stdout) if child.returncode == 0 else None,
    }


def command_trial(root: Path, experiment: UUID, single: bool = False) -> dict:
    path = root / "counter.sqlite"
    ledger = CounterLedger(path)
    requests: list[dict] = []
    deliveries: list[dict] = []
    events: list[dict] = []
    confirmed: set[str] = set()
    unknown: set[str] = set()

    def new(name: str, amount: int = 1, **overrides) -> CounterRequest:
        command = replace(
            CounterRequest(str(uuid5(experiment, name)), "lab-operator", "current", amount, 8),
            **overrides,
        )
        requests.append(asdict(command) | {"name": name})
        return command

    def delivery(command, outcome, route, at, lose_receipt=False):
        request_id = command.request_id
        receipt = outcome["receipt"]
        observed = receipt is not None and not lose_receipt
        events.append(
            {
                "kind": "reception",
                "at_s": at,
                "status": "NETWORK_RECEIVED",
                "request_id": request_id,
                "path": route,
                "session": "virtual:" + route,
            }
        )
        deliveries.append(
            outcome
            | {
                "id": str(uuid5(experiment, "command-delivery:" + str(len(deliveries)))),
                "request_id": request_id,
                "attempted": asdict(command),
                "path": route,
                "session": "virtual:" + route,
                "clock_basis": "shared_virtual_clock",
                "validity": "SYNTHETIC",
                "at_s": at,
                "confirmed": observed,
            }
        )
        events.append(
            {
                "kind": "transaction",
                "at_s": at,
                "status": outcome["status"],
                "path": route,
                "request_id": request_id,
                "receipt": receipt,
                "duration_ms": outcome["timings_ms"]["elapsed"],
                "state_changed": outcome["status"] == "REGISTERED"
                and receipt["outcome"] == "applied",
            }
        )
        if observed:
            confirmed.add(request_id)
            unknown.discard(request_id)
        elif request_id not in confirmed and outcome["status"] != "CONFLICT":
            unknown.add(request_id)
        if receipt is not None:
            events.append(
                {
                    "kind": "receipt",
                    "at_s": at,
                    "status": "RECEIPT_RECEIVED" if observed else "UNCONFIRMED",
                    "generated": outcome["status"] == "REGISTERED",
                    "request_id": request_id,
                    "outcome": receipt["outcome"],
                }
            )

    original = new("counter-increment")
    first = ledger.apply(original, "current", 0.25)
    delivery(original, first, "fixed", 0.25, lose_receipt=not single)
    before_recovery = len(unknown)
    if not single:
        delivery(original, ledger.apply(original, "current", 0.75), "vehicle", 0.75, True)
        changed = replace(original, amount=2)
        delivery(changed, ledger.apply(changed, "current", 1), "vessel", 1)
        # Query the persisted receipt. No command is submitted by this recovery.
        recovered = CounterLedger(path).result(original.request_id)
        if recovered:
            unknown.discard(original.request_id)
            confirmed.add(original.request_id)
            events.append(
                {"kind": "receipt", "at_s": 1.25, "status": "DURABLE_RECEIPT_QUERIED", **recovered}
            )
        for idx, cmd in enumerate(
            [
                new("expired", expires_s=0.5),
                new("forbidden", actor="lab-viewer"),
                new("old-session", epoch="previous"),
            ]
        ):
            delivery(
                cmd, ledger.apply(cmd, "current", 1.5 + idx * 0.1), "portable", 1.5 + idx * 0.1
            )
        rollback = new("storage-failure")
        before = ledger.inspect()
        delivery(rollback, ledger.apply(rollback, "current", 2, "storage"), "fixed", 2)
        after_rollback = ledger.inspect()
        recovered_request = new("receiver-process-recovery")
        process_before = ledger.inspect()
        terminated = process_delivery(path, recovered_request, "crash")
        process_after = CounterLedger(path).inspect()
        delivery(
            recovered_request,
            {
                "status": "UNCONFIRMED",
                "receipt": None,
                "timings_ms": {"elapsed": terminated["process_elapsed_ms"]},
                "timing_scope": "process_lifetime",
            },
            "fixed",
            2.5,
        )
        events.append(
            {
                "kind": "topology",
                "at_s": 2.5,
                "station_id": "counter",
                "event": "receiver-exit",
                "status": "UNCONFIRMED",
                **terminated,
            }
        )
        restarted = process_delivery(path, recovered_request)
        if restarted["delivery"] is None:
            raise RuntimeError("counter subprocess restart failed")
        events.append(
            {
                "kind": "topology",
                "at_s": 2.75,
                "station_id": "counter",
                "event": "receiver-restart",
                "exit_code": restarted["exit_code"],
            }
        )
        delivery(recovered_request, restarted["delivery"], "fixed", 3)
        concurrent = new("concurrent-duplicate")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: ledger.apply(concurrent, "current", 4), range(4)))
        for route, outcome in zip(("fixed", "vehicle", "vessel", "portable"), results, strict=True):
            delivery(concurrent, outcome, route, 4)
        # A committed request whose application receipt remains missing in this run.
        pending = new("receipt-lost")
        delivery(pending, ledger.apply(pending, "current", 5), "vehicle", 5, True)
        recovery = {
            "rolled_back": before == after_rollback and ledger.result(rollback.request_id) is None,
            "crash_exit_code": terminated["exit_code"],
            "crash_rolled_back": process_before == process_after,
            "restarted_exit_code": restarted["exit_code"],
        }
    else:
        recovery = {}
    summary = {
        "logical_requests": len(requests),
        "delivery_attempts": len(deliveries),
        "reception_records": len(deliveries),
        "duplicate_deliveries": sum(d["status"] == "DUPLICATE" for d in deliveries),
        "conflicts": sum(d["status"] == "CONFLICT" for d in deliveries),
        "committed_transactions": ledger.inspect()["receipts"],
        "state_changes": sum(row.get("state_changed", False) for row in events),
        "counter_value": ledger.inspect()["counter"],
        "confirmed_results": len(confirmed),
        "unknown_results": len(unknown),
    }
    return {
        "requests": requests,
        "deliveries": deliveries,
        "events": events,
        "summary": summary,
        "unknown_before_recovery": before_recovery,
        "recovery": recovery,
    }


def latency_trial(
    path: Path,
    retention: int,
    total: int,
    copies: int,
    delay_ms: int,
    *,
    pressure: bool,
    lock_timeout_s: float = 0.25,
) -> dict:
    ledger = CounterLedger(path)
    for n in range(48):
        ledger.apply(CounterRequest(f"old-{n}", "lab-operator", "current", 1, 1), "current", 0)
    removed = ledger.compact(100, retention)
    archives = sqlite3.connect(path, check_same_thread=False) if pressure else None
    if archives:
        archives.execute("CREATE TABLE archived_payload (body BLOB)")
        archives.commit()

    def history_load():
        batch = [b"synthetic-history" * 64] * 24
        for _ in range(total * 3):
            assert archives is not None
            with archives:
                archives.executemany(
                    "INSERT INTO archived_payload VALUES(?)", ((r,) for r in batch)
                )

    first, duplicate, confirmation, redelivery = [], [], [], []
    deadline_ms = 2.0
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(history_load) if archives else None
        try:
            for n in range(total):
                request = CounterRequest(f"trial-{n}", "lab-operator", "current", 1, 105)
                start = perf_counter_ns()
                outcome = ledger.apply(request, "current", 100, lock_timeout_s=lock_timeout_s)
                first.append(outcome["timings_ms"])
                if outcome["status"] == "REGISTERED":
                    receipt = ledger.result(request.request_id)
                    if receipt:
                        confirmation.append((perf_counter_ns() - start) / 1e6)
                for _ in range(copies):
                    d = ledger.apply(
                        request, "current", 100 + delay_ms / 1000, lock_timeout_s=lock_timeout_s
                    )
                    redelivery.append(d["timings_ms"])
                    if d["status"] == "DUPLICATE":
                        duplicate.append(d["timings_ms"])
        finally:
            if future:
                future.result()
            if archives:
                archives.close()

    def measure(values):
        return percentiles(values) | {
            "max": max(values) if values else None,
            "samples": len(values),
        }

    return {
        "workload": "history-writes"
        if pressure
        else ("concurrent-free" if copies else "single-path"),
        "retention_s": retention,
        "details_compacted": removed,
        "initial_requests": total,
        "duplicate_copies": copies,
        "virtual_duplicate_delay_ms": delay_ms,
        "deadline_ms": deadline_ms,
        "lock_timeout_ms": lock_timeout_s * 1000,
        "over_deadline_fraction": sum(t["elapsed"] > deadline_ms for t in first) / total,
        "first_ms": {
            key: measure([t[key] for t in first if key in t])
            for key in (
                "elapsed",
                "write_lock",
                "identity_lookup",
                "transaction_work",
                "commit",
            )
        },
        "duplicate_ms": measure([t["elapsed"] for t in duplicate]),
        "redelivery_ms": measure([t["elapsed"] for t in redelivery]),
        "confirmed_via_read_ms": measure(confirmation),
        "first_confirmed": len(confirmation),
        "committed_new": ledger.inspect()["counter"] - 48,
        "database_bytes": path.stat().st_size,
        "method": "local_monotonic_sqlite; virtual duplicate scheduling does not sleep",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Private offline counter subprocess")
    parser.add_argument("database", type=Path)
    parser.add_argument("request_json")
    parser.add_argument("fault", choices=["", "crash"])
    args = parser.parse_args()
    print(
        json.dumps(
            CounterLedger(args.database).apply(
                CounterRequest(**json.loads(args.request_json)),
                "current",
                3,
                args.fault,
            )
        )
    )
