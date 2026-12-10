"""Durable local FIFO with stable IDs and application-level confirmation."""

import re
import sqlite3
from pathlib import Path
from uuid import UUID


class Journal:
    def __init__(self, path: Path, quotas: dict[str, int]):
        if not quotas or any(
            re.fullmatch(r"[a-z][a-z0-9_]{0,30}", table) is None or limit <= 0
            for table, limit in quotas.items()
        ):
            raise ValueError("Invalid journal channel or quota")
        self.quotas = dict(quotas)
        self.db = sqlite3.connect(path, timeout=3)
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

    def append(self, table: str, identifier: UUID | str, payload: str, *, confirmed=False) -> bool:
        limit = self.quotas[table]
        if len(payload.encode()) > 65536:
            raise ValueError("Journal record exceeds 64 KiB")
        key = str(identifier)
        with self.db:
            existing = self.db.execute(f"SELECT payload FROM {table} WHERE id=?", (key,)).fetchone()
            if existing:
                if existing[0] != payload:
                    raise ValueError("Conflicting journal record")
                return True
            if self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] >= limit:
                removed = self.db.execute(
                    f"DELETE FROM {table} WHERE rowid=(SELECT rowid FROM {table} "
                    "WHERE confirmed=1 ORDER BY rowid LIMIT 1)"
                )
                if not removed.rowcount:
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
