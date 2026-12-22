"""Durable local FIFO with stable IDs and application-level confirmation."""

import re
import sqlite3
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

MAX_RECORD_BYTES = 65536


class Journal:
    def __init__(self, path: Path, quotas: dict[str, int], *, timeout: float = 3):
        if not quotas or any(
            re.fullmatch(r"[a-z][a-z0-9_]{0,30}", table) is None or limit <= 0
            for table, limit in quotas.items()
        ):
            raise ValueError("Invalid journal channel or quota")
        self.quotas = dict(quotas)
        self.db = sqlite3.connect(path, timeout=timeout)
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            with self.db:
                for table in quotas:
                    self.db.execute(
                        f"CREATE TABLE IF NOT EXISTS {table} ("
                        "id TEXT PRIMARY KEY, payload TEXT NOT NULL, confirmed INT NOT NULL DEFAULT 0)"
                    )
                    self.db.execute(
                        f"CREATE INDEX IF NOT EXISTS {table}_pending ON {table}(confirmed)"
                    )
        except sqlite3.Error:
            self.db.close()
            raise

    def next_incarnation(self) -> int:
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS incarnation (counter INTEGER NOT NULL)")
            self.db.execute(
                "INSERT INTO incarnation SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM incarnation)"
            )
            return int(
                self.db.execute(
                    "UPDATE incarnation SET counter=counter+1 RETURNING counter"
                ).fetchone()[0]
            )

    def append(
        self,
        table: str,
        identifier: UUID | str,
        payload: str,
        *,
        confirmed=False,
        retention_before: str | None = None,
    ) -> bool:
        limit = self.quotas[table]
        if len(payload.encode()) > MAX_RECORD_BYTES:
            raise ValueError("Journal record exceeds 64 KiB")
        key = str(identifier)
        with nullcontext() if self.db.in_transaction else self.db:
            existing = self.db.execute(f"SELECT payload FROM {table} WHERE id=?", (key,)).fetchone()
            if existing:
                if existing[0] != payload:
                    raise ValueError("Conflicting journal record")
                return True
            to_remove = self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] - limit + 1
            if to_remove > 0:
                retention = "AND stored_at <= ?" if retention_before is not None else ""
                params = (
                    (retention_before, to_remove) if retention_before is not None else (to_remove,)
                )
                eligible = f"SELECT rowid FROM {table} WHERE confirmed=1 {retention} ORDER BY rowid LIMIT ?"
                # A lowered quota can require removing more than one row. If there
                # are too few eligible rows, leave the entire old archive intact.
                self.db.execute(
                    f"WITH eligible AS MATERIALIZED ({eligible}) DELETE FROM {table} "
                    "WHERE rowid IN eligible AND (SELECT count(*) FROM eligible) = ?",
                    (*params, to_remove),
                )
                # SQLite reports -1 for a DELETE with a CTE; changes() counts that statement.
                if self.db.execute("SELECT changes()").fetchone()[0] != to_remove:
                    return False
            self.db.execute(
                f"INSERT INTO {table}(id,payload,confirmed) VALUES (?,?,?)",
                (key, payload, int(confirmed)),
            )
        return True

    def confirm(self, identifier: UUID | str) -> None:
        with self.db:
            for table in self.quotas:
                self.db.execute(f"UPDATE {table} SET confirmed=1 WHERE id=?", (str(identifier),))

    def records(self, table: str, limit: int, *, pending=False) -> list[tuple[str, str]]:
        if table not in self.quotas or not 1 <= limit <= 1000:
            raise ValueError("Invalid journal query")
        if pending:
            sql = f"SELECT id,payload FROM {table} WHERE confirmed=0 ORDER BY rowid LIMIT ?"
        else:
            sql = f"SELECT id,payload FROM {table} ORDER BY rowid DESC LIMIT ?"
        return self.db.execute(sql, (limit,)).fetchall()

    def backlog(self) -> int:
        return sum(
            self.db.execute(f"SELECT count(*) FROM {table} WHERE confirmed=0").fetchone()[0]
            for table in self.quotas
        )

    def check(self) -> bool:
        return self.db.execute("PRAGMA quick_check").fetchall() == [("ok",)]

    def close(self) -> None:
        self.db.close()


