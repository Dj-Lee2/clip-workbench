"""Small local SQLite store. Every transaction uses its own connection."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any


DEFAULT_PRESETS = [
    {"id": "clean", "name": "깔끔한 설명", "description": "여백을 살린 세로 화면과 흰 자막", "background": "#172131", "title_color": "#FFFFFF", "caption_color": "#FFFFFF", "accent": "#4E82B7", "caption_y": 0.81, "font_size": 42, "fit": "contain"},
    {"id": "focus", "name": "화면에 집중", "description": "세로 화면을 채우고 자막을 아래에 배치", "background": "#202830", "title_color": "#FFFFFF", "caption_color": "#FFFFFF", "accent": "#568E91", "caption_y": 0.84, "font_size": 40, "fit": "cover"},
    {"id": "note", "name": "짧은 기록", "description": "차분한 바탕과 노란 강조 자막", "background": "#252B36", "title_color": "#FFFFFF", "caption_color": "#FFE4A0", "accent": "#C69C51", "caption_y": 0.77, "font_size": 44, "fit": "contain"},
]


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ("assets", "jobs", "tmp"):
            (self.root / name).mkdir(exist_ok=True)
        self.db = self.root / "workspace.sqlite3"
        with self.connect() as cx:
            cx.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS library (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS observations (
                    video_id TEXT NOT NULL REFERENCES library(id) ON DELETE CASCADE,
                    collected_at TEXT NOT NULL, view_count INTEGER,
                    PRIMARY KEY(video_id,collected_at)
                );
                CREATE TABLE IF NOT EXISTS assets (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS presets (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            for preset in DEFAULT_PRESETS:
                cx.execute("INSERT OR IGNORE INTO presets VALUES (?,?)", (preset["id"], encode(preset)))

    @contextmanager
    def connect(self):
        cx = sqlite3.connect(self.db, timeout=15)
        try:
            cx.execute("PRAGMA foreign_keys=ON")
            with cx:
                yield cx
        finally:
            cx.close()

    def _get(self, table: str, key: str):
        if table not in {"library", "assets", "jobs", "presets"}:
            raise ValueError("Unknown store")
        with self.connect() as cx:
            row = cx.execute(f"SELECT data FROM {table} WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def _save(self, table: str, value: dict):
        if table not in {"library", "assets", "jobs", "presets"}:
            raise ValueError("Unknown store")
        with self.connect() as cx:
            cx.execute(f"INSERT INTO {table} VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (value["id"], encode(value)))
        return value

    def _list(self, table: str):
        if table not in {"library", "assets", "jobs", "presets"}:
            raise ValueError("Unknown store")
        with self.connect() as cx:
            rows = cx.execute(f"SELECT data FROM {table} ORDER BY rowid DESC").fetchall()
        return [json.loads(r[0]) for r in rows]

    def save_video(self, value: dict):
        with self.connect() as cx:
            cx.execute("INSERT INTO library VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (value["id"], encode(value)))
            cx.execute("INSERT OR REPLACE INTO observations VALUES (?,?,?)", (value["id"], value["collected_at"], value.get("view_count")))
            cx.execute("DELETE FROM observations WHERE video_id=? AND collected_at NOT IN (SELECT collected_at FROM observations WHERE video_id=? ORDER BY collected_at DESC LIMIT 200)", (value["id"], value["id"]))
        return value

    def library(self):
        return self._list("library")

    def video(self, video_id: str):
        return self._get("library", video_id)

    def history(self, video_id: str):
        with self.connect() as cx:
            rows = cx.execute("SELECT collected_at, view_count FROM observations WHERE video_id=? ORDER BY collected_at", (video_id,)).fetchall()
        return [{"collected_at": row[0], "view_count": row[1]} for row in rows]

    def remove_video(self, video_id: str):
        with self.connect() as cx:
            cx.execute("DELETE FROM library WHERE id=?", (video_id,))

    def save_asset(self, value: dict):
        return self._save("assets", value)

    def asset(self, asset_id: str):
        return self._get("assets", asset_id)

    def assets(self):
        return self._list("assets")

    def remove_asset(self, asset_id: str) -> bool:
        with self.connect() as cx:
            return cx.execute("DELETE FROM assets WHERE id=?", (asset_id,)).rowcount == 1

    def save_job(self, value: dict):
        return self._save("jobs", value)

    def job(self, job_id: str):
        return self._get("jobs", job_id)

    def jobs(self):
        return self._list("jobs")

    def remove_job(self, job_id: str) -> bool:
        with self.connect() as cx:
            return cx.execute("DELETE FROM jobs WHERE id=?", (job_id,)).rowcount == 1

    def interrupt_jobs(self):
        for job in self.jobs():
            if job.get("status") in {"queued", "running"}:
                job.update(status="failed", message="이전 실행이 종료되었습니다.", error="앱이 종료되어 작업을 마치지 못했습니다. 새 작업을 만들어 주세요.")
                self.save_job(job)

    def presets(self):
        return list(reversed(self._list("presets")))

    def preset(self, preset_id: str):
        return self._get("presets", preset_id)

    def save_preset(self, value: dict):
        return self._save("presets", value)

    def create_preset(self, value: dict):
        # The cap check and insert share a write transaction even in local mode.
        with self.connect() as cx:
            cx.execute("BEGIN IMMEDIATE")
            if cx.execute("SELECT COUNT(*) FROM presets").fetchone()[0] >= 100:
                return None
            cx.execute("INSERT INTO presets VALUES (?,?)", (value["id"], encode(value)))
        return value

    def update_preset(self, value: dict) -> bool:
        # UPDATE only: a stale edit must never recreate a deleted preset.
        with self.connect() as cx:
            cursor = cx.execute("UPDATE presets SET data=? WHERE id=?", (encode(value), value["id"]))
            return cursor.rowcount == 1

    def remove_preset(self, preset_id: str) -> bool:
        # Jobs hold their own immutable-at-creation preset snapshot.
        with self.connect() as cx:
            cursor = cx.execute("DELETE FROM presets WHERE id=?", (preset_id,))
            return cursor.rowcount == 1

    _UNSET = object()

    def setting(self, key: str, value: Any = _UNSET):
        with self.connect() as cx:
            if value is not self._UNSET:
                cx.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, encode(value)))
                return value
            row = cx.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None
