# -*- coding: utf-8 -*-
"""
Module Cơ sở dữ liệu SQLite cho Hệ thống Bãi đỗ xe Đăng kiểm Thông minh (Mục 16).
Đảm bảo nhất quán dữ liệu bằng transaction (BEGIN IMMEDIATE) cho thao tác phân bổ ô & hàng chờ.
"""

from contextlib import contextmanager
import datetime
import json
import os
import sqlite3
import threading
import uuid
from typing import Any, Dict, List, Optional

from smart_parking.config import DB_PATH, SLOTS_DEFINITION, ensure_runtime_dirs
from smart_parking.plate_normalizer import normalize_plate


def utc_now_iso() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Database:
    """Quản lý kết nối SQLite an toàn đa luồng và transaction nguyên tử."""

    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        ensure_runtime_dirs()
        parent = os.path.dirname(os.path.abspath(db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.RLock()
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=10000;")
        return conn

    @contextmanager
    def transaction(self):
        """Transaction BEGIN IMMEDIATE đảm bảo không cấp trùng ô đỗ khi 2 xe vào đồng thời."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                try:
                    conn.execute("ROLLBACK;")
                except Exception:
                    pass
                raise
            finally:
                conn.close()

    @contextmanager
    def read_conn(self):
        with self._lock:
            conn = self._connect()
            try:
                yield conn
            finally:
                conn.close()

    def init_schema(self):
        schema_sql = """
            CREATE TABLE IF NOT EXISTS vehicles (
                vehicle_id TEXT PRIMARY KEY,
                plate_canonical TEXT NOT NULL UNIQUE,
                plate_display TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                vehicle_type TEXT NOT NULL CHECK(vehicle_type IN ('GASOLINE', 'DIESEL', 'ELECTRIC', 'UNKNOWN')),
                inspection_date TEXT NOT NULL,
                inspection_expiry TEXT NOT NULL,
                registration_status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS parking_slots (
                slot_id TEXT PRIMARY KEY,
                allowed_types TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('AVAILABLE', 'RESERVED', 'OCCUPIED', 'WARNING', 'OUT_OF_SERVICE')),
                current_plate TEXT DEFAULT '',
                sensor_status TEXT NOT NULL DEFAULT 'NORMAL',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS parking_sessions (
                session_id TEXT PRIMARY KEY,
                vehicle_id TEXT NOT NULL,
                slot_id TEXT NOT NULL,
                entry_time TEXT NOT NULL,
                exit_time TEXT DEFAULT '',
                session_status TEXT NOT NULL CHECK(session_status IN ('RESERVED', 'ACTIVE', 'COMPLETED', 'CANCELLED', 'WRONG_SLOT')),
                entry_image_path TEXT DEFAULT '',
                exit_image_path TEXT DEFAULT '',
                FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id),
                FOREIGN KEY (slot_id) REFERENCES parking_slots(slot_id)
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_active_vehicle_session
            ON parking_sessions(vehicle_id)
            WHERE session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT');

            CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_active_slot_session
            ON parking_sessions(slot_id)
            WHERE session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT');

            CREATE TABLE IF NOT EXISTS detection_events (
                event_id TEXT PRIMARY KEY,
                camera_id TEXT NOT NULL,
                track_id INTEGER NOT NULL,
                raw_ocr TEXT NOT NULL,
                plate_canonical TEXT NOT NULL,
                confidence REAL NOT NULL,
                detected_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS waiting_queue (
                queue_id TEXT PRIMARY KEY,
                plate_canonical TEXT NOT NULL,
                vehicle_group TEXT NOT NULL CHECK(vehicle_group IN ('FUEL', 'ELECTRIC')),
                queued_at TEXT NOT NULL,
                queue_status TEXT NOT NULL CHECK(queue_status IN ('WAITING', 'NOTIFIED', 'ENTERED', 'CANCELLED'))
            );

            CREATE TABLE IF NOT EXISTS safety_events (
                event_id TEXT PRIMARY KEY,
                slot_id TEXT NOT NULL,
                incident_type TEXT NOT NULL,
                sensor_data TEXT NOT NULL,
                alert_level TEXT NOT NULL,
                detected_at TEXT NOT NULL,
                resolution_status TEXT NOT NULL CHECK(resolution_status IN ('OPEN', 'ACKNOWLEDGED', 'RESOLVED')),
                plate_canonical TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS gate_commands (
                command_id TEXT PRIMARY KEY,
                gate TEXT NOT NULL CHECK(gate IN ('GATE_IN', 'GATE_OUT', 'CHARGER_P04', 'ALARM_BUZZER')),
                action TEXT NOT NULL,
                plate_canonical TEXT DEFAULT '',
                slot_id TEXT DEFAULT '',
                issued_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                ack_status TEXT NOT NULL CHECK(ack_status IN ('PENDING', 'ACKED', 'EXPIRED', 'FAILED')),
                ack_detail TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                phone TEXT DEFAULT '',
                email TEXT DEFAULT '',
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('ADMIN', 'USER')),
                notify_enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('ADMIN', 'USER')),
                issued_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS inspection_history (
                history_id TEXT PRIMARY KEY,
                vehicle_id TEXT NOT NULL,
                inspection_date TEXT NOT NULL,
                inspection_expiry TEXT NOT NULL,
                fee REAL NOT NULL DEFAULT 0,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notifications (
                notif_id TEXT PRIMARY KEY,
                user_id TEXT DEFAULT '',
                plate_canonical TEXT DEFAULT '',
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'INFO',
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                log_id TEXT PRIMARY KEY,
                actor_username TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT DEFAULT '',
                detail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS system_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(schema_sql)
                existing_cols = {
                    r["name"] for r in conn.execute("PRAGMA table_info(vehicles)").fetchall()
                }
                migrations = [
                    ("owner_user_id", "TEXT DEFAULT ''"),
                    ("owner_phone", "TEXT DEFAULT ''"),
                    ("brand", "TEXT DEFAULT ''"),
                    ("model", "TEXT DEFAULT ''"),
                    ("color", "TEXT DEFAULT ''"),
                    ("seats", "INTEGER DEFAULT 4"),
                    ("inspection_fee", "REAL DEFAULT 0"),
                    ("verification_note", "TEXT DEFAULT ''"),
                    ("document_note", "TEXT DEFAULT ''"),
                ]
                for col, col_def in migrations:
                    if col not in existing_cols:
                        conn.execute(f"ALTER TABLE vehicles ADD COLUMN {col} {col_def};")
                safety_cols = {
                    r["name"] for r in conn.execute("PRAGMA table_info(safety_events)").fetchall()
                }
                if "resolution_note" not in safety_cols:
                    conn.execute("ALTER TABLE safety_events ADD COLUMN resolution_note TEXT DEFAULT '';")
            finally:
                conn.close()

        with self.transaction() as conn:
            now = utc_now_iso()
            for s in SLOTS_DEFINITION:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO parking_slots (slot_id, allowed_types, status, current_plate, sensor_status, updated_at)
                    VALUES (?, ?, 'AVAILABLE', '', 'NORMAL', ?)
                    """,
                    (s["slot_id"], json.dumps(s["allowed_types"]), now),
                )

    def health_check(self) -> bool:
        try:
            with self.read_conn() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Vehicles
    # ------------------------------------------------------------------
    def register_vehicle(
        self,
        raw_plate: str,
        owner_name: str,
        vehicle_type: str,
        inspection_date: str,
        inspection_expiry: str,
        registration_status: str = "ACTIVE",
        owner_user_id: str = "",
        owner_phone: str = "",
        brand: str = "",
        model: str = "",
        color: str = "",
        seats: int = 4,
        inspection_fee: float = 0.0,
        verification_note: str = "",
        document_note: str = "",
        allow_duplicate_reject: bool = False,
    ) -> Dict[str, Any]:
        norm = normalize_plate(raw_plate, ocr_confidence=1.0, allow_ocr_fix=False)
        if not norm.valid or not norm.is_car:
            raise ValueError(norm.reason or f"Biển số không hợp lệ cho ô tô: {raw_plate}")
        vtype = (vehicle_type or "").strip().upper()
        if vtype not in ("GASOLINE", "DIESEL", "ELECTRIC"):
            raise ValueError(f"Loại xe phải là GASOLINE, DIESEL hoặc ELECTRIC (nhận: {vehicle_type})")
        owner = (owner_name or "").strip()
        if not owner:
            raise ValueError("Tên chủ xe không được để trống")

        now = utc_now_iso()
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM vehicles WHERE plate_canonical = ?", (norm.canonical,)
            ).fetchone()
            if existing:
                if allow_duplicate_reject:
                    raise ValueError(f"Biển số {norm.display} đã tồn tại trong cơ sở dữ liệu")
                conn.execute(
                    """
                    UPDATE vehicles
                    SET plate_display = ?, owner_name = ?, vehicle_type = ?,
                        inspection_date = ?, inspection_expiry = ?, registration_status = ?,
                        owner_user_id = COALESCE(NULLIF(?, ''), owner_user_id),
                        owner_phone = COALESCE(NULLIF(?, ''), owner_phone),
                        brand = COALESCE(NULLIF(?, ''), brand),
                        model = COALESCE(NULLIF(?, ''), model),
                        color = COALESCE(NULLIF(?, ''), color),
                        seats = ?,
                        inspection_fee = ?,
                        verification_note = COALESCE(NULLIF(?, ''), verification_note),
                        document_note = COALESCE(NULLIF(?, ''), document_note)
                    WHERE plate_canonical = ?
                    """,
                    (
                        norm.display, owner, vtype, inspection_date, inspection_expiry, registration_status,
                        owner_user_id, owner_phone, brand, model, color, int(seats or 4),
                        float(inspection_fee or 0.0), verification_note, document_note, norm.canonical,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM vehicles WHERE plate_canonical = ?", (norm.canonical,)
                ).fetchone()
                return dict(row) | {"updated": True}

            vid = f"VEH-{uuid.uuid4().hex[:10].upper()}"
            conn.execute(
                """
                INSERT INTO vehicles (
                    vehicle_id, plate_canonical, plate_display, owner_name,
                    vehicle_type, inspection_date, inspection_expiry, registration_status, created_at,
                    owner_user_id, owner_phone, brand, model, color, seats, inspection_fee, verification_note, document_note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid, norm.canonical, norm.display, owner, vtype, inspection_date, inspection_expiry,
                    registration_status, now, owner_user_id, owner_phone, brand, model, color,
                    int(seats or 4), float(inspection_fee or 0.0), verification_note, document_note,
                ),
            )
            if inspection_date and inspection_expiry:
                conn.execute(
                    """
                    INSERT INTO inspection_history (history_id, vehicle_id, inspection_date, inspection_expiry, fee, note, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (f"INS-{uuid.uuid4().hex[:10].upper()}", vid, inspection_date, inspection_expiry, float(inspection_fee or 0.0), "Hồ sơ ban đầu", now),
                )
            row = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vid,)).fetchone()
            return dict(row) | {"updated": False}

    def get_vehicle_by_plate(self, raw_or_canonical: str) -> Optional[Dict[str, Any]]:
        norm = normalize_plate(raw_or_canonical, ocr_confidence=1.0, allow_ocr_fix=False)
        canon = norm.canonical
        if not canon:
            return None
        with self.read_conn() as conn:
            row = conn.execute("SELECT * FROM vehicles WHERE plate_canonical = ?", (canon,)).fetchone()
            return dict(row) if row else None

    def list_vehicles(self) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute("SELECT * FROM vehicles ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

    def is_vehicle_inspection_valid(self, vehicle: Dict[str, Any], today_str: Optional[str] = None) -> tuple[bool, str]:
        if not vehicle:
            return False, "Phương tiện chưa được đăng ký"
        if vehicle.get("registration_status") != "ACTIVE":
            return False, f"Trạng thái hồ sơ không hợp lệ: {vehicle.get('registration_status')}"
        if vehicle.get("vehicle_type") not in ("GASOLINE", "DIESEL", "ELECTRIC"):
            return False, f"Loại nhiên liệu chưa xác định: {vehicle.get('vehicle_type')}"
        today = today_str or datetime.date.today().strftime("%Y-%m-%d")
        expiry = str(vehicle.get("inspection_expiry") or "")
        if not expiry or expiry < today:
            return False, f"Hạn đăng kiểm đã hết ({expiry})"
        return True, ""

    # ------------------------------------------------------------------
    # Slots, Sessions, Events
    # ------------------------------------------------------------------
    def list_slots(self) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute("SELECT * FROM parking_slots ORDER BY slot_id ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["allowed_types"] = json.loads(d["allowed_types"])
                out.append(d)
            return out

    def get_active_session_for_plate(self, plate_canonical: str) -> Optional[Dict[str, Any]]:
        with self.read_conn() as conn:
            row = conn.execute(
                """
                SELECT s.*, v.plate_canonical, v.plate_display, v.vehicle_type, v.owner_name
                FROM parking_sessions s
                JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                WHERE v.plate_canonical = ? AND s.session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')
                """,
                (plate_canonical,),
            ).fetchone()
            return dict(row) if row else None

    def list_sessions(self, active_only: bool = False, limit: int = 100) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            where = "WHERE s.session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')" if active_only else ""
            rows = conn.execute(
                f"""
                SELECT s.*, v.plate_canonical, v.plate_display, v.vehicle_type, v.owner_name
                FROM parking_sessions s
                JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                {where}
                ORDER BY s.entry_time DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def log_detection_event(self, camera_id: str, track_id: int, raw_ocr: str, plate_canonical: str, confidence: float) -> str:
        eid = f"DET-{uuid.uuid4().hex[:12].upper()}"
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO detection_events (event_id, camera_id, track_id, raw_ocr, plate_canonical, confidence, detected_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (eid, camera_id, int(track_id), raw_ocr, plate_canonical, float(confidence), utc_now_iso()),
            )
        return eid

    def list_detection_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM detection_events ORDER BY detected_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def list_safety_events(self, open_only: bool = False, limit: int = 50) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            where = "WHERE resolution_status != 'RESOLVED'" if open_only else ""
            rows = conn.execute(
                f"SELECT * FROM safety_events {where} ORDER BY detected_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Extended Admin & User Portal Operations
    # ------------------------------------------------------------------
    def list_vehicles_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM vehicles WHERE owner_user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_vehicle_registration_status(
        self, vehicle_id: str, new_status: str, note: str = ""
    ) -> Optional[Dict[str, Any]]:
        st = (new_status or "").strip().upper()
        if st not in ("PENDING", "ACTIVE", "REJECTED", "NEEDS_INFO", "LOCKED"):
            raise ValueError(f"Trạng thái đăng ký không hợp lệ: {new_status}")
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE vehicles SET registration_status = ?, verification_note = ? WHERE vehicle_id = ?",
                (st, note.strip(), vehicle_id),
            )
            updated = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
            return dict(updated)

    def update_vehicle_details(
        self,
        vehicle_id: str,
        owner_name: Optional[str] = None,
        owner_phone: Optional[str] = None,
        brand: Optional[str] = None,
        model: Optional[str] = None,
        color: Optional[str] = None,
        seats: Optional[int] = None,
        inspection_date: Optional[str] = None,
        inspection_expiry: Optional[str] = None,
        inspection_fee: Optional[float] = None,
        vehicle_type: Optional[str] = None,
        registration_status: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self.transaction() as conn:
            cur = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
            if not cur:
                return None
            cur_d = dict(cur)
            vtype = (vehicle_type or cur_d["vehicle_type"]).upper()
            if vtype not in ("GASOLINE", "DIESEL", "ELECTRIC"):
                raise ValueError(f"Loại xe không hợp lệ: {vtype}")
            conn.execute(
                """
                UPDATE vehicles
                SET owner_name = ?, owner_phone = ?, brand = ?, model = ?, color = ?, seats = ?,
                    inspection_date = ?, inspection_expiry = ?, inspection_fee = ?,
                    vehicle_type = ?, registration_status = ?
                WHERE vehicle_id = ?
                """,
                (
                    (owner_name if owner_name is not None else cur_d["owner_name"]).strip(),
                    (owner_phone if owner_phone is not None else cur_d.get("owner_phone", "")).strip(),
                    (brand if brand is not None else cur_d.get("brand", "")).strip(),
                    (model if model is not None else cur_d.get("model", "")).strip(),
                    (color if color is not None else cur_d.get("color", "")).strip(),
                    int(seats if seats is not None else (cur_d.get("seats") or 4)),
                    inspection_date if inspection_date is not None else cur_d["inspection_date"],
                    inspection_expiry if inspection_expiry is not None else cur_d["inspection_expiry"],
                    float(inspection_fee if inspection_fee is not None else (cur_d.get("inspection_fee") or 0.0)),
                    vtype,
                    registration_status if registration_status is not None else cur_d["registration_status"],
                    vehicle_id,
                ),
            )
            updated = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
            return dict(updated)

    def list_sessions_for_user(self, user_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute(
                """
                SELECT s.*, v.plate_canonical, v.plate_display, v.vehicle_type, v.owner_name
                FROM parking_sessions s
                JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                WHERE v.owner_user_id = ?
                ORDER BY s.entry_time DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def set_slot_maintenance(self, slot_id: str, maintenance: bool) -> Dict[str, Any]:
        """Chuyển ô đỗ sang bảo trì (OUT_OF_SERVICE) chỉ khi không có xe đang đỗ/giữ chỗ."""
        with self.transaction() as conn:
            srow = conn.execute("SELECT * FROM parking_slots WHERE slot_id = ?", (slot_id,)).fetchone()
            if not srow:
                return {"ok": False, "reason": f"Ô đỗ không tồn tại: {slot_id}"}
            if srow["status"] in ("OCCUPIED", "RESERVED") and maintenance:
                return {"ok": False, "reason": f"Không thể bảo trì {slot_id} khi xe {srow['current_plate']} đang sử dụng/giữ chỗ"}
            if not maintenance and srow["sensor_status"] != "NORMAL":
                return {"ok": False, "reason": f"Ô {slot_id} đang có cảnh báo {srow['sensor_status']}, cần xử lý sự cố an toàn trước"}
            new_st = "OUT_OF_SERVICE" if maintenance else "AVAILABLE"
            conn.execute(
                "UPDATE parking_slots SET status = ?, updated_at = ? WHERE slot_id = ?",
                (new_st, utc_now_iso(), slot_id),
            )
            return {"ok": True, "slot_id": slot_id, "status": new_st}

    def list_inspection_history(self, vehicle_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            if vehicle_id:
                rows = conn.execute(
                    "SELECT * FROM inspection_history WHERE vehicle_id = ? ORDER BY created_at DESC",
                    (vehicle_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT h.*, v.plate_display, v.owner_name
                    FROM inspection_history h
                    JOIN vehicles v ON h.vehicle_id = v.vehicle_id
                    ORDER BY h.created_at DESC LIMIT 100
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def create_notification(
        self,
        title: str,
        message: str,
        user_id: str = "",
        plate_canonical: str = "",
        category: str = "INFO",
    ) -> str:
        nid = f"NTF-{uuid.uuid4().hex[:10].upper()}"
        with self.transaction() as conn:
            if not user_id and plate_canonical:
                vrow = conn.execute(
                    "SELECT owner_user_id FROM vehicles WHERE plate_canonical = ?", (plate_canonical,)
                ).fetchone()
                if vrow and vrow["owner_user_id"]:
                    user_id = vrow["owner_user_id"]
            conn.execute(
                """
                INSERT INTO notifications (notif_id, user_id, plate_canonical, title, message, category, is_read, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (nid, user_id, plate_canonical, title, message, category, utc_now_iso()),
            )
        return nid

    def list_notifications_for_user(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT n.*
                FROM notifications n
                LEFT JOIN vehicles v ON n.plate_canonical = v.plate_canonical AND n.plate_canonical != ''
                WHERE n.user_id = ? OR v.owner_user_id = ?
                ORDER BY n.created_at DESC
                LIMIT ?
                """,
                (user_id, user_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_notification_read(self, notif_id: str, user_id: str) -> bool:
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE notifications SET is_read = 1
                WHERE notif_id = ? AND (
                    user_id = ? OR plate_canonical IN (SELECT plate_canonical FROM vehicles WHERE owner_user_id = ?)
                )
                """,
                (notif_id, user_id, user_id),
            )
            return cur.rowcount > 0

    def log_audit(self, actor_username: str, actor_role: str, action: str, target: str = "", detail: str = ""):
        lid = f"AUD-{uuid.uuid4().hex[:10].upper()}"
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (log_id, actor_username, actor_role, action, target, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (lid, actor_username, actor_role, action, target, detail, utc_now_iso()),
            )

    def list_audit_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    def get_analytics(self) -> Dict[str, Any]:
        """Thống kê dữ liệu thực tế trực tiếp từ SQLite (không tạo số liệu giả)."""
        today = datetime.date.today().strftime("%Y-%m-%d")
        with self.read_conn() as conn:
            today_entries = conn.execute(
                "SELECT COUNT(*) AS c FROM parking_sessions WHERE substr(entry_time, 1, 10) = ?", (today,)
            ).fetchone()["c"]
            today_exits = conn.execute(
                "SELECT COUNT(*) AS c FROM parking_sessions WHERE substr(exit_time, 1, 10) = ?", (today,)
            ).fetchone()["c"]

            daily_rows = conn.execute(
                """
                SELECT substr(entry_time, 1, 10) AS day, COUNT(*) AS entries,
                       SUM(CASE WHEN exit_time != '' THEN 1 ELSE 0 END) AS exits
                FROM parking_sessions
                GROUP BY substr(entry_time, 1, 10)
                ORDER BY day DESC LIMIT 14
                """
            ).fetchall()

            hour_rows = conn.execute(
                """
                SELECT substr(entry_time, 12, 2) AS hour, COUNT(*) AS count
                FROM parking_sessions
                GROUP BY substr(entry_time, 12, 2)
                ORDER BY hour ASC
                """
            ).fetchall()

            type_rows = conn.execute(
                """
                SELECT v.vehicle_type, COUNT(*) AS count
                FROM parking_sessions s
                JOIN vehicles v ON s.vehicle_id = v.vehicle_id
                GROUP BY v.vehicle_type
                """
            ).fetchall()

            completed_rows = conn.execute(
                "SELECT entry_time, exit_time FROM parking_sessions WHERE session_status = 'COMPLETED' AND exit_time != ''"
            ).fetchall()

            durations_min = []
            for r in completed_rows:
                try:
                    t1 = datetime.datetime.strptime(r["entry_time"], "%Y-%m-%d %H:%M:%S")
                    t2 = datetime.datetime.strptime(r["exit_time"], "%Y-%m-%d %H:%M:%S")
                    durations_min.append(max(0.0, (t2 - t1).total_seconds() / 60.0))
                except Exception:
                    pass

            safety_count = conn.execute("SELECT COUNT(*) AS c FROM safety_events").fetchone()["c"]
            det_total = conn.execute("SELECT COUNT(*) AS c FROM detection_events").fetchone()["c"]
            det_valid = conn.execute(
                "SELECT COUNT(*) AS c FROM detection_events WHERE plate_canonical != '' AND confidence >= 0.78"
            ).fetchone()["c"]

        return {
            "today_entries": today_entries,
            "today_exits": today_exits,
            "daily_traffic": [dict(r) for r in reversed(daily_rows)],
            "hourly_traffic": [dict(r) for r in hour_rows],
            "vehicle_type_breakdown": [dict(r) for r in type_rows],
            "avg_duration_minutes": round(sum(durations_min) / len(durations_min), 1) if durations_min else 0.0,
            "total_safety_events": safety_count,
            "detection_total": det_total,
            "detection_success_rate": round((det_valid / det_total) * 100.0, 1) if det_total else 0.0,
        }

    def get_settings_dict(self) -> Dict[str, Any]:
        with self.read_conn() as conn:
            rows = conn.execute("SELECT key, value FROM system_settings").fetchall()
        out = {}
        for r in rows:
            try:
                out[r["key"]] = json.loads(r["value"])
            except Exception:
                out[r["key"]] = r["value"]
        return out

    def save_settings_dict(self, data: Dict[str, Any]):
        with self.transaction() as conn:
            for k, v in data.items():
                conn.execute(
                    "INSERT OR REPLACE INTO system_settings (key, value) VALUES (?, ?)",
                    (str(k), json.dumps(v, ensure_ascii=False)),
                )

    def delete_vehicle(self, vehicle_id: str) -> Dict[str, Any]:
        with self.transaction() as conn:
            v = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
            if not v:
                return {"ok": False, "reason": "Không tìm thấy phương tiện"}
            active = conn.execute(
                "SELECT 1 FROM parking_sessions WHERE vehicle_id = ? AND session_status IN ('RESERVED', 'ACTIVE', 'WRONG_SLOT')",
                (vehicle_id,),
            ).fetchone()
            if active:
                return {"ok": False, "reason": f"Không thể xóa xe {v['plate_display']} khi đang có phiên gửi xe trong bãi"}
            conn.execute("DELETE FROM parking_sessions WHERE vehicle_id = ?", (vehicle_id,))
            conn.execute("DELETE FROM vehicles WHERE vehicle_id = ?", (vehicle_id,))
            return {"ok": True, "plate_canonical": v["plate_canonical"]}

    def renew_inspection(
        self, vehicle_id: str, inspection_date: str, inspection_expiry: str, fee: float = 0.0, note: str = ""
    ) -> Optional[Dict[str, Any]]:
        now = utc_now_iso()
        with self.transaction() as conn:
            v = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
            if not v:
                return None
            conn.execute(
                "UPDATE vehicles SET inspection_date = ?, inspection_expiry = ?, inspection_fee = ? WHERE vehicle_id = ?",
                (inspection_date, inspection_expiry, float(fee or 0.0), vehicle_id),
            )
            conn.execute(
                """
                INSERT INTO inspection_history (history_id, vehicle_id, inspection_date, inspection_expiry, fee, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (f"INS-{uuid.uuid4().hex[:10].upper()}", vehicle_id, inspection_date, inspection_expiry, float(fee or 0.0), note or "Gia hạn đăng kiểm", now),
            )
            updated = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
            return dict(updated)

    def cancel_queue_entry(self, queue_id: str) -> bool:
        with self.transaction() as conn:
            cur = conn.execute(
                "UPDATE waiting_queue SET queue_status = 'CANCELLED' WHERE queue_id = ? AND queue_status IN ('WAITING', 'NOTIFIED')",
                (queue_id,),
            )
            return cur.rowcount > 0

    def mark_all_notifications_read(self, user_id: str) -> int:
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE notifications SET is_read = 1
                WHERE is_read = 0 AND (
                    user_id = ? OR plate_canonical IN (SELECT plate_canonical FROM vehicles WHERE owner_user_id = ?)
                )
                """,
                (user_id, user_id),
            )
            return cur.rowcount
