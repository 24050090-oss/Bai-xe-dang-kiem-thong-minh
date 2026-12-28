# -*- coding: utf-8 -*-
"""
Module Giám sát An toàn & Giao tiếp ESP32-S3 (Mục 14 & 15):
  - Giám sát lửa, khói, CO và lỗi điện trạm sạc P04.
  - Quản lý lệnh điều khiển cổng/còi/ngắt sạc với command_id duy nhất, TTL, ACK và chống thực hiện trùng.
  - Cơ chế Watchdog khi mất kết nối ESP32-S3: chặn mở cổng vào mới, duy trì lối thoát an toàn.
"""

import json
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from smart_parking.db import Database, utc_now_iso


class SafetyMonitor:
    """Giám sát cảm biến lửa, khói, khí CO và trạm sạc điện P04."""

    def __init__(self, db: Database, smoke_threshold: float = 300.0, co_threshold: float = 50.0):
        self.db = db
        self.smoke_threshold = float(smoke_threshold)
        self.co_threshold = float(co_threshold)

    def ingest_telemetry(
        self,
        slot_id: str,
        fire_detected: bool = False,
        smoke_ppm: float = 0.0,
        co_ppm: float = 0.0,
        ev_electrical_fault: bool = False,
        sensor_online: bool = True,
    ) -> Dict[str, Any]:
        """Xử lý dữ liệu cảm biến cho ô đỗ; kích hoạt cảnh báo, ngừng cấp ô & ngắt sạc P04 khi có sự cố."""
        incident_type = "NORMAL"
        alert_level = "INFO"

        if not sensor_online:
            incident_type = "SENSOR_OFFLINE"
            alert_level = "WARNING"
        elif fire_detected:
            incident_type = "FIRE_WARNING"
            alert_level = "CRITICAL"
        elif float(smoke_ppm) >= self.smoke_threshold:
            incident_type = "SMOKE_WARNING"
            alert_level = "CRITICAL"
        elif float(co_ppm) >= self.co_threshold:
            incident_type = "CO_WARNING"
            alert_level = "CRITICAL"
        elif slot_id == "P04" and ev_electrical_fault:
            incident_type = "ELECTRICAL_FAULT"
            alert_level = "CRITICAL"

        sensor_payload = {
            "fire_detected": bool(fire_detected),
            "smoke_ppm": float(smoke_ppm),
            "co_ppm": float(co_ppm),
            "ev_electrical_fault": bool(ev_electrical_fault),
            "sensor_online": bool(sensor_online),
        }
        now = utc_now_iso()

        with self.db.transaction() as conn:
            srow = conn.execute("SELECT * FROM parking_slots WHERE slot_id = ?", (slot_id,)).fetchone()
            if not srow:
                return {"ok": False, "reason": f"Ô đỗ không tồn tại: {slot_id}"}

            if incident_type == "NORMAL":
                # Không tự động mở lại ô đang gặp sự cố nếu còn safety_event chưa RESOLVED (Mục 14)
                open_evt = conn.execute(
                    "SELECT * FROM safety_events WHERE slot_id = ? AND resolution_status != 'RESOLVED' LIMIT 1",
                    (slot_id,),
                ).fetchone()
                if open_evt:
                    return {
                        "ok": True,
                        "incident_type": open_evt["incident_type"],
                        "locked_until_admin_resolve": True,
                        "slot_id": slot_id,
                    }
                conn.execute(
                    "UPDATE parking_slots SET sensor_status = 'NORMAL', updated_at = ? WHERE slot_id = ?",
                    (now, slot_id),
                )
                return {"ok": True, "incident_type": "NORMAL", "slot_id": slot_id}

            # Khi có sự cố -> lưu safety_events, ngừng cấp ô (OUT_OF_SERVICE hoặc WARNING), giữ nguyên plate liên quan
            eid = f"SAF-{uuid.uuid4().hex[:10].upper()}"
            plate = srow["current_plate"] or ""
            conn.execute(
                """
                INSERT INTO safety_events (
                    event_id, slot_id, incident_type, sensor_data, alert_level, detected_at, resolution_status, plate_canonical
                ) VALUES (?, ?, ?, ?, ?, ?, 'OPEN', ?)
                """,
                (eid, slot_id, incident_type, json.dumps(sensor_payload), alert_level, now, plate),
            )
            new_slot_status = "OUT_OF_SERVICE" if incident_type in (
                "FIRE_WARNING", "SMOKE_WARNING", "CO_WARNING", "ELECTRICAL_FAULT"
            ) else "WARNING"
            conn.execute(
                """
                UPDATE parking_slots
                SET sensor_status = ?, status = ?, updated_at = ?
                WHERE slot_id = ?
                """,
                (incident_type, new_slot_status, now, slot_id),
            )

        return {
            "ok": True,
            "event_id": eid,
            "slot_id": slot_id,
            "incident_type": incident_type,
            "alert_level": alert_level,
            "plate_canonical": plate,
            "cut_ev_charger": (slot_id == "P04" and incident_type in ("ELECTRICAL_FAULT", "FIRE_WARNING", "SMOKE_WARNING", "CO_WARNING")),
            "trigger_buzzer": incident_type in ("FIRE_WARNING", "SMOKE_WARNING", "CO_WARNING", "ELECTRICAL_FAULT"),
        }

    def resolve_event(self, event_id: str, action: str = "RESOLVED", restore_slot: bool = True, resolution_note: str = "") -> Dict[str, Any]:
        """Admin xác nhận đã xử lý sự cố -> mới cho phép mở lại ô đỗ (Mục 14)."""
        act = action.upper()
        if act not in ("ACKNOWLEDGED", "RESOLVED"):
            return {"ok": False, "reason": "Trạng thái xử lý phải là ACKNOWLEDGED hoặc RESOLVED"}
        with self.db.transaction() as conn:
            evt = conn.execute("SELECT * FROM safety_events WHERE event_id = ?", (event_id,)).fetchone()
            if not evt:
                return {"ok": False, "reason": "Không tìm thấy sự cố"}
            conn.execute(
                "UPDATE safety_events SET resolution_status = ?, resolution_note = ? WHERE event_id = ?",
                (act, (resolution_note or "").strip(), event_id),
            )
            if act == "RESOLVED" and restore_slot:
                rem = conn.execute(
                    "SELECT COUNT(*) AS c FROM safety_events WHERE slot_id = ? AND resolution_status != 'RESOLVED'",
                    (evt["slot_id"],),
                ).fetchone()["c"]
                if rem == 0:
                    srow = conn.execute("SELECT * FROM parking_slots WHERE slot_id = ?", (evt["slot_id"],)).fetchone()
                    next_status = "OCCUPIED" if (srow and srow["current_plate"]) else "AVAILABLE"
                    conn.execute(
                        "UPDATE parking_slots SET sensor_status = 'NORMAL', status = ?, updated_at = ? WHERE slot_id = ?",
                        (next_status, utc_now_iso(), evt["slot_id"]),
                    )
        return {"ok": True, "event_id": event_id, "resolution_status": act}


