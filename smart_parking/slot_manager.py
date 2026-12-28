# -*- coding: utf-8 -*-
"""
Module Phân bổ Ô đỗ & Quản lý Phiên đỗ xe (Mục 8, 9, 10, 12, 13).
Quy tắc:
  - Xe xăng/dầu (GASOLINE/DIESEL): P01 -> P02 -> P03 -> hàng chờ FUEL.
  - Xe điện (ELECTRIC): P04 -> hàng chờ ELECTRIC.
  - Đặt RESERVED nguyên tử trong SQLite transaction BEFORE mở cổng.
  - Chuyển sang OCCUPIED khi camera xác nhận xe vào đúng ô.
  - Cảnh báo nếu xe vào sai ô, KHÔNG tự đổi ô đã cấp nếu chưa được xác nhận.
  - Khi xe ra: giữ hồ sơ vehicles, kết thúc session, giải phóng ô, thúc đẩy hàng chờ FIFO.
"""

import uuid
from typing import Any, Dict, Optional

from smart_parking.db import Database, utc_now_iso
from smart_parking.queue_manager import QueueManager, vehicle_group_for_type


class SlotManager:
    def __init__(self, db: Database, queue_mgr: Optional[QueueManager] = None):
        self.db = db
        self.queue_mgr = queue_mgr or QueueManager(db)

    @staticmethod
    def _preferred_slots(vehicle_type: str):
        vt = (vehicle_type or "").upper()
        if vt in ("GASOLINE", "DIESEL"):
            return ["P01", "P02", "P03"]
        if vt == "ELECTRIC":
            return ["P04"]
        return []

    def reserve_slot_for_vehicle(
        self,
        plate_canonical: str,
        entry_image_path: str = "",
        today_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Kiểm tra đăng ký, loại xe, phiên đang hoạt động, hàng chờ và giữ chỗ nguyên tử (RESERVED).
        """
        with self.db.transaction() as conn:
            veh = conn.execute(
                "SELECT * FROM vehicles WHERE plate_canonical = ?", (plate_canonical,)
            ).fetchone()
            if not veh:
                return {"ok": False, "code": "UNREGISTERED", "reason": f"Biển số {plate_canonical} chưa đăng ký"}

            veh_d = dict(veh)
            valid, reason = self.db.is_vehicle_inspection_valid(veh_d, today_str=today_str)
            if not valid:
                return {"ok": False, "code": "INVALID_VEHICLE", "reason": reason, "vehicle": veh_d}

            active_sess = conn.execute(
                """
                SELECT * FROM parking_sessions
                WHERE vehicle_id = ? AND session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')
                """,
                (veh_d["vehicle_id"],),
            ).fetchone()
            if active_sess:
                return {
                    "ok": False,
                    "code": "ALREADY_IN_PARKING",
                    "reason": f"Xe {veh_d['plate_display']} đang có phiên đỗ {active_sess['session_status']} tại {active_sess['slot_id']}",
                    "session": dict(active_sess),
                    "vehicle": veh_d,
                }

            # Kiểm tra cảnh báo an toàn toàn bãi mức nghiêm trọng (cháy/khói/CO) -> không nhận xe mới
            open_severe = conn.execute(
                """
                SELECT * FROM safety_events
                WHERE resolution_status != 'RESOLVED'
                  AND incident_type IN ('FIRE_WARNING', 'SMOKE_WARNING', 'CO_WARNING')
                LIMIT 1
                """
            ).fetchone()
            if open_severe:
                return {
                    "ok": False,
                    "code": "SAFETY_BLOCK",
                    "reason": f"Hệ thống đang có cảnh báo an toàn {open_severe['incident_type']} tại {open_severe['slot_id']}",
                    "vehicle": veh_d,
                }

            group = vehicle_group_for_type(veh_d["vehicle_type"])
            blocked, head_plate = self.queue_mgr.is_blocked_by_queue(conn, group, plate_canonical)

            preferred = self._preferred_slots(veh_d["vehicle_type"])
            chosen_slot = None
            for sid in preferred:
                srow = conn.execute("SELECT * FROM parking_slots WHERE slot_id = ?", (sid,)).fetchone()
                if srow and srow["status"] == "AVAILABLE" and srow["sensor_status"] == "NORMAL":
                    chosen_slot = sid
                    break

            if chosen_slot is None or blocked:
                # Đưa vào hàng chờ nếu chưa có mặt trong hàng chờ
                existing_q = conn.execute(
                    """
                    SELECT * FROM waiting_queue
                    WHERE plate_canonical = ? AND queue_status IN ('WAITING', 'NOTIFIED')
                    """,
                    (plate_canonical,),
                ).fetchone()
                if not existing_q:
                    qid = f"QUE-{uuid.uuid4().hex[:10].upper()}"
                    conn.execute(
                        """
                        INSERT INTO waiting_queue (queue_id, plate_canonical, vehicle_group, queued_at, queue_status)
                        VALUES (?, ?, ?, ?, 'WAITING')
                        """,
                        (qid, plate_canonical, group, utc_now_iso()),
                    )
                    q_entry = dict(conn.execute("SELECT * FROM waiting_queue WHERE queue_id = ?", (qid,)).fetchone())
                else:
                    q_entry = dict(existing_q)

                msg = (
                    f"Đang ưu tiên xe đầu hàng chờ ({head_plate})"
                    if blocked and chosen_slot is not None
                    else f"Hết ô phù hợp cho nhóm {group} -> đã ghi nhận vào hàng chờ FIFO"
                )
                return {
                    "ok": False,
                    "code": "PARKING_FULL_QUEUED",
                    "reason": msg,
                    "queue_entry": q_entry,
                    "vehicle": veh_d,
                }

            now = utc_now_iso()
            sid_sess = f"SES-{uuid.uuid4().hex[:10].upper()}"
            conn.execute(
                """
                UPDATE parking_slots
                SET status = 'RESERVED', current_plate = ?, updated_at = ?
                WHERE slot_id = ? AND status = 'AVAILABLE'
                """,
                (plate_canonical, now, chosen_slot),
            )
            conn.execute(
                """
                INSERT INTO parking_sessions (
                    session_id, vehicle_id, slot_id, entry_time, exit_time,
                    session_status, entry_image_path, exit_image_path
                ) VALUES (?, ?, ?, ?, '', 'RESERVED', ?, '')
                """,
                (sid_sess, veh_d["vehicle_id"], chosen_slot, now, entry_image_path),
            )
            # Nếu xe thuộc hàng chờ trước đó thì đánh dấu đã vào
            conn.execute(
                """
                UPDATE waiting_queue SET queue_status = 'ENTERED'
                WHERE plate_canonical = ? AND queue_status IN ('WAITING', 'NOTIFIED')
                """,
                (plate_canonical,),
            )
            sess_row = dict(conn.execute("SELECT * FROM parking_sessions WHERE session_id = ?", (sid_sess,)).fetchone())
            return {
                "ok": True,
                "code": "RESERVED",
                "slot_id": chosen_slot,
                "session": sess_row,
                "vehicle": veh_d,
            }

    def confirm_vehicle_in_slot(self, detected_slot_id: str, plate_canonical: Optional[str] = None) -> Dict[str, Any]:
        """
        Camera bãi đỗ xác nhận xe đã vào ổn định trong ô `detected_slot_id`.
        Nếu xe có phiên RESERVED ở ô khác -> cảnh báo đỗ sai ô, KHÔNG tự đổi ô.
        """
        with self.db.transaction() as conn:
            now = utc_now_iso()
            # 1. Tìm phiên đang RESERVED hoặc ACTIVE theo biển số (nếu biết)
            sess = None
            if plate_canonical:
                sess = conn.execute(
                    """
                    SELECT s.*, v.plate_canonical, v.plate_display
                    FROM parking_sessions s
                    JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                    WHERE v.plate_canonical = ? AND s.session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')
                    """,
                    (plate_canonical,),
                ).fetchone()

            # 2. Nếu chưa biết biển số tại ô đó, tìm phiên đang RESERVED tại chính ô detected_slot_id
            if not sess:
                sess = conn.execute(
                    """
                    SELECT s.*, v.plate_canonical, v.plate_display
                    FROM parking_sessions s
                    JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                    WHERE s.slot_id = ? AND s.session_status IN ('RESERVED', 'ACTIVE')
                    """,
                    (detected_slot_id,),
                ).fetchone()

            if not sess:
                # Có xe lạ đỗ vào ô chưa được cấp phép
                srow = conn.execute("SELECT * FROM parking_slots WHERE slot_id = ?", (detected_slot_id,)).fetchone()
                if srow and srow["status"] == "AVAILABLE":
                    conn.execute(
                        "UPDATE parking_slots SET status = 'WARNING', current_plate = ?, updated_at = ? WHERE slot_id = ?",
                        (plate_canonical or "UNKNOWN", now, detected_slot_id),
                    )
                return {
                    "ok": False,
                    "code": "UNASSIGNED_OCCUPANCY",
                    "detected_slot_id": detected_slot_id,
                    "reason": f"Phát hiện xe không có phiên cấp chỗ trong {detected_slot_id}",
                }

            assigned_slot = sess["slot_id"]
            if detected_slot_id != assigned_slot:
                # Xe vào sai ô! Cảnh báo Admin, giữ nguyên slot đã cấp (không tự đổi)
                conn.execute(
                    "UPDATE parking_sessions SET session_status = 'WRONG_SLOT' WHERE session_id = ?",
                    (sess["session_id"],),
                )
                eid = f"SAF-{uuid.uuid4().hex[:10].upper()}"
                conn.execute(
                    """
                    INSERT INTO safety_events (
                        event_id, slot_id, incident_type, sensor_data, alert_level, detected_at, resolution_status, plate_canonical
                    ) VALUES (?, ?, 'WRONG_SLOT', ?, 'WARNING', ?, 'OPEN', ?)
                    """,
                    (
                        eid,
                        detected_slot_id,
                        f"Xe {sess['plate_display']} được cấp {assigned_slot} nhưng đang đỗ tại {detected_slot_id}",
                        now,
                        sess["plate_canonical"],
                    ),
                )
                return {
                    "ok": False,
                    "code": "WRONG_SLOT",
                    "assigned_slot_id": assigned_slot,
                    "detected_slot_id": detected_slot_id,
                    "plate_canonical": sess["plate_canonical"],
                    "plate_display": sess["plate_display"],
                    "reason": f"CẢNH BÁO: Xe {sess['plate_display']} đỗ sai ô {detected_slot_id} (ô đúng: {assigned_slot})",
                }

            # Vào đúng ô -> chuyển RESERVED -> OCCUPIED / ACTIVE
            conn.execute(
                "UPDATE parking_sessions SET session_status = 'ACTIVE' WHERE session_id = ?",
                (sess["session_id"],),
            )
            conn.execute(
                "UPDATE parking_slots SET status = 'OCCUPIED', current_plate = ?, updated_at = ? WHERE slot_id = ?",
                (sess["plate_canonical"], now, assigned_slot),
            )
            return {
                "ok": True,
                "code": "OCCUPIED",
                "slot_id": assigned_slot,
                "plate_canonical": sess["plate_canonical"],
                "plate_display": sess["plate_display"],
            }

    def admin_confirm_wrong_slot_override(self, plate_canonical: str, new_slot_id: Optional[str] = None) -> Dict[str, Any]:
        """Admin xác nhận thủ công chuyển ô hoặc xác nhận lại khi xe đỗ sai ô."""
        with self.db.transaction() as conn:
            sess = conn.execute(
                """
                SELECT s.*, v.plate_canonical, v.vehicle_type
                FROM parking_sessions s
                JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                WHERE v.plate_canonical = ? AND s.session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')
                """,
                (plate_canonical,),
            ).fetchone()
            if not sess:
                return {"ok": False, "reason": "Không tìm thấy phiên đỗ đang hoạt động"}

            target = new_slot_id or sess["slot_id"]
            target_row = conn.execute("SELECT * FROM parking_slots WHERE slot_id = ?", (target,)).fetchone()
            if not target_row:
                return {"ok": False, "reason": f"Ô đỗ không tồn tại: {target}"}

            import json
            allowed = json.loads(target_row["allowed_types"])
            if sess["vehicle_type"] not in allowed:
                return {"ok": False, "reason": f"Không thể chuyển xe {sess['vehicle_type']} vào ô {target} (chỉ cho phép {allowed})"}

            now = utc_now_iso()
            if target != sess["slot_id"]:
                conn.execute(
                    "UPDATE parking_slots SET status = 'AVAILABLE', current_plate = '', updated_at = ? WHERE slot_id = ?",
                    (now, sess["slot_id"]),
                )
            conn.execute(
                "UPDATE parking_sessions SET slot_id = ?, session_status = 'ACTIVE' WHERE session_id = ?",
                (target, sess["session_id"]),
            )
            conn.execute(
                "UPDATE parking_slots SET status = 'OCCUPIED', current_plate = ?, updated_at = ? WHERE slot_id = ?",
                (plate_canonical, now, target),
            )
            return {"ok": True, "slot_id": target, "plate_canonical": plate_canonical}

    def authorize_exit(self, plate_canonical: str) -> Dict[str, Any]:
        """Kiểm tra điều kiện cho phép xe ra (Mục 13) trước khi mở cổng ra."""
        with self.db.read_conn() as conn:
            veh = conn.execute("SELECT * FROM vehicles WHERE plate_canonical = ?", (plate_canonical,)).fetchone()
            if not veh:
                return {"ok": False, "code": "UNKNOWN_VEHICLE", "reason": f"Không tìm thấy hồ sơ xe {plate_canonical}"}
            sess = conn.execute(
                """
                SELECT * FROM parking_sessions
                WHERE vehicle_id = ? AND session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')
                """,
                (veh["vehicle_id"],),
            ).fetchone()
            if not sess:
                return {"ok": False, "code": "NO_ACTIVE_SESSION", "reason": f"Xe {veh['plate_display']} không có phiên đỗ đang hoạt động"}
            return {
                "ok": True,
                "code": "EXIT_AUTHORIZED",
                "vehicle": dict(veh),
                "session": dict(sess),
            }

    def complete_exit(
        self,
        plate_canonical: str,
        vehicle_left_slot_confirmed: bool = True,
        exit_image_path: str = "",
    ) -> Dict[str, Any]:
        """
        Kết thúc phiên đỗ xe, giải phóng ô (CHỈ khi đã xác nhận xe rời ô) & thúc đẩy hàng chờ FIFO.
        Không xóa hồ sơ vehicles (Mục 13).
        """
        if not vehicle_left_slot_confirmed:
            return {
                "ok": False,
                "code": "VEHICLE_STILL_IN_SLOT",
                "reason": "Chưa xác nhận phương tiện đã rời khỏi ô đỗ, không giải phóng ô",
            }

        with self.db.transaction() as conn:
            sess = conn.execute(
                """
                SELECT s.*, v.plate_canonical, v.plate_display, v.vehicle_type
                FROM parking_sessions s
                JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                WHERE v.plate_canonical = ? AND s.session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')
                """,
                (plate_canonical,),
            ).fetchone()
            if not sess:
                return {"ok": False, "code": "NO_ACTIVE_SESSION", "reason": "Không có phiên đỗ đang hoạt động"}

            now = utc_now_iso()
            slot_id = sess["slot_id"]
            conn.execute(
                """
                UPDATE parking_sessions
                SET session_status = 'COMPLETED', exit_time = ?, exit_image_path = ?
                WHERE session_id = ?
                """,
                (now, exit_image_path, sess["session_id"]),
            )
            slot_row = conn.execute("SELECT * FROM parking_slots WHERE slot_id = ?", (slot_id,)).fetchone()
            next_status = "AVAILABLE" if (slot_row and slot_row["sensor_status"] == "NORMAL") else "OUT_OF_SERVICE"
            conn.execute(
                """
                UPDATE parking_slots
                SET status = ?, current_plate = '', updated_at = ?
                WHERE slot_id = ?
                """,
                (next_status, now, slot_id),
            )
            group = vehicle_group_for_type(sess["vehicle_type"])
            promoted = self.queue_mgr.promote_next_in_conn(conn, group) if next_status == "AVAILABLE" else None
            return {
                "ok": True,
                "code": "COMPLETED",
                "slot_id": slot_id,
                "slot_status": next_status,
                "session_id": sess["session_id"],
                "promoted_queue": promoted,
            }