class RuntimeJournal(Journal):
    """Add archive policy and accounting to the existing standalone events table."""

    def __init__(self, path: Path, quota: int, min_retention: int):
        super().__init__(path, {"events": quota}, timeout=0.075)
        self.path = path
        self.min_retention = min_retention
        try:
            with self.db:
                self.db.execute("PRAGMA wal_autocheckpoint=128")
                self.db.execute("PRAGMA journal_size_limit=1048576")
                columns = {row[1] for row in self.db.execute("PRAGMA table_info(events)")}
                for name in ("stored_at", "route"):
                    if name not in columns:
                        self.db.execute(f"ALTER TABLE events ADD COLUMN {name} TEXT")
                # Older records retain their identity and payload. Give them a conservative
                # retention floor starting at migration when one was not recorded before.
                self.db.execute(
                    "UPDATE events SET stored_at=? WHERE stored_at IS NULL",
                    (datetime.now(UTC).isoformat(),),
                )
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS runtime_stats ("
                    "name TEXT PRIMARY KEY, value INTEGER NOT NULL)"
                )
        except sqlite3.Error:
            self.close()
            raise

    def write(self, key: str, payload: str, route: str, now: str) -> bool:
        cutoff = (
            (datetime.fromisoformat(now) - timedelta(seconds=self.min_retention)).isoformat()
            if self.min_retention
            else None
        )
        with self.db:
            # Acquire the write transaction before reading the count. The ACK connection
            # may also write, but never deletes or inserts events.
            self.db.execute("BEGIN IMMEDIATE")
            if not self.append(
                "events", key, payload, confirmed=route != "mqtt", retention_before=cutoff
            ):
                return False
            self.db.execute("UPDATE events SET route=?, stored_at=? WHERE id=?", (route, now, key))
            self.db.execute(
                "INSERT INTO runtime_stats VALUES ('last_write_ms', ?) "
                "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                (int(datetime.fromisoformat(now).timestamp() * 1000),),
            )
        return True

    def add_counts(self, counts: dict[str, int]) -> None:
        with nullcontext() if self.db.in_transaction else self.db:
            self.db.executemany(
                "INSERT INTO runtime_stats VALUES (?, ?) "
                "ON CONFLICT(name) DO UPDATE SET value=value+excluded.value",
                counts.items(),
            )

    def expire_confirmed(self, days: int, now: datetime) -> int:
        cutoff = (
            now - max(timedelta(days=days), timedelta(seconds=self.min_retention))
        ).isoformat()
        with self.db:
            deleted = self.db.execute(
                "DELETE FROM events WHERE rowid IN (SELECT rowid FROM events "
                "WHERE confirmed=1 AND stored_at<? ORDER BY rowid LIMIT 256)",
                (cutoff,),
            ).rowcount
            if deleted:
                self.add_counts({"expired_by_retention": deleted})
                self.db.execute(
                    "INSERT INTO runtime_stats VALUES ('last_expiration_ms', ?) "
                    "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                    (int(now.timestamp() * 1000),),
                )
            return deleted

    def stats(self) -> dict:
        total, pending, local, archived, legacy = self.db.execute(
            "SELECT count(*), count(CASE WHEN NOT confirmed THEN 1 END), "
            "count(CASE WHEN route IN ('local', 'oversize') THEN 1 END), "
            "count(CASE WHEN route='mqtt' AND confirmed THEN 1 END), "
            "count(CASE WHEN route IS NULL AND confirmed THEN 1 END) FROM events"
        ).fetchone()
        counts = dict(self.db.execute("SELECT name,value FROM runtime_stats"))
        last = counts.pop("last_write_ms", None)
        oldest = self.db.execute(
            "SELECT stored_at FROM events WHERE confirmed=0 ORDER BY rowid LIMIT 1"
        ).fetchone()

        def size(path: Path) -> int:
            try:
                return path.stat().st_size
            except FileNotFoundError:
                return 0

        return {
            "records": total,
            "pending": pending,
            "oldest_pending_at": oldest[0] if oldest else None,
            "local_retained": local,
            "archive_confirmed": archived,
            "legacy_unclassified": legacy,
            "db_bytes": size(self.path),
            "wal_bytes": size(self.path.with_name(self.path.name + "-wal")),
            "counters": counts,
            "last_persisted_at": datetime.fromtimestamp(last / 1000, UTC).isoformat()
            if last is not None
            else None,
        }
