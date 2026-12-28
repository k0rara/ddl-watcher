"""SQLite persistence for tasks, sent alerts, and platform status."""

from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from .config import DB_PATH
from .models import TaskItem


class Storage:
    """Thread-safe SQLite wrapper for ddl-watcher."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    unique_key TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    raw_id TEXT NOT NULL,
                    course_name TEXT NOT NULL,
                    title TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    deadline TEXT NOT NULL,
                    status TEXT NOT NULL,
                    url TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sent_alerts (
                    unique_key TEXT NOT NULL,
                    threshold_hours INTEGER NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (unique_key, threshold_hours)
                );

                CREATE TABLE IF NOT EXISTS platform_states (
                    platform TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    last_checked TEXT NOT NULL,
                    message TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS courses (
                    course_key TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    course_name TEXT NOT NULL,
                    selected INTEGER NOT NULL DEFAULT 1
                );
                """
            )

    def upsert_platform_tasks(self, platform: str, items: list[TaskItem]) -> None:
        """Replace/update tasks for a platform."""
        now_iso = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            seen_keys: list[str] = []
            for item in items:
                seen_keys.append(item.unique_key)
                conn.execute(
                    """
                    INSERT INTO tasks (
                        unique_key, platform, raw_id, course_name, title,
                        task_type, deadline, status, url, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(unique_key) DO UPDATE SET
                        course_name = excluded.course_name,
                        title = excluded.title,
                        task_type = excluded.task_type,
                        deadline = excluded.deadline,
                        status = excluded.status,
                        url = excluded.url,
                        updated_at = excluded.updated_at
                    """,
                    (
                        item.unique_key,
                        item.platform,
                        item.raw_id,
                        item.course_name,
                        item.title,
                        item.task_type,
                        item.deadline.isoformat(timespec="seconds"),
                        item.status,
                        item.url,
                        now_iso,
                    ),
                )
            if seen_keys:
                placeholders = ",".join("?" for _ in seen_keys)
                conn.execute(
                    f"DELETE FROM tasks WHERE platform = ? AND unique_key NOT IN ({placeholders})",
                    [platform, *seen_keys],
                )
            else:
                conn.execute("DELETE FROM tasks WHERE platform = ?", (platform,))

    def list_tasks(self) -> list[dict]:
        """Return all stored tasks ordered by deadline ascending."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tasks ORDER BY deadline ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def has_alert_sent(self, unique_key: str, threshold_hours: int) -> bool:
        """Check whether a specific threshold alert was already sent."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM sent_alerts WHERE unique_key = ? AND threshold_hours = ?",
                (unique_key, threshold_hours),
            ).fetchone()
        return row is not None

    def mark_alert_sent(self, unique_key: str, threshold_hours: int) -> None:
        """Record that a threshold alert has been sent."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO sent_alerts (unique_key, threshold_hours, sent_at)
                VALUES (?, ?, ?)
                """,
                (unique_key, threshold_hours, datetime.now().isoformat(timespec="seconds")),
            )

    def set_platform_state(self, platform: str, status: str, message: str = "") -> None:
        """Update latest fetch status for a platform."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO platform_states (platform, status, last_checked, message)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(platform) DO UPDATE SET
                    status = excluded.status,
                    last_checked = excluded.last_checked,
                    message = excluded.message
                """,
                (platform, status, datetime.now().isoformat(timespec="seconds"), message),
            )

    def get_platform_states(self) -> dict[str, dict]:
        """Return latest status dictionary keyed by platform id."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM platform_states").fetchall()
        return {r["platform"]: dict(r) for r in rows}

    def sync_courses_from_tasks(self, platform: str, course_names: set[str]) -> None:
        """Register newly discovered courses as selected by default."""
        with self._connect() as conn:
            if platform == "xuexitong" and "超星课程" not in course_names:
                conn.execute(
                    "DELETE FROM courses WHERE course_key = 'xuexitong:超星课程'"
                )
            for name in course_names:
                if not name:
                    continue
                key = f"{platform}:{name}"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO courses (course_key, platform, course_name, selected)
                    VALUES (?, ?, ?, 1)
                    """,
                    (key, platform, name),
                )

    def list_courses(self) -> list[dict]:
        """Return all discovered courses ordered by platform and name."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM courses ORDER BY platform ASC, course_name ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_selected_courses(self, selected_keys: set[str]) -> None:
        """Update selection flags for all stored courses."""
        with self._connect() as conn:
            rows = conn.execute("SELECT course_key FROM courses").fetchall()
            for r in rows:
                key = r["course_key"]
                conn.execute(
                    "UPDATE courses SET selected = ? WHERE course_key = ?",
                    (1 if key in selected_keys else 0, key),
                )

    def get_deselected_courses(self) -> set[tuple[str, str]]:
        """Return (platform, course_name) pairs that the user unchecked."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT platform, course_name FROM courses WHERE selected = 0"
            ).fetchall()
        return {(r["platform"], r["course_name"]) for r in rows}
