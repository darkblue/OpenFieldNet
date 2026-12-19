"""Local catalogue, read leases, and restartable retirement of sealed sessions."""

import fcntl
import heapq
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import gnss_store as journal

SESSION = re.compile(r"session-[a-f0-9]{32}")
LIMIT = 4
ARCHIVE_STATES = {"LOCAL_ONLY", "PARTIAL_ARCHIVE", "ARCHIVED_UNVERIFIED", "ARCHIVED_VERIFIED"}


@contextmanager
def lease(folder: Path, *, exclusive: bool = False) -> Iterator[None]:
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_NB | (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH))
        if not os.path.samestat(folder.lstat(), os.fstat(fd)):
            raise FileNotFoundError("session was retired")
        yield
    finally:
        os.close(fd)


def close_time(folder: Path, summary: dict) -> datetime:
    if stamp := summary.get("ended_at") or summary.get("observed_at"):
        stamp = datetime.fromisoformat(stamp)
        if stamp.tzinfo is not None:
            return stamp
    return datetime.fromtimestamp((folder / "summary.json").stat().st_mtime, UTC)


def session_info(folder: Path, fmt: journal.JournalFormat) -> dict:
    summary_path = folder / "summary.json"
    meta = journal.read(folder / "session.json")
    summary = journal.read(summary_path) if summary_path.exists() else {}
    protection = folder / "protection.json"
    marking = journal.read(protection) if protection.exists() else {}
    tags = marking.get("tags", [])
    protected = marking.get("protected") is True
    marker = folder / "archive.json"
    archive = journal.read(marker).get("state") if marker.exists() else "LOCAL_ONLY"
    archive = archive if archive in ARCHIVE_STATES else "ARCHIVED_UNVERIFIED"
    files = [p for p in folder.iterdir() if p.is_file() and not p.is_symlink()]
    started = datetime.fromisoformat(meta["started_at"])
    ended = close_time(folder, summary) if summary else None
    return {
        "session_id": folder.name,
        "node_id": meta.get("node_id"),
        "device_id": meta.get("receiver_id"),
        "experiment_id": meta.get("experiment_id"),
        "protocol": fmt.name,
        "source": meta.get("source"),
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat() if ended else None,
        "duration_s": (ended - started).total_seconds() if ended and ended >= started else None,
        "version": meta.get("version"),
        "build": meta.get("build"),
        "config_sha256": meta.get("config_sha256"),
        "boot_id": meta.get("boot_id"),
        "time_basis": "HOST_MONOTONIC_AND_UTC",
        "state": summary.get("state", "ACTIVE"),
        "integrity": "UNVERIFIED",
        "archive_state": "PROTECTED" if protected or tags else archive,
        "protected": protected,
        "tags": tags,
        "rows": summary.get("indexed"),
        "raw_bytes": sum(
            p.stat().st_size for p in files if p.suffix in (fmt.extension, ".partial")
        ),
        "time_index_bytes": sum(p.stat().st_size for p in files if p.suffix == ".idx"),
        "session_bytes": sum(p.stat().st_size for p in files),
        "drops": summary.get("dropped_bytes"),
    }


def catalogue(root: Path, fmt: journal.JournalFormat) -> Iterator[dict]:
    for folder in (root / "sessions").glob("session-*"):
        if not SESSION.fullmatch(folder.name) or folder.is_symlink():
            continue
        try:
            with lease(folder):
                yield session_info(folder, fmt)
        except (OSError, ValueError, KeyError, TypeError):
            yield {"session_id": folder.name, "state": "UNKNOWN", "session_bytes": 0}


def storage_metrics(root: Path, fmt: journal.JournalFormat) -> dict:
    raw = index = count = 0
    oldest = newest = None
    for entry in catalogue(root, fmt):
        raw += entry.get("raw_bytes", 0)
        index += entry.get("time_index_bytes", 0)
        count += 1
        if start := entry.get("started_at"):
            oldest = min(oldest or start, start)
        if end := entry.get("ended_at"):
            newest = max(newest or end, end)
    path = root / f"{fmt.name}.db"
    db = file_bytes(path) + file_bytes(path.with_name(path.name + "-wal"))
    disk = shutil.disk_usage(root)
    return {
        "disk_total_bytes": disk.total,
        "disk_free_bytes": disk.free,
        "raw_bytes": raw,
        "sqlite_wal_bytes": db,
        "time_index_bytes": index,
        "index_to_raw_ratio": (db + index) / raw if raw else None,
        "session_count": count,
        "oldest_session_start": oldest,
        "newest_session_end": newest,
    }


