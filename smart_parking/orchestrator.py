# -*- coding: utf-8 -*-
"""
Bộ điều phối trung tâm (Orchestrator) kết nối 3 luồng Camera AI, Tracking,
Chuẩn hóa biển số, Database, SlotManager, QueueManager, SafetyMonitor và ESP32Controller.
"""

import os
import threading
import time
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from smart_parking.auth import AuthService
from smart_parking.config import CAPTURE_DIR, load_settings, load_slot_polygons
from smart_parking.db import Database
from smart_parking.plate_normalizer import normalize_plate
from smart_parking.queue_manager import QueueManager
from smart_parking.safety_esp32 import ESP32Controller, SafetyMonitor
from smart_parking.slot_manager import SlotManager
from smart_parking.tracker import ByteTracker, SlotOccupancyEvaluator
from smart_parking.training_manager import TrainingManager
from smart_parking.vision import CameraChannel, VisionEngine


class SmartParkingOrchestrator:
    def __init__(self, db_path: Optional[str] = None, settings: Optional[Dict] = None):
        self.settings = settings or load_settings()
        self.db = Database(db_path) if db_path else Database()
        self.settings.update(self.db.get_settings_dict())
        self.auth = AuthService(self.db)
        self.training_mgr = TrainingManager()
        self.shadow_mode: bool = bool(self.settings.get("shadow_mode", False))
        self.state_version = 1
        self.queue_mgr = QueueManager(self.db)
        self.slot_mgr = SlotManager(self.db, self.queue_mgr)
        self.safety_mon = SafetyMonitor(
            self.db,
            smoke_threshold=self.settings["smoke_ppm_threshold"],
            co_threshold=self.settings["co_ppm_threshold"],
        )
        self.esp32 = ESP32Controller(
            self.db,
            heartbeat_timeout_sec=self.settings["esp32_heartbeat_timeout_seconds"],
            command_ttl_sec=self.settings["gate_command_ttl_seconds"],
        )
        self.vision = VisionEngine()
        self.polygons = load_slot_polygons()

        self.cameras = {
            "GATE_IN": CameraChannel("GATE_IN", "Camera Cổng Vào", timeout_sec=self.settings["camera_timeout_seconds"]),
            "GATE_OUT": CameraChannel("GATE_OUT", "Camera Cổng Ra", timeout_sec=self.settings["camera_timeout_seconds"]),
            "PARKING_LOT": CameraChannel("PARKING_LOT", "Camera Giám Sát Bãi (4 Ô)", timeout_sec=self.settings["camera_timeout_seconds"]),
        }

        self.trackers = {
            "GATE_IN": ByteTracker(high_thresh=0.40, low_thresh=0.15),
            "GATE_OUT": ByteTracker(high_thresh=0.40, low_thresh=0.15),
            "PARKING_LOT": ByteTracker(high_thresh=0.35, low_thresh=0.12),
        }
        for tr in self.trackers.values():
            tr.plate_consensus.min_frames = self.settings["entry_confirm_frames"]
            tr.plate_consensus.min_conf = self.settings["ocr_confidence_threshold"]

        self.slot_evaluator = SlotOccupancyEvaluator(
            self.polygons,
            min_overlap=self.settings["slot_roi_min_overlap"],
            occupy_frames=self.settings["slot_occupy_confirm_frames"],
            vacate_frames=self.settings["slot_vacate_confirm_frames"],
            min_dwell_sec=self.settings["slot_min_dwell_seconds"],
        )
        self._lock = threading.Lock()
        self._gate_in_opened_tracks: set = set()
        self._gate_out_opened_tracks: set = set()

    def _save_capture(self, camera_id: str, plate_canonical: str, frame: Optional[np.ndarray]) -> str:
        if frame is None or frame.size == 0:
            return ""
        os.makedirs(CAPTURE_DIR, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        fname = f"{camera_id}_{plate_canonical or 'UNKNOWN'}_{ts}.jpg"
        fpath = os.path.join(CAPTURE_DIR, fname)
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if ok:
            buf.tofile(fpath)
            return fpath
        return ""

    @staticmethod
    def _associate_plates_to_tracks(tracks, plates) -> Dict[int, Dict]:
        """Ghép mỗi biển số vào đúng Track ID phương tiện chứa nó (không gán chéo giữa các xe)."""
        mapping = {}
        used_plates = set()
        for t in tracks:
            tx1, ty1, tx2, ty2 = t.bbox
            best_idx = None
            best_score = -1.0
            for idx, p in enumerate(plates):
                if idx in used_plates:
                    continue
                px1, py1, px2, py2 = p["bbox"]
                pcx, pcy = (px1 + px2) / 2.0, (py1 + py2) / 2.0
                if tx1 <= pcx <= tx2 and ty1 <= pcy <= ty2:
                    sc = float(p.get("ocr_conf") or p.get("det_conf") or 0.0)
                    if sc > best_score:
                        best_score = sc
                        best_idx = idx
            if best_idx is not None:
                used_plates.add(best_idx)
                mapping[t.track_id] = plates[best_idx]
        return mapping

    def _draw_annotated_frame(self, camera_id: str, frame: np.ndarray, tracks, plates, slot_states=None) -> bytes:
        vis = frame.copy()
        H, W = vis.shape[:2]

        if camera_id == "PARKING_LOT":
            slots_db = {s["slot_id"]: s for s in self.db.list_slots()}
            for sid, pts in self.polygons.items():
                poly_px = np.array([[int(x * W), int(y * H)] for x, y in pts], dtype=np.int32)
                sdb = slots_db.get(sid, {})
                st = sdb.get("status", "AVAILABLE")
                col = (34, 197, 94) if st == "AVAILABLE" else (245, 158, 11) if st == "RESERVED" else (59, 130, 246) if st == "OCCUPIED" else (239, 68, 68)
                cv2.polylines(vis, [poly_px], True, col, 2)
                cx = int(sum(p[0] for p in pts) / len(pts) * W)
                cy = int(sum(p[1] for p in pts) / len(pts) * H)
                cv2.putText(vis, f"{sid} [{st}]", (max(5, cx - 55), max(20, cy)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)

        for t in tracks:
            x1, y1, x2, y2 = t.bbox
            px1, py1, px2, py2 = int(x1 * W), int(y1 * H), int(x2 * W), int(y2 * H)
            cv2.rectangle(vis, (px1, py1), (px2, py2), (248, 189, 56), 2)
            plate_txt = t.confirmed_plate_display or "CHUA XAC DINH"
            if t.plate_occluded:
                plate_txt += " [BI CHE KHUAT]"
            lbl = f"Track {t.track_id:02d} | {plate_txt}"
            if t.assigned_slot:
                lbl += f" | {t.assigned_slot}"
            cv2.putText(vis, lbl, (px1, max(22, py1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (248, 189, 56), 2)

        for p in plates:
            x1, y1, x2, y2 = p["bbox"]
            px1, py1, px2, py2 = int(x1 * W), int(y1 * H), int(x2 * W), int(y2 * H)
            cv2.rectangle(vis, (px1, py1), (px2, py2), (34, 197, 94), 2)
            disp = (p.get("normalized") or {}).get("display") or p.get("raw_ocr") or "PLATE"
            conf = int(float(p.get("ocr_conf") or p.get("det_conf") or 0.0) * 100)
            cv2.putText(vis, f"{disp} ({conf}%)", (px1, min(H - 6, py2 + 18)), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (74, 222, 128), 2)

        ok, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        return buf.tobytes() if ok else b""

    # ------------------------------------------------------------------
    # CỔNG VÀO (Mục 6 & 7)
    # ------------------------------------------------------------------
    def process_gate_in_frame(self, frame: np.ndarray, today_str: Optional[str] = None) -> Dict[str, Any]:
        cam = self.cameras["GATE_IN"]
        cam.push_frame(frame)
        return self.evaluate_gate_in(frame, today_str=today_str)

    def evaluate_gate_in(
        self,
        frame: np.ndarray,
        today_str: Optional[str] = None,
        detections_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        cam = self.cameras["GATE_IN"]
        if not cam.is_healthy():
            return {"gate_action": "HOLD_CLOSED", "code": "CAMERA_OFFLINE", "reason": "Camera cổng vào mất kết nối"}
        if not self.db.health_check():
            return {"gate_action": "HOLD_CLOSED", "code": "DB_OFFLINE", "reason": "Cơ sở dữ liệu không phản hồi"}

        det = detections_override if detections_override is not None else self.vision.detect_vehicles_and_plates(frame)
        tracks = self.trackers["GATE_IN"].update(det["vehicles"])
        plate_map = self._associate_plates_to_tracks(tracks, det["plates"])

        decisions = []
        for t in tracks:
            p = plate_map.get(t.track_id)
            raw_ocr = p.get("raw_ocr", "") if p else ""
            ocr_conf = float(p.get("ocr_conf", 0.0)) if p else 0.0
            consensus = self.trackers["GATE_IN"].attach_plate_observation(t.track_id, raw_ocr, ocr_conf, plate_visible=(p is not None))
            if raw_ocr:
                self.db.log_detection_event("GATE_IN", t.track_id, raw_ocr, consensus.get("canonical", ""), ocr_conf)

            if not consensus.get("confirmed"):
                decisions.append({"track_id": t.track_id, "gate_action": "HOLD_CLOSED", "code": consensus["status"], "reason": consensus["reason"], "consensus": consensus})
                continue

            canon = consensus["canonical"]
            if t.track_id in self._gate_in_opened_tracks:
                decisions.append({"track_id": t.track_id, "gate_action": "ALREADY_OPENED_FOR_TRACK", "plate_canonical": canon, "slot_id": t.assigned_slot})
                continue

            esp_ok, esp_reason = self.esp32.can_operate_gate("GATE_IN")
            if not esp_ok:
                decisions.append({"track_id": t.track_id, "gate_action": "HOLD_CLOSED", "code": "ESP32_UNAVAILABLE", "reason": esp_reason, "plate_canonical": canon})
                continue

            if self.shadow_mode:
                # Shadow Mode: kiểm tra điều kiện mà không giữ chỗ cứng & không gửi lệnh relay thật
                veh_s = self.db.get_vehicle_by_plate(canon)
                v_ok, v_reason = self.db.is_vehicle_inspection_valid(veh_s, today_str=today_str)
                active_s = self.db.get_active_session_for_plate(canon) if v_ok else None
                would_open = bool(v_ok and not active_s)
                self._gate_in_opened_tracks.add(t.track_id)
                decisions.append({
                    "track_id": t.track_id,
                    "gate_action": "SHADOW_WOULD_OPEN_GATE_IN" if would_open else "SHADOW_WOULD_HOLD_CLOSED",
                    "code": "SHADOW_MODE_RECORDED",
                    "plate_canonical": canon,
                    "shadow_mode": True,
                    "reason": "Shadow Mode: AI ghi nhận quyết định, không thay đổi ô và không gửi lệnh relay" if would_open else (v_reason or "Xe đang có phiên đỗ"),
                })
                continue

            img_path = self._save_capture("GATE_IN", canon, frame)
            res = self.slot_mgr.reserve_slot_for_vehicle(canon, entry_image_path=img_path, today_str=today_str)
            if not res["ok"]:
                decisions.append({"track_id": t.track_id, "gate_action": "HOLD_CLOSED", "code": res["code"], "reason": res["reason"], "plate_canonical": canon, "detail": res})
                continue

            slot_id = res["slot_id"]
            t.assigned_slot = slot_id
            cmd = self.esp32.issue_command("GATE_IN", "OPEN", plate_canonical=canon, slot_id=slot_id)
            self._gate_in_opened_tracks.add(t.track_id)
            decisions.append({
                "track_id": t.track_id,
                "gate_action": "OPEN_GATE_IN",
                "code": "OPEN_AUTHORIZED",
                "plate_canonical": canon,
                "plate_display": res["vehicle"]["plate_display"],
                "slot_id": slot_id,
                "command": cmd,
                "session": res["session"],
            })

        cam.latest_annotated_jpeg = self._draw_annotated_frame("GATE_IN", frame, tracks, det["plates"])
        cam.last_detections = {"tracks": [t.track_id for t in tracks], "decisions": decisions}
        return {"ok": True, "decisions": decisions}

    # ------------------------------------------------------------------
    # CAMERA GIÁM SÁT TOÀN BỘ BÃI (Mục 11 & 12)
    # ------------------------------------------------------------------
    def process_parking_lot_frame(
        self,
        frame: np.ndarray,
        detections_override: Optional[Dict[str, Any]] = None,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        cam = self.cameras["PARKING_LOT"]
        cam.push_frame(frame)
        det = detections_override if detections_override is not None else self.vision.detect_vehicles_and_plates(frame)
        tracks = self.trackers["PARKING_LOT"].update(det["vehicles"], now_ts=now_ts)
        plate_map = self._associate_plates_to_tracks(tracks, det["plates"])

        for t in tracks:
            p = plate_map.get(t.track_id)
            raw_ocr = p.get("raw_ocr", "") if p else ""
            ocr_conf = float(p.get("ocr_conf", 0.0)) if p else 0.0
            self.trackers["PARKING_LOT"].attach_plate_observation(t.track_id, raw_ocr, ocr_conf, plate_visible=(p is not None))
            if raw_ocr:
                self.db.log_detection_event("PARKING_LOT", t.track_id, raw_ocr, t.confirmed_plate_canonical, ocr_conf)
            if t.confirmed_plate_canonical:
                sess = self.db.get_active_session_for_plate(t.confirmed_plate_canonical)
                if sess:
                    t.assigned_slot = sess["slot_id"]

        slot_states = self.slot_evaluator.evaluate(tracks, now_ts=now_ts)
        slot_events = []
        for sid, st in slot_states.items():
            if st["occupied"]:
                res = self.slot_mgr.confirm_vehicle_in_slot(sid, plate_canonical=st["plate_canonical"] or None)
                slot_events.append({"slot_id": sid, "result": res})

        cam.latest_annotated_jpeg = self._draw_annotated_frame("PARKING_LOT", frame, tracks, det["plates"], slot_states)
        cam.last_detections = {
            "tracks": [
                {
                    "track_id": t.track_id,
                    "plate_canonical": t.confirmed_plate_canonical,
                    "plate_display": t.confirmed_plate_display,
                    "occluded": t.plate_occluded,
                    "slot_id": t.assigned_slot,
                    "confidence": t.plate_confidence,
                }
                for t in tracks
            ],
            "slot_states": slot_states,
        }
        return {"ok": True, "tracks": cam.last_detections["tracks"], "slot_states": slot_states, "slot_events": slot_events}

    # ------------------------------------------------------------------
    # CỔNG RA (Mục 13)
    # ------------------------------------------------------------------
    def process_gate_out_frame(
        self,
        frame: np.ndarray,
        detections_override: Optional[Dict[str, Any]] = None,
        vehicle_left_slot_confirmed: bool = True,
    ) -> Dict[str, Any]:
        cam = self.cameras["GATE_OUT"]
        cam.push_frame(frame)
        if not cam.is_healthy():
            return {"gate_action": "HOLD_CLOSED", "code": "CAMERA_OFFLINE", "reason": "Camera cổng ra mất kết nối"}

        det = detections_override if detections_override is not None else self.vision.detect_vehicles_and_plates(frame)
        tracks = self.trackers["GATE_OUT"].update(det["vehicles"])
        plate_map = self._associate_plates_to_tracks(tracks, det["plates"])

        decisions = []
        for t in tracks:
            p = plate_map.get(t.track_id)
            raw_ocr = p.get("raw_ocr", "") if p else ""
            ocr_conf = float(p.get("ocr_conf", 0.0)) if p else 0.0
            consensus = self.trackers["GATE_OUT"].attach_plate_observation(t.track_id, raw_ocr, ocr_conf, plate_visible=(p is not None))
            if raw_ocr:
                self.db.log_detection_event("GATE_OUT", t.track_id, raw_ocr, consensus.get("canonical", ""), ocr_conf)

            if not consensus.get("confirmed"):
                decisions.append({"track_id": t.track_id, "gate_action": "HOLD_CLOSED", "code": consensus["status"], "reason": consensus["reason"]})
                continue

            canon = consensus["canonical"]
            if t.track_id in self._gate_out_opened_tracks:
                decisions.append({"track_id": t.track_id, "gate_action": "ALREADY_OPENED_FOR_TRACK", "plate_canonical": canon})
                continue

            auth = self.slot_mgr.authorize_exit(canon)
            if not auth["ok"]:
                decisions.append({"track_id": t.track_id, "gate_action": "HOLD_CLOSED", "code": auth["code"], "reason": auth["reason"], "plate_canonical": canon})
                continue

            esp_ok, esp_reason = self.esp32.can_operate_gate("GATE_OUT")
            if not esp_ok:
                decisions.append({"track_id": t.track_id, "gate_action": "HOLD_CLOSED", "code": "ESP32_UNAVAILABLE", "reason": esp_reason, "plate_canonical": canon})
                continue

            if self.shadow_mode:
                self._gate_out_opened_tracks.add(t.track_id)
                decisions.append({
                    "track_id": t.track_id,
                    "gate_action": "SHADOW_WOULD_OPEN_GATE_OUT",
                    "code": "SHADOW_MODE_RECORDED",
                    "plate_canonical": canon,
                    "shadow_mode": True,
                    "reason": "Shadow Mode: AI ghi nhận xe đủ điều kiện ra nhưng không gửi lệnh relay",
                })
                continue

            cmd = self.esp32.issue_command("GATE_OUT", "OPEN", plate_canonical=canon, slot_id=auth["session"]["slot_id"])
            self._gate_out_opened_tracks.add(t.track_id)
            exit_img = self._save_capture("GATE_OUT", canon, frame)
            done = self.slot_mgr.complete_exit(
                canon, vehicle_left_slot_confirmed=vehicle_left_slot_confirmed, exit_image_path=exit_img
            )
            decisions.append({
                "track_id": t.track_id,
                "gate_action": "OPEN_GATE_OUT",
                "code": "EXIT_COMPLETED" if done["ok"] else done["code"],
                "plate_canonical": canon,
                "command": cmd,
                "exit_result": done,
            })

        cam.latest_annotated_jpeg = self._draw_annotated_frame("GATE_OUT", frame, tracks, det["plates"])
        cam.last_detections = {"tracks": [t.track_id for t in tracks], "decisions": decisions}
        return {"ok": True, "decisions": decisions}

    # ------------------------------------------------------------------
    # Xác minh thủ công Admin & An toàn
    # ------------------------------------------------------------------
    def admin_manual_verify_entry(self, raw_plate: str) -> Dict[str, Any]:
        norm = normalize_plate(raw_plate, ocr_confidence=1.0, allow_ocr_fix=False)
        if not norm.valid or not norm.is_car:
            return {"ok": False, "reason": norm.reason}
        esp_ok, esp_reason = self.esp32.can_operate_gate("GATE_IN")
        if not esp_ok:
            return {"ok": False, "reason": esp_reason}
        res = self.slot_mgr.reserve_slot_for_vehicle(norm.canonical)
        if not res["ok"]:
            return res
        cmd = self.esp32.issue_command("GATE_IN", "OPEN", plate_canonical=norm.canonical, slot_id=res["slot_id"])
        return {"ok": True, "slot_id": res["slot_id"], "command": cmd, "vehicle": res["vehicle"], "session": res["session"]}

    def bump_version(self):
        self.state_version += 1

    def ingest_safety_telemetry(self, **kwargs) -> Dict[str, Any]:
        self.esp32.last_telemetry = dict(kwargs)
        res = self.safety_mon.ingest_telemetry(**kwargs)
        if res.get("cut_ev_charger"):
            self.esp32.issue_command("CHARGER_P04", "CUT_POWER", plate_canonical=res.get("plate_canonical", ""), slot_id="P04")
        if res.get("trigger_buzzer"):
            self.esp32.issue_command("ALARM_BUZZER", "ON", plate_canonical=res.get("plate_canonical", ""), slot_id=res.get("slot_id", ""))
        if res.get("event_id") and res.get("plate_canonical"):
            self.db.create_notification(
                title=f"Cảnh báo an toàn tại {res.get('slot_id')}",
                message=f"Phát hiện {res.get('incident_type')} liên quan đến xe {res.get('plate_canonical')}.",
                plate_canonical=res.get("plate_canonical", ""),
                category="ALERT",
            )
        self.bump_version()
        return res

    def get_system_snapshot(self) -> Dict[str, Any]:
        analytics = self.db.get_analytics()
        merged_settings = dict(self.settings) | self.db.get_settings_dict()
        return {
            "version": self.state_version,
            "shadow_mode": self.shadow_mode,
            "focus_mode": "ROI_DIGITAL_SHARPNESS",
            "settings": merged_settings,
            "slots": self.db.list_slots(),
            "active_sessions": self.db.list_sessions(active_only=True),
            "recent_sessions": self.db.list_sessions(active_only=False, limit=50),
            "waiting_queue": self.queue_mgr.list_queue(active_only=True),
            "safety_events": self.db.list_safety_events(open_only=False, limit=50),
            "open_safety_count": len(self.db.list_safety_events(open_only=True)),
            "detection_events": self.db.list_detection_events(limit=50),
            "vehicles": self.db.list_vehicles(),
            "inspection_history": self.db.list_inspection_history(),
            "audit_logs": self.db.list_audit_logs(limit=50),
            "analytics": analytics,
            "esp32": self.esp32.get_status(),
            "cameras": {cid: cam.get_status() for cid, cam in self.cameras.items()},
            "db_healthy": self.db.health_check(),
        }

    def get_user_snapshot(self, user_id: str) -> Dict[str, Any]:
        """Dữ liệu riêng tư dành cho User Portal: ẩn biển số & thông tin cá nhân của chủ xe khác."""
        my_vehicles = self.db.list_vehicles_for_user(user_id)
        my_plates = {v["plate_canonical"] for v in my_vehicles}
        my_sessions = self.db.list_sessions_for_user(user_id, limit=50)
        my_notifications = self.db.list_notifications_for_user(user_id, limit=40)

        slots_raw = self.db.list_slots()
        anon_slots = []
        for s in slots_raw:
            is_mine = s["current_plate"] in my_plates
            anon_slots.append({
                "slot_id": s["slot_id"],
                "allowed_types": s["allowed_types"],
                "status": s["status"],
                "is_mine": is_mine,
                "my_plate": s["current_plate"] if is_mine else "",
                "sensor_status": s["sensor_status"],
                "updated_at": s["updated_at"],
            })

        queue_all = self.queue_mgr.list_queue(active_only=True)
        my_queue = []
        for grp in ("FUEL", "ELECTRIC"):
            grp_items = [q for q in queue_all if q["vehicle_group"] == grp]
            for idx, q in enumerate(grp_items, start=1):
                if q["plate_canonical"] in my_plates:
                    my_queue.append({
                        "queue_id": q["queue_id"],
                        "plate_canonical": q["plate_canonical"],
                        "vehicle_group": grp,
                        "position": idx,
                        "total_in_group": len(grp_items),
                        "queue_status": q["queue_status"],
                        "queued_at": q["queued_at"],
                    })

        return {
            "version": self.state_version,
            "vehicles": my_vehicles,
            "slots": anon_slots,
            "sessions": my_sessions,
            "queue_positions": my_queue,
            "notifications": my_notifications,
            "unread_count": sum(1 for n in my_notifications if not n["is_read"]),
        }