class ESP32Controller:
    """
    Điều phối giao tiếp với ESP32-S3 (REST / MQTT / Serial):
      - Watchdog heartbeat.
      - Lệnh có command_id, TTL, ACK, chống thực thi trùng.
    """

    def __init__(self, db: Database, heartbeat_timeout_sec: float = 10.0, command_ttl_sec: float = 15.0):
        self.db = db
        self.heartbeat_timeout_sec = float(heartbeat_timeout_sec)
        self.command_ttl_sec = float(command_ttl_sec)
        self._lock = threading.RLock()
        self.last_heartbeat_ts: float = 0.0
        self.gate_system_healthy: bool = True
        self.relay_health: Dict[str, bool] = {"GATE_IN": True, "GATE_OUT": True, "CHARGER_P04": True}
        self.ev_charger_enabled: bool = True
        self.buzzer_active: bool = False
        self.lcd_line1: str = "CK-HTTM SMART PARK"
        self.lcd_line2: str = "READY"
        self.ip_address: str = "192.168.1.150"
        self.wifi_connected: bool = False
        self.mqtt_connected: bool = False
        self.firmware_version: str = "v1.2.0-s3"
        self.co_calibrated: bool = False
        self.last_telemetry: Dict[str, Any] = {}

    def record_heartbeat(
        self,
        gate_healthy: bool = True,
        relay_health: Optional[Dict[str, bool]] = None,
        ip_address: Optional[str] = None,
        wifi_connected: Optional[bool] = None,
        mqtt_connected: Optional[bool] = None,
        firmware_version: Optional[str] = None,
    ):
        with self._lock:
            self.last_heartbeat_ts = time.time()
            self.gate_system_healthy = bool(gate_healthy)
            if relay_health:
                self.relay_health.update({k: bool(v) for k, v in relay_health.items()})
            if ip_address:
                self.ip_address = str(ip_address)
            if wifi_connected is not None:
                self.wifi_connected = bool(wifi_connected)
            if mqtt_connected is not None:
                self.mqtt_connected = bool(mqtt_connected)
            if firmware_version:
                self.firmware_version = str(firmware_version)

    def mark_disconnected(self):
        with self._lock:
            self.last_heartbeat_ts = 0.0

    def is_connected(self) -> bool:
        with self._lock:
            if self.last_heartbeat_ts <= 0:
                return False
            return (time.time() - self.last_heartbeat_ts) <= self.heartbeat_timeout_sec

    def can_operate_gate(self, gate: str) -> tuple[bool, str]:
        if not self.is_connected():
            return False, "ESP32-S3 mất kết nối (heartbeat timeout)"
        with self._lock:
            if not self.gate_system_healthy:
                return False, "Hệ thống điều khiển cổng đang báo lỗi"
            if not self.relay_health.get(gate, True):
                return False, f"Relay {gate} không phản hồi"
        return True, ""

    def issue_command(
        self,
        gate: str,
        action: str,
        plate_canonical: str = "",
        slot_id: str = "",
        ttl_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        now_ts = time.time()
        ttl = float(ttl_sec or self.command_ttl_sec)
        cmd_id = f"CMD-{uuid.uuid4().hex[:12].upper()}"
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO gate_commands (
                    command_id, gate, action, plate_canonical, slot_id, issued_at, expires_at, ack_status, ack_detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', '')
                """,
                (cmd_id, gate, action, plate_canonical, slot_id, now_ts, now_ts + ttl),
            )
        if gate == "CHARGER_P04":
            self.ev_charger_enabled = (action != "CUT_POWER")
        elif gate == "ALARM_BUZZER":
            self.buzzer_active = (action == "ON")
        elif gate in ("GATE_IN", "GATE_OUT") and action == "OPEN":
            self.lcd_line1 = f"{plate_canonical or 'XE'} -> {slot_id or gate}"
            self.lcd_line2 = f"{gate}: MO CONG"
        return {
            "command_id": cmd_id,
            "gate": gate,
            "action": action,
            "plate_canonical": plate_canonical,
            "slot_id": slot_id,
            "issued_at": now_ts,
            "expires_at": now_ts + ttl,
        }

    def fetch_pending_commands(self) -> List[Dict[str, Any]]:
        """ESP32-S3 gọi để lấy lệnh còn hiệu lực; lệnh quá TTL tự động đánh dấu EXPIRED."""
        now_ts = time.time()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE gate_commands SET ack_status = 'EXPIRED' WHERE ack_status = 'PENDING' AND expires_at < ?",
                (now_ts,),
            )
            rows = conn.execute(
                "SELECT * FROM gate_commands WHERE ack_status = 'PENDING' ORDER BY issued_at ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def ack_command(self, command_id: str, success: bool = True, detail: str = "") -> Dict[str, Any]:
        """Xác nhận ACK từ ESP32-S3. Không thực hiện lại lệnh đã ACKED/EXPIRED."""
        now_ts = time.time()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM gate_commands WHERE command_id = ?", (command_id,)).fetchone()
            if not row:
                return {"ok": False, "code": "NOT_FOUND", "reason": "Mã lệnh không tồn tại"}
            if row["ack_status"] != "PENDING":
                return {
                    "ok": False,
                    "code": "ALREADY_PROCESSED",
                    "ack_status": row["ack_status"],
                    "reason": f"Lệnh {command_id} đã ở trạng thái {row['ack_status']}, từ chối thực hiện lại",
                }
            if now_ts > row["expires_at"]:
                conn.execute(
                    "UPDATE gate_commands SET ack_status = 'EXPIRED', ack_detail = 'TTL expired' WHERE command_id = ?",
                    (command_id,),
                )
                return {"ok": False, "code": "EXPIRED", "reason": "Lệnh đã hết thời gian hiệu lực"}

            new_status = "ACKED" if success else "FAILED"
            conn.execute(
                "UPDATE gate_commands SET ack_status = ?, ack_detail = ? WHERE command_id = ?",
                (new_status, detail, command_id),
            )
            if not success and row["gate"] in ("GATE_IN", "GATE_OUT"):
                with self._lock:
                    self.relay_health[row["gate"]] = False
            return {"ok": True, "command_id": command_id, "ack_status": new_status}

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "connected": self.is_connected(),
                "last_heartbeat_ts": self.last_heartbeat_ts,
                "gate_system_healthy": self.gate_system_healthy,
                "relay_health": dict(self.relay_health),
                "ev_charger_enabled": self.ev_charger_enabled,
                "buzzer_active": self.buzzer_active,
                "lcd_line1": self.lcd_line1,
                "lcd_line2": self.lcd_line2,
                "ip_address": self.ip_address,
                "wifi_connected": self.wifi_connected or self.is_connected(),
                "mqtt_connected": self.mqtt_connected,
                "firmware_version": self.firmware_version,
                "co_calibrated": self.co_calibrated,
                "last_telemetry": dict(self.last_telemetry),
            }