def file_bytes(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


class Retention:
    def __init__(self, root: Path, fmt: journal.JournalFormat, config: dict):
        self.root = root
        self.fmt = fmt
        self.config = config
        self.audit = root / "retention"
        self.quarantine = root / "retired"

    def policy(self) -> dict:
        return {
            name: self.config.get(name, default)
            for name, default in (
                ("retention_days", 30),
                ("auto_delete", False),
                ("max_history_mib", 0),
                ("min_free_mib", 1024),
                ("warning_free_mib", 0),
                ("reclaim_trigger_mib", 0),
                ("reclaim_target_mib", 0),
                ("allow_early_eviction", False),
                ("cleanup_interval_s", 300),
                ("protect_tagged_sessions", True),
            )
        }

    def record_policy(self, policy: dict):
        state = self.audit / "policy.json"
        previous = journal.read(state) if state.exists() else {}
        if previous.get("policy") == policy:
            return
        journal.private_directory(self.audit, create=True)
        entry = {
            "operation": "POLICY",
            "protocol": self.fmt.name,
            "observed_at": journal.now(),
            "previous": previous.get("policy"),
            "policy": policy,
        }
        journal.save(self.audit / f"policy-{time.time_ns()}.json", entry)
        journal.save(state, entry)

    def footprint(self) -> int:
        return sum(
            s["session_bytes"] for s in catalogue(self.root, self.fmt)
        ) + journal.index_bytes(self.root, self.fmt)

    def plan(self, now: datetime, free_bytes: int) -> dict:
        policy = self.policy()
        cutoff = now - timedelta(days=policy["retention_days"])
        used = journal.index_bytes(self.root, self.fmt)

        def eligible():
            nonlocal used
            for entry in catalogue(self.root, self.fmt):
                used += entry["session_bytes"]
                if (
                    entry["state"] == "SEALED"
                    and entry["ended_at"]
                    and not entry["protected"]
                    and not (entry["tags"] and policy["protect_tagged_sessions"])
                ):
                    ended = datetime.fromisoformat(entry["ended_at"])
                    if ended <= cutoff or policy["allow_early_eviction"]:
                        yield ended, entry["session_id"], entry

        ordered = heapq.nsmallest(LIMIT, eligible(), key=lambda item: item[:2])
        floor = max(policy["min_free_mib"], policy["reclaim_trigger_mib"]) * journal.MIB
        cap = policy["max_history_mib"] * journal.MIB
        pressure = free_bytes <= floor or bool(cap and used >= cap)
        target = max(floor + 1, policy["reclaim_target_mib"] * journal.MIB)
        need = max(0, target - free_bytes, used - cap + 1 if cap and used >= cap else 0)
        candidates = []
        for ended, _, item in ordered:
            expired = ended <= cutoff
            if expired or (pressure and need > 0 and policy["allow_early_eviction"]):
                candidates.append(item | {"reason": "AGE" if expired else "PRESSURE"})
                need -= item["session_bytes"]
                if len(candidates) == LIMIT:
                    break
        warning = (
            policy["warning_free_mib"] and free_bytes <= policy["warning_free_mib"] * journal.MIB
        )
        return {
            "state": "PRESSURE" if pressure else "WARNING" if warning else "READY",
            "policy": policy,
            "free_bytes": free_bytes,
            "history_bytes": used,
            "candidates": candidates,
            "reclaimable_file_bytes": sum(s["session_bytes"] for s in candidates),
        }

    def finish(self, receipt: Path, note: dict) -> dict:
        name = note["session_id"]
        if not SESSION.fullmatch(name) or receipt.name != name + ".json":
            raise ValueError("invalid retirement receipt")
        retired = self.quarantine / name
        source = self.root / "sessions" / name
        if source.exists() or source.is_symlink():
            return note | {"result": "RETRY_REQUIRED"}
        with closing(journal.connect(self.root, self.fmt)) as db, db:
            db.execute("DELETE FROM frames WHERE session=?", (name,))
        if retired.exists():
            journal.private_directory(retired)
            shutil.rmtree(retired)
            journal.syncdir(self.quarantine)
        retired_note = note | {"result": "EXPIRED", "completed_at": journal.now()}
        journal.save(receipt, retired_note)
        return retired_note

    def retire(self, item: dict) -> dict:
        name = item["session_id"]
        if not SESSION.fullmatch(name):
            raise ValueError("invalid session ID")
        folder = self.root / "sessions" / name
        with lease(folder, exclusive=True):
            live = session_info(folder, self.fmt)
            if (
                live["state"] != "SEALED"
                or live["protected"]
                or (self.policy()["protect_tagged_sessions"] and live["tags"])
            ):
                raise ValueError("session no longer eligible")
            if any(p.is_symlink() for p in folder.iterdir()) or not journal.verify(
                folder, self.fmt
            ):
                raise ValueError("unverified session files")
            journal.private_directory(self.audit, create=True)
            journal.private_directory(self.quarantine, create=True)
            receipt = self.audit / (name + ".json")
            note = {
                "session_id": name,
                "node_id": live["node_id"],
                "protocol": self.fmt.name,
                "started_at": live["started_at"],
                "ended_at": live["ended_at"],
                "reason": item["reason"],
                "bytes": live["session_bytes"],
                "result": "PENDING",
                "requested_at": journal.now(),
            }
            journal.save(receipt, note)
            folder.rename(self.quarantine / name)
            journal.syncdir(folder.parent)
            journal.syncdir(self.quarantine)
            return self.finish(receipt, note)

    def cycle(self, approved: str | None = None) -> dict:
        summary = self.plan(datetime.now(UTC), shutil.disk_usage(self.root).free)
        policy = summary["policy"]
        self.record_policy(policy)
        results = []
        if self.audit.exists():
            for receipt in self.audit.glob("session-*.json"):
                try:
                    note = journal.read(receipt)
                    source = self.root / "sessions" / receipt.stem
                    if note["result"] == "PENDING" and not os.path.lexists(source):
                        results.append(self.finish(receipt, note))
                except (OSError, ValueError, KeyError, sqlite3.Error):
                    results.append({"session_id": receipt.stem, "result": "RETRY_REQUIRED"})
                if len(results) >= LIMIT:
                    break
        if not policy["auto_delete"] and approved is None:
            return summary | {"results": results}
        candidates = summary["candidates"]
        if approved is not None:
            candidates = [item for item in candidates if item["session_id"] == approved]
            if not candidates:
                raise ValueError("approve an eligible session from the current dry run")
        for item in candidates[: LIMIT - len(results)]:
            try:
                results.append(self.retire(item))
            except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
                results.append(
                    {
                        "session_id": item["session_id"],
                        "result": "SKIPPED"
                        if isinstance(exc, BlockingIOError)
                        else "RETRY_REQUIRED",
                        "error": type(exc).__name__,
                    }
                )
        return summary | {"results": results}
