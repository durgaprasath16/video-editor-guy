"""SQLite persistence layer for NLE projects, uploaded media assets, and render history."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DB_PATH
from .models import TimelineProject


def _conn(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    with _conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS media_assets (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                path TEXT NOT NULL,
                duration REAL DEFAULT 0.0,
                width INTEGER DEFAULT 0,
                height INTEGER DEFAULT 0,
                fps REAL DEFAULT 0.0,
                has_audio INTEGER DEFAULT 0,
                thumb_path TEXT,
                meta_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS render_history (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                output_path TEXT NOT NULL,
                qc_score REAL,
                qc_json TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )


def save_project(project: TimelineProject, db_path: Path = DB_PATH) -> TimelineProject:
    init_db(db_path)
    project.updated_at = datetime.now(timezone.utc).isoformat()
    payload = project.model_dump_json()
    with _conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, data_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                data_json=excluded.data_json,
                updated_at=excluded.updated_at
            """,
            (project.id, project.name, payload, project.created_at, project.updated_at),
        )
    return project


def get_project(project_id: str, db_path: Path = DB_PATH) -> TimelineProject | None:
    init_db(db_path)
    with _conn(db_path) as conn:
        row = conn.execute("SELECT data_json FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not row:
        return None
    return TimelineProject.model_validate_json(row["data_json"])


def list_projects(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    with _conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, name, data_json, created_at, updated_at FROM projects ORDER BY updated_at DESC"
        ).fetchall()
    out = []
    for r in rows:
        data = json.loads(r["data_json"])
        out.append(
            {
                "id": r["id"],
                "name": r["name"],
                "aspect_ratio": data.get("aspect_ratio", "16:9"),
                "clip_count": len(data.get("video_clips", [])),
                "last_render_path": data.get("last_render_path"),
                "last_qc_score": (data.get("last_qc_report") or {}).get("total_score"),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
        )
    return out


def delete_project(project_id: str, db_path: Path = DB_PATH) -> bool:
    init_db(db_path)
    with _conn(db_path) as conn:
        cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    return cur.rowcount > 0


def save_media_asset(asset: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    init_db(db_path)
    now = datetime.now(timezone.utc).isoformat()
    asset.setdefault("created_at", now)
    with _conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (id, name, kind, path, duration, width, height, fps, has_audio, thumb_path, meta_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name,
                duration=excluded.duration,
                width=excluded.width,
                height=excluded.height,
                fps=excluded.fps,
                has_audio=excluded.has_audio,
                thumb_path=excluded.thumb_path,
                meta_json=excluded.meta_json
            """,
            (
                asset["id"],
                asset["name"],
                asset["kind"],
                asset["path"],
                float(asset.get("duration", 0.0)),
                int(asset.get("width", 0)),
                int(asset.get("height", 0)),
                float(asset.get("fps", 0.0)),
                1 if asset.get("has_audio") else 0,
                asset.get("thumb_path"),
                json.dumps(asset.get("meta", {})),
                asset["created_at"],
            ),
        )
    return asset


def list_media_assets(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    init_db(db_path)
    with _conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM media_assets ORDER BY created_at DESC").fetchall()
    result = []
    for r in rows:
        item = dict(r)
        item["has_audio"] = bool(item["has_audio"])
        item["meta"] = json.loads(item.pop("meta_json") or "{}")
        if Path(item["path"]).exists():
            result.append(item)
    return result


def get_media_asset(asset_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    init_db(db_path)
    with _conn(db_path) as conn:
        row = conn.execute("SELECT * FROM media_assets WHERE id = ?", (asset_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["has_audio"] = bool(item["has_audio"])
    item["meta"] = json.loads(item.pop("meta_json") or "{}")
    return item


def record_render(
    render_id: str,
    project_id: str,
    output_path: str,
    status: str,
    qc_report: dict[str, Any] | None = None,
    db_path: Path = DB_PATH,
) -> None:
    init_db(db_path)
    now = datetime.now(timezone.utc).isoformat()
    with _conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO render_history (id, project_id, output_path, qc_score, qc_json, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                render_id,
                project_id,
                output_path,
                (qc_report or {}).get("total_score"),
                json.dumps(qc_report) if qc_report else None,
                status,
                now,
            ),
        )
