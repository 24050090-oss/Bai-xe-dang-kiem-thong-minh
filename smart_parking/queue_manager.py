# -*- coding: utf-8 -*-
"""
Module Quản lý Hàng chờ FIFO theo nhóm phương tiện (Mục 10):
  - FUEL: hàng chờ xe xăng / dầu (cho P01, P02, P03).
  - ELECTRIC: hàng chờ xe điện (cho P04).
"""

import uuid
from typing import Any, Dict, List, Optional

from smart_parking.db import Database, utc_now_iso


def vehicle_group_for_type(vehicle_type: str) -> str:
    vt = (vehicle_type or "").upper()
    if vt in ("GASOLINE", "DIESEL"):
        return "FUEL"
    if vt == "ELECTRIC":
        return "ELECTRIC"
    raise ValueError(f"Không xác định được nhóm hàng chờ cho loại xe: {vehicle_type}")


class QueueManager:
    def __init__(self, db: Database):
        self.db = db

    def enqueue(self, plate_canonical: str, vehicle_type: str) -> Dict[str, Any]:
        group = vehicle_group_for_type(vehicle_type)
        with self.db.transaction() as conn:
            existing = conn.execute(
                """
                SELECT * FROM waiting_queue
                WHERE plate_canonical = ? AND queue_status IN ('WAITING', 'NOTIFIED')
                """,
                (plate_canonical,),
            ).fetchone()
            if existing:
                return dict(existing) | {"already_queued": True}

            qid = f"QUE-{uuid.uuid4().hex[:10].upper()}"
            now = utc_now_iso()
            conn.execute(
                """
                INSERT INTO waiting_queue (queue_id, plate_canonical, vehicle_group, queued_at, queue_status)
                VALUES (?, ?, ?, ?, 'WAITING')
                """,
                (qid, plate_canonical, group, now),
            )
            row = conn.execute("SELECT * FROM waiting_queue WHERE queue_id = ?", (qid,)).fetchone()
            return dict(row) | {"already_queued": False}

    def peek_next(self, vehicle_group: str) -> Optional[Dict[str, Any]]:
        with self.db.read_conn() as conn:
            row = conn.execute(
                """
                SELECT * FROM waiting_queue
                WHERE vehicle_group = ? AND queue_status IN ('WAITING', 'NOTIFIED')
                ORDER BY queued_at ASC, rowid ASC
                LIMIT 1
                """,
                (vehicle_group,),
            ).fetchone()
            return dict(row) if row else None

    def promote_next_in_conn(self, conn, vehicle_group: str) -> Optional[Dict[str, Any]]:
        """Đánh dấu xe đầu hàng chờ ở trạng thái NOTIFIED khi có ô trống (trong transaction)."""
        row = conn.execute(
            """
            SELECT * FROM waiting_queue
            WHERE vehicle_group = ? AND queue_status = 'WAITING'
            ORDER BY queued_at ASC, rowid ASC
            LIMIT 1
            """,
            (vehicle_group,),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE waiting_queue SET queue_status = 'NOTIFIED' WHERE queue_id = ?",
            (row["queue_id"],),
        )
        updated = conn.execute("SELECT * FROM waiting_queue WHERE queue_id = ?", (row["queue_id"],)).fetchone()
        return dict(updated)

    def mark_entered(self, plate_canonical: str):
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE waiting_queue SET queue_status = 'ENTERED'
                WHERE plate_canonical = ? AND queue_status IN ('WAITING', 'NOTIFIED')
                """,
                (plate_canonical,),
            )

    def list_queue(self, active_only: bool = True) -> List[Dict[str, Any]]:
        with self.db.read_conn() as conn:
            where = "WHERE queue_status IN ('WAITING', 'NOTIFIED')" if active_only else ""
            rows = conn.execute(
                f"SELECT * FROM waiting_queue {where} ORDER BY queued_at ASC, rowid ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def is_blocked_by_queue(self, conn, vehicle_group: str, plate_canonical: str) -> tuple[bool, Optional[str]]:
        """
        Nếu hàng chờ của nhóm có xe đang đợi/được gọi, chỉ xe đứng đầu hàng chờ mới được vào.
        """
        head = conn.execute(
            """
            SELECT * FROM waiting_queue
            WHERE vehicle_group = ? AND queue_status IN ('WAITING', 'NOTIFIED')
            ORDER BY queued_at ASC, rowid ASC
            LIMIT 1
            """,
            (vehicle_group,),
        ).fetchone()
        if head and head["plate_canonical"] != plate_canonical:
            return True, head["plate_canonical"]
        return False, None
