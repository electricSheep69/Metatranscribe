"""SQLite persistence store for watch-mode job history and deduplication."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from metatranscribe.config import state_db_path


@dataclass(frozen=True)
class JobRecord:
    path: str
    size: int
    mtime_ns: int
    status: str
    attempts: int
    outputs: list[str]
    last_error: str | None
    updated_at: str


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class StateStore:
    """Tracks processed media files so restarts never duplicate work."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or state_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                path TEXT PRIMARY KEY,
                size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                outputs TEXT NOT NULL DEFAULT '[]',
                last_error TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> StateStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def get(self, file_path: Path) -> JobRecord | None:
        row = self._conn.execute(
            "SELECT * FROM jobs WHERE path = ?",
            (str(file_path.expanduser().resolve()),),
        ).fetchone()
        if row is None:
            return None
        return JobRecord(
            path=row["path"],
            size=row["size"],
            mtime_ns=row["mtime_ns"],
            status=row["status"],
            attempts=row["attempts"],
            outputs=json.loads(row["outputs"]),
            last_error=row["last_error"],
            updated_at=row["updated_at"],
        )

    def should_process(
        self,
        file_path: Path,
        *,
        size: int,
        mtime_ns: int,
        retry_failed: bool = False,
    ) -> bool:
        record = self.get(file_path)
        if record is None:
            return True
        if record.size != size or record.mtime_ns != mtime_ns:
            return True
        if record.status == "done":
            return False
        if record.status == "failed":
            return retry_failed
        return True

    def mark_done(
        self,
        file_path: Path,
        *,
        size: int,
        mtime_ns: int,
        outputs: list[Path],
    ) -> None:
        key = str(file_path.expanduser().resolve())
        existing = self.get(file_path)
        attempts = (existing.attempts if existing else 0) + 1
        self._conn.execute(
            """
            INSERT INTO jobs (path, size, mtime_ns, status, attempts, outputs, last_error, updated_at)
            VALUES (?, ?, ?, 'done', ?, ?, NULL, ?)
            ON CONFLICT(path) DO UPDATE SET
                size = excluded.size,
                mtime_ns = excluded.mtime_ns,
                status = 'done',
                attempts = excluded.attempts,
                outputs = excluded.outputs,
                last_error = NULL,
                updated_at = excluded.updated_at
            """,
            (key, size, mtime_ns, attempts, json.dumps([str(p) for p in outputs]), _now_iso()),
        )
        self._conn.commit()

    def mark_failed(
        self,
        file_path: Path,
        *,
        size: int,
        mtime_ns: int,
        error: str,
    ) -> None:
        key = str(file_path.expanduser().resolve())
        existing = self.get(file_path)
        attempts = (existing.attempts if existing else 0) + 1
        self._conn.execute(
            """
            INSERT INTO jobs (path, size, mtime_ns, status, attempts, outputs, last_error, updated_at)
            VALUES (?, ?, ?, 'failed', ?, '[]', ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                size = excluded.size,
                mtime_ns = excluded.mtime_ns,
                status = 'failed',
                attempts = excluded.attempts,
                last_error = excluded.last_error,
                updated_at = excluded.updated_at
            """,
            (key, size, mtime_ns, attempts, error, _now_iso()),
        )
        self._conn.commit()
