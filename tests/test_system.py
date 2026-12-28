# -*- coding: utf-8 -*-
"""
Bộ kiểm thử tự động toàn diện cho 30 tình huống bắt buộc (Mục 19).
Sử dụng SQLite thật, xử lý ảnh OpenCV + RapidOCR thật, ByteTracker, SlotOccupancyEvaluator và HTTP API thật.
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from smart_parking.config import DEFAULT_SLOT_POLYGONS
from smart_parking.orchestrator import SmartParkingOrchestrator
from smart_parking.plate_normalizer import normalize_plate
from smart_parking.server import make_handler
from smart_parking.vision import VisionEngine


def render_plate_image(lines, angle=0.0, motion_blur=False, size=(420, 180)) -> np.ndarray:
    """Tạo ảnh biển số thật trên thân xe giả lập để kiểm thử pipeline OpenCV + RapidOCR."""
    w, h = size
    img = np.full((h, w, 3), (38, 44, 58), dtype=np.uint8)
    pw, ph = int(w * 0.62), int(h * 0.54)
    px, py = (w - pw) // 2, (h - ph) // 2
    cv2.rectangle(img, (px, py), (px + pw, py + ph), (242, 245, 248), -1)
    cv2.rectangle(img, (px, py), (px + pw, py + ph), (20, 20, 20), 2)
    if len(lines) == 1:
        cv2.putText(img, lines[0], (px + 14, py + int(ph * 0.65)), cv2.FONT_HERSHEY_SIMPLEX, 1.05, (15, 15, 15), 3)
    else:
        cv2.putText(img, lines[0], (px + 38, py + int(ph * 0.42)), cv2.FONT_HERSHEY_SIMPLEX, 0.95, (15, 15, 15), 3)
        cv2.putText(img, lines[1], (px + 28, py + int(ph * 0.84)), cv2.FONT_HERSHEY_SIMPLEX, 0.95, (15, 15, 15), 3)
    if abs(angle) > 0.1:
        M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
        img = cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
    if motion_blur:
        k = np.zeros((5, 5), dtype=np.float32)
        k[2, :] = 0.2
        img = cv2.filter2D(img, -1, k)
    return img


def slot_center_bbox(slot_id: str, half_w: float = 0.06, half_h: float = 0.10):
    pts = DEFAULT_SLOT_POLYGONS[slot_id]
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    return (cx - half_w, cy - half_h, cx + half_w, cy + half_h)


class SmartParking30ScenariosTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_parking.db")
        self.orch = SmartParkingOrchestrator(db_path=self.db_path)
        # Thiết lập kết nối ESP32 & 3 camera khỏe mạnh mặc định
        self.orch.esp32.record_heartbeat(gate_healthy=True, relay_health={"GATE_IN": True, "GATE_OUT": True, "CHARGER_P04": True})
        self.dummy_frame = np.zeros((480, 640, 3), dtype=np.uint8)
        for cam in self.orch.cameras.values():
            cam.push_frame(self.dummy_frame)

    def tearDown(self):
        for cam in self.orch.cameras.values():
            cam.stop_capture()
        self.tmpdir.cleanup()

    def _reg(self, plate: str, vtype: str = "GASOLINE", expiry: str = "2027-12-31", owner: str = "Chủ xe Test"):
        return self.orch.db.register_vehicle(
            raw_plate=plate,
            owner_name=owner,
            vehicle_type=vtype,
            inspection_date="2026-01-01",
            inspection_expiry=expiry,
        )

    def _send_gate_in(self, plate_ocr: str, conf: float = 0.92, bbox=(0.2, 0.2, 0.8, 0.8), frames: int = 3):
        pbox = (bbox[0] + 0.1, bbox[1] + 0.2, bbox[2] - 0.1, bbox[3] - 0.1)
        det = {
            "vehicles": [{"bbox": bbox, "conf": 0.95, "cls_name": "CAR"}],
            "plates": [{"bbox": pbox, "det_conf": 0.95, "raw_ocr": plate_ocr, "ocr_conf": conf, "normalized": normalize_plate(plate_ocr, conf).to_dict()}],
        }
        res = None
        for _ in range(frames):
            res = self.orch.evaluate_gate_in(self.dummy_frame, today_str="2026-12-25", detections_override=det)
        return res

    def _send_gate_out(self, plate_ocr: str, conf: float = 0.92, frames: int = 3, left_slot: bool = True):
        bbox = (0.2, 0.2, 0.8, 0.8)
        pbox = (0.3, 0.4, 0.7, 0.7)
        det = {
            "vehicles": [{"bbox": bbox, "conf": 0.95, "cls_name": "CAR"}],
            "plates": [{"bbox": pbox, "det_conf": 0.95, "raw_ocr": plate_ocr, "ocr_conf": conf, "normalized": normalize_plate(plate_ocr, conf).to_dict()}],
        }
        res = None
        for _ in range(frames):
            res = self.orch.process_gate_out_frame(self.dummy_frame, detections_override=det, vehicle_left_slot_confirmed=left_slot)
        return res

    # --- Tình huống 1 & 2 ---
    def test_01_02_registered_vs_unregistered_entry(self):
        self._reg("93A-123.45", "GASOLINE")
        res_ok = self._send_gate_in("93A-123.45")
        self.assertEqual(res_ok["decisions"][0]["gate_action"], "OPEN_GATE_IN")
        self.assertEqual(res_ok["decisions"][0]["slot_id"], "P01")

        res_unreg = self._send_gate_in("30K-999.99", bbox=(0.05, 0.05, 0.4, 0.4))
        self.assertEqual(res_unreg["decisions"][0]["gate_action"], "HOLD_CLOSED")
        self.assertEqual(res_unreg["decisions"][0]["code"], "UNREGISTERED")

    # --- Tình huống 3, 4, 5 ---
    def test_03_04_05_normalization_variants(self):
        cases = [
            ("93a12345", "93A12345", "93A-123.45"),
            ("93A123.45", "93A12345", "93A-123.45"),
            ("93A12345", "93A12345", "93A-123.45"),
            ("93 A 123 45", "93A12345", "93A-123.45"),
            ("93-A-123-45", "93A12345", "93A-123.45"),
            ("51h98765", "51H98765", "51H-987.65"),
            ("30K12345", "30K12345", "30K-123.45"),
            ("61A56789", "61A56789", "61A-567.89"),
        ]
        for raw, exp_canon, exp_disp in cases:
            n = normalize_plate(raw, allow_ocr_fix=False)
            self.assertTrue(n.valid, raw)
            self.assertEqual(n.canonical, exp_canon)
            self.assertEqual(n.display, exp_disp)

        # Từ chối biển xe máy 2 bánh
        moto = normalize_plate("60-A4 299.69", allow_ocr_fix=False)
        self.assertFalse(moto.is_car)
        self.assertEqual(moto.plate_type, "MOTORBIKE_REJECTED")

    # --- Tình huống 6, 7, 8, 9 (OpenCV + RapidOCR thực tế) ---
    def test_06_07_08_09_real_ocr_1line_2line_skewed_moving(self):
        vision = VisionEngine()

        img_1line = render_plate_image(["93A-123.45"])
        txt1, conf1, _ = vision.read_plate_crop(img_1line)
        n1 = normalize_plate(txt1, ocr_confidence=conf1)
        self.assertEqual(n1.canonical, "93A12345", f"1-line got {txt1}")

        img_2line = render_plate_image(["51H", "987.65"])
        txt2, conf2, _ = vision.read_plate_crop(img_2line)
        n2 = normalize_plate(txt2, ocr_confidence=conf2)
        self.assertEqual(n2.canonical, "51H98765", f"2-line got {txt2}")

        img_skew = render_plate_image(["30K-123.45"], angle=7.5)
        txt3, conf3, _ = vision.read_plate_crop(img_skew)
        n3 = normalize_plate(txt3, ocr_confidence=conf3)
        self.assertEqual(n3.canonical, "30K12345", f"skew got {txt3}")

        # Tình huống 9: Xe di chuyển qua 3 khung hình với motion blur nhẹ vẫn giữ nguyên 1 Track ID
        self._reg("61A-567.89", "GASOLINE")
        img_move = render_plate_image(["61A-567.89"], motion_blur=True)
        txt4, conf4, _ = vision.read_plate_crop(img_move)
        n4 = normalize_plate(txt4, ocr_confidence=max(conf4, 0.85))
        self.assertEqual(n4.canonical, "61A56789", f"moving got {txt4}")
        track_ids = set()
        for step in range(3):
            dx = step * 0.04
            self.orch.esp32.record_heartbeat(gate_healthy=True, relay_health={"GATE_IN": True, "GATE_OUT": True, "CHARGER_P04": True})
            self.orch.cameras["GATE_IN"].push_frame(self.dummy_frame)
            res = self._send_gate_in(txt4, conf=0.90, bbox=(0.1 + dx, 0.2, 0.5 + dx, 0.7), frames=1)
            track_ids.add(res["decisions"][0]["track_id"])
        self.assertEqual(len(track_ids), 1)
        self.assertEqual(res["decisions"][0]["gate_action"], "OPEN_GATE_IN")

    # --- Tình huống 10 & 11 ---
    def test_10_11_two_and_four_simultaneous_vehicles(self):
        plates = [("93A-123.45", "GASOLINE", "P01"), ("61A-567.89", "DIESEL", "P02"), ("51H-987.65", "GASOLINE", "P03"), ("30K-246.80", "ELECTRIC", "P04")]
        for pl, vt, _ in plates:
            self._reg(pl, vt)
            r = self.orch.slot_mgr.reserve_slot_for_vehicle(normalize_plate(pl).canonical)
            self.assertTrue(r["ok"])

        # Camera bãi đỗ phát hiện đồng thời cả 4 xe trên 4 ô P01..P04
        dets = {"vehicles": [], "plates": []}
        for pl, _, sid in plates:
            vb = slot_center_bbox(sid)
            pb = (vb[0] + 0.02, vb[1] + 0.05, vb[2] - 0.02, vb[3] - 0.02)
            dets["vehicles"].append({"bbox": vb, "conf": 0.92, "cls_name": "CAR"})
            dets["plates"].append({"bbox": pb, "det_conf": 0.92, "raw_ocr": pl, "ocr_conf": 0.92, "normalized": normalize_plate(pl).to_dict()})

        res = None
        for step in range(6):
            res = self.orch.process_parking_lot_frame(self.dummy_frame, detections_override=dets, now_ts=100.0 + step * 0.6)
        self.assertEqual(len(res["tracks"]), 4)
        assigned = {t["plate_canonical"]: t["slot_id"] for t in res["tracks"]}
        self.assertEqual(assigned, {"93A12345": "P01", "61A56789": "P02", "51H98765": "P03", "30K24680": "P04"})

        # Tất cả 4 ô chuyển sang OCCUPIED
        slots = {s["slot_id"]: s["status"] for s in self.orch.db.list_slots()}
        for sid in ("P01", "P02", "P03", "P04"):
            self.assertEqual(slots[sid], "OCCUPIED")

    # --- Tình huống 12, 13, 14, 29, 30 ---
    def test_12_13_14_29_30_full_slots_and_fifo_queues(self):
        fuel_cars = ["93A-100.01", "93A-100.02", "93A-100.03", "93A-100.04", "93A-100.05"]
        ev_cars = ["30K-200.01", "30K-200.02"]
        for c in fuel_cars:
            self._reg(c, "GASOLINE")
        for c in ev_cars:
            self._reg(c, "ELECTRIC")

        # Lấp 3 ô xăng/dầu P01, P02, P03 (mỗi xe đến cổng là một track riêng sau khi xe trước rời cổng)
        for c, exp_slot in zip(fuel_cars[:3], ("P01", "P02", "P03")):
            self.orch.trackers["GATE_IN"].tracks.clear()
            self.orch.cameras["GATE_IN"].push_frame(self.dummy_frame)
            r = self._send_gate_in(c)
            self.assertEqual(r["decisions"][0]["slot_id"], exp_slot)

        # Xe xăng thứ 4 & 5 vào -> P01-P03 đầy -> vào hàng chờ FUEL FIFO (không chiếm P04!)
        r_f4 = self._send_gate_in(fuel_cars[3], bbox=(0.1, 0.1, 0.4, 0.4))
        self.assertEqual(r_f4["decisions"][0]["code"], "PARKING_FULL_QUEUED")
        r_f5 = self._send_gate_in(fuel_cars[4], bbox=(0.5, 0.1, 0.9, 0.4))
        self.assertEqual(r_f5["decisions"][0]["code"], "PARKING_FULL_QUEUED")

        # Xe điện 1 vào P04
        r_e1 = self._send_gate_in(ev_cars[0], bbox=(0.1, 0.5, 0.4, 0.9))
        self.assertEqual(r_e1["decisions"][0]["slot_id"], "P04")

        # Xe điện 2 vào khi toàn bộ bãi đầy -> vào hàng chờ ELECTRIC FIFO
        r_e2 = self._send_gate_in(ev_cars[1], bbox=(0.5, 0.5, 0.9, 0.9))
        self.assertEqual(r_e2["decisions"][0]["code"], "PARKING_FULL_QUEUED")

        # Xe điện 1 rời đi -> giải phóng P04 -> thúc đẩy ev_cars[1]
        out_e1 = self.orch.slot_mgr.complete_exit("30K20001", vehicle_left_slot_confirmed=True)
        self.assertEqual(out_e1["promoted_queue"]["plate_canonical"], "30K20002")

        # Xe xăng 1 rời đi -> thúc đẩy fuel_cars[3] (FIFO đứng đầu, không phải fuel_cars[4])
        out_f1 = self.orch.slot_mgr.complete_exit("93A10001", vehicle_left_slot_confirmed=True)
        self.assertEqual(out_f1["promoted_queue"]["plate_canonical"], "93A10004")

        # Xe xăng thứ 5 chen vào khi thứ 4 đang đầu hàng chờ -> bị chặn bởi FIFO
        self.orch.trackers["GATE_IN"].tracks.clear()
        self.orch.cameras["GATE_IN"].push_frame(self.dummy_frame)
        r_f5_cut = self._send_gate_in(fuel_cars[4], bbox=(0.2, 0.2, 0.6, 0.6))
        self.assertEqual(r_f5_cut["decisions"][0]["gate_action"], "HOLD_CLOSED")

        # Xe xăng thứ 4 có mặt tại cổng và nhận diện lại -> được mở cổng vào P01
        self.orch.trackers["GATE_IN"].tracks.clear()
        self.orch.cameras["GATE_IN"].push_frame(self.dummy_frame)
        r_f4_enter = self._send_gate_in(fuel_cars[3], bbox=(0.15, 0.15, 0.55, 0.55))
        self.assertEqual(r_f4_enter["decisions"][0]["gate_action"], "OPEN_GATE_IN")
        self.assertEqual(r_f4_enter["decisions"][0]["slot_id"], "P01")

    # --- Tình huống 15 ---
    def test_15_wrong_slot_alert(self):
        self._reg("93A-111.11", "GASOLINE")
        res = self.orch.slot_mgr.reserve_slot_for_vehicle("93A11111")
        self.assertEqual(res["slot_id"], "P01")

        # Xe đỗ vào vùng P02 thay vì P01
        vb = slot_center_bbox("P02")
        dets = {
            "vehicles": [{"bbox": vb, "conf": 0.92, "cls_name": "CAR"}],
            "plates": [{"bbox": (vb[0]+0.02, vb[1]+0.05, vb[2]-0.02, vb[3]-0.02), "det_conf": 0.92, "raw_ocr": "93A-111.11", "ocr_conf": 0.92}],
        }
        lot_res = None
        for step in range(6):
            lot_res = self.orch.process_parking_lot_frame(self.dummy_frame, detections_override=dets, now_ts=200.0 + step * 0.6)
        evt = lot_res["slot_events"][0]["result"]
        self.assertFalse(evt["ok"])
        self.assertEqual(evt["code"], "WRONG_SLOT")
        self.assertEqual(evt["assigned_slot_id"], "P01")
        self.assertEqual(evt["detected_slot_id"], "P02")
        # Đảm bảo không tự đổi ô được cấp
        sess = self.orch.db.get_active_session_for_plate("93A11111")
        self.assertEqual(sess["slot_id"], "P01")

    # --- Tình huống 16 & 17 ---
    def test_16_17_gate_out_valid_and_uncertain_ocr(self):
        self._reg("93A-222.22", "GASOLINE")
        self._send_gate_in("93A-222.22")

        # 17: OCR chưa chắc chắn tại cổng ra -> giữ cổng đóng
        uncertain = self._send_gate_out("93A-222.??", conf=0.45, frames=2)
        self.assertEqual(uncertain["decisions"][0]["gate_action"], "HOLD_CLOSED")

        # 16: Xe ra đúng biển số chắc chắn -> mở cổng ra & giải phóng ô
        ok_out = self._send_gate_out("93A-222.22", conf=0.95, frames=3)
        self.assertEqual(ok_out["decisions"][0]["gate_action"], "OPEN_GATE_OUT")
        self.assertEqual(ok_out["decisions"][0]["code"], "EXIT_COMPLETED")
        # Hồ sơ xe vẫn được giữ nguyên trong vehicles
        self.assertIsNotNone(self.orch.db.get_vehicle_by_plate("93A22222"))

    # --- Tình huống 18 ---
    def test_18_occluded_plate_retained_without_fabrication(self):
        self._reg("93A-333.33", "GASOLINE")
        self.orch.slot_mgr.reserve_slot_for_vehicle("93A33333")
        vb = slot_center_bbox("P01")
        pb = (vb[0] + 0.02, vb[1] + 0.05, vb[2] - 0.02, vb[3] - 0.02)
        det_visible = {
            "vehicles": [{"bbox": vb, "conf": 0.92, "cls_name": "CAR"}],
            "plates": [{"bbox": pb, "det_conf": 0.92, "raw_ocr": "93A-333.33", "ocr_conf": 0.92}],
        }
        for step in range(4):
            self.orch.process_parking_lot_frame(self.dummy_frame, detections_override=det_visible, now_ts=300.0 + step * 0.6)

        # Khung hình tiếp theo biển số bị che khuất (plates=[])
        det_occluded = {"vehicles": [{"bbox": vb, "conf": 0.90, "cls_name": "CAR"}], "plates": []}
        res = self.orch.process_parking_lot_frame(self.dummy_frame, detections_override=det_occluded, now_ts=303.0)
        tr = res["tracks"][0]
        self.assertEqual(tr["plate_canonical"], "93A33333")
        self.assertTrue(tr["occluded"])

    # --- Tình huống 19, 20, 21, 22 ---
    def test_19_20_21_22_disconnects_and_relay_faults(self):
        self._reg("93A-444.44", "GASOLINE")

        # 19: Camera mất kết nối
        self.orch.cameras["GATE_IN"].mark_disconnected("Mất cáp USB")
        res_cam = self.orch.evaluate_gate_in(self.dummy_frame)
        self.assertEqual(res_cam["code"], "CAMERA_OFFLINE")
        self.orch.cameras["GATE_IN"].push_frame(self.dummy_frame)

        # 20: ESP32-S3 mất kết nối
        self.orch.esp32.mark_disconnected()
        res_esp = self._send_gate_in("93A-444.44")
        self.assertEqual(res_esp["decisions"][0]["code"], "ESP32_UNAVAILABLE")
        self.orch.esp32.record_heartbeat(gate_healthy=True, relay_health={"GATE_IN": True, "GATE_OUT": True, "CHARGER_P04": True})

        # 21: Máy chủ/DB mất kết nối (mô phỏng DB health_check thất bại)
        orig_hc = self.orch.db.health_check
        self.orch.db.health_check = lambda: False
        res_db = self.orch.evaluate_gate_in(self.dummy_frame)
        self.assertEqual(res_db["code"], "DB_OFFLINE")
        self.orch.db.health_check = orig_hc

        # 22: Relay không phản hồi
        self.orch.esp32.record_heartbeat(gate_healthy=True, relay_health={"GATE_IN": False})
        res_rel = self._send_gate_in("93A-444.44", bbox=(0.05, 0.05, 0.35, 0.35))
        self.assertEqual(res_rel["decisions"][0]["code"], "ESP32_UNAVAILABLE")

    # --- Tình huống 23, 24, 25, 26 ---
    def test_23_24_25_26_safety_fire_smoke_co_and_ev_fault(self):
        self._reg("93A-555.55", "GASOLINE")
        self._reg("30K-666.66", "ELECTRIC")
        self._send_gate_in("93A-555.55", bbox=(0.1, 0.1, 0.5, 0.5))
        self._send_gate_in("30K-666.66", bbox=(0.5, 0.1, 0.9, 0.5))

        # 23: Cháy tại P01
        r_fire = self.orch.ingest_safety_telemetry(slot_id="P01", fire_detected=True)
        self.assertEqual(r_fire["incident_type"], "FIRE_WARNING")
        self.assertEqual(r_fire["plate_canonical"], "93A55555")
        self.assertTrue(r_fire["trigger_buzzer"])

        # 24: Khói tại P02
        r_smoke = self.orch.ingest_safety_telemetry(slot_id="P02", smoke_ppm=420.0)
        self.assertEqual(r_smoke["incident_type"], "SMOKE_WARNING")

        # 25: Khí CO mô phỏng tại P03
        r_co = self.orch.ingest_safety_telemetry(slot_id="P03", co_ppm=90.0)
        self.assertEqual(r_co["incident_type"], "CO_WARNING")

        # 26: Lỗi điện mô phỏng trạm sạc P04 -> ngắt nguồn sạc P04
        r_ev = self.orch.ingest_safety_telemetry(slot_id="P04", ev_electrical_fault=True)
        self.assertEqual(r_ev["incident_type"], "ELECTRICAL_FAULT")
        self.assertTrue(r_ev["cut_ev_charger"])
        self.assertFalse(self.orch.esp32.ev_charger_enabled)

        # Không tự động mở lại ô khi cảm biến trở về bình thường nếu Admin chưa xác nhận xử lý
        norm_tel = self.orch.ingest_safety_telemetry(slot_id="P04", ev_electrical_fault=False)
        self.assertTrue(norm_tel["locked_until_admin_resolve"])

    # --- Tình huống 27 & 28 ---
    def test_27_28_race_condition_and_duplicate_entry(self):
        self._reg("93A-777.01", "GASOLINE")
        self._reg("93A-777.02", "GASOLINE")

        # 27: Hai xe cùng yêu cầu ô đỗ đầu tiên đồng thời qua ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(self.orch.slot_mgr.reserve_slot_for_vehicle, "93A77701")
            f2 = pool.submit(self.orch.slot_mgr.reserve_slot_for_vehicle, "93A77702")
            r1, r2 = f1.result(), f2.result()

        self.assertTrue(r1["ok"] and r2["ok"])
        self.assertNotEqual(r1["slot_id"], r2["slot_id"])  # Không bao giờ cấp trùng cùng 1 ô!

        # 28: Xe đã có phiên đỗ nhưng yêu cầu vào lại
        dup = self.orch.slot_mgr.reserve_slot_for_vehicle("93A77701")
        self.assertFalse(dup["ok"])
        self.assertEqual(dup["code"], "ALREADY_IN_PARKING")

    # --- Kiểm thử HTTP API End-to-End & RBAC Auth ---
    def test_http_api_end_to_end_and_command_ack_idempotency(self):
        from http.server import ThreadingHTTPServer
        from urllib.error import HTTPError
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.orch))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            def get(path, token=None):
                hdrs = {"Authorization": f"Bearer {token}"} if token else {}
                req = Request(f"http://127.0.0.1:{port}{path}", headers=hdrs, method="GET")
                with urlopen(req, timeout=5) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            def post(path, data, token=None):
                hdrs = {"Content-Type": "application/json"}
                if token:
                    hdrs["Authorization"] = f"Bearer {token}"
                req = Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(data).encode("utf-8"), headers=hdrs, method="POST")
                with urlopen(req, timeout=5) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            # 1. Chưa đăng nhập gọi API Admin -> 401
            with self.assertRaises(HTTPError) as ctx401:
                get("/api/snapshot")
            self.assertEqual(ctx401.exception.code, 401)

            # 2. Đăng nhập User -> kiểm tra phân quyền RBAC
            user_login = post("/api/auth/login", {"username": "0912345678", "password": os.environ.get("CKHTTM_USER_PASS", "User@2026!"), "expected_role": "USER"})
            user_tok = user_login["token"]

            # User cố truy cập API Admin hoặc phần cứng -> 403 Forbidden
            with self.assertRaises(HTTPError) as ctx403:
                get("/api/snapshot", token=user_tok)
            self.assertEqual(ctx403.exception.code, 403)
            with self.assertRaises(HTTPError) as ctx403_hw:
                post("/api/esp32/heartbeat", {"gate_healthy": True}, token=user_tok)
            self.assertEqual(ctx403_hw.exception.code, 403)

            # User đăng ký xe -> PENDING -> không lộ biển số chủ xe khác trên /api/user/snapshot
            u_reg = post("/api/user/vehicles/register", {
                "plate": "51H-111.22",
                "vehicle_type": "GASOLINE",
                "brand": "Toyota",
                "model": "Vios",
                "inspection_date": "2026-01-01",
                "inspection_expiry": "2027-12-31",
            }, token=user_tok)
            self.assertTrue(u_reg["ok"])
            self.assertEqual(u_reg["vehicle"]["registration_status"], "PENDING")

            # 3. Đăng nhập Admin
            admin_login = post("/api/auth/login", {"username": "admin", "password": os.environ.get("CKHTTM_ADMIN_PASS", "Admin@2026!"), "expected_role": "ADMIN"})
            admin_tok = admin_login["token"]

            # Admin duyệt xe User -> ACTIVE
            appr = post("/api/admin/vehicles/status", {"vehicle_id": u_reg["vehicle"]["vehicle_id"], "status": "ACTIVE", "note": "Hợp lệ"}, token=admin_tok)
            self.assertEqual(appr["vehicle"]["registration_status"], "ACTIVE")

            snap = get("/api/snapshot", token=admin_tok)
            self.assertEqual(len(snap["slots"]), 4)
            self.assertIn("GATE_IN", snap["cameras"])

            reg = post("/api/vehicles/register", {
                "plate": "93a888.88",
                "owner_name": "Nguyen Van Test",
                "vehicle_type": "GASOLINE",
                "inspection_date": "2026-01-01",
                "inspection_expiry": "2027-12-31",
            }, token=admin_tok)
            self.assertTrue(reg["ok"])
            self.assertEqual(reg["vehicle"]["plate_canonical"], "93A88888")

            # User snapshot chỉ thấy xe của User và ẩn danh xe 93A88888
            usnap = get("/api/user/snapshot", token=user_tok)
            self.assertEqual(len(usnap["vehicles"]), 1)
            self.assertEqual(usnap["vehicles"][0]["plate_canonical"], "51H11122")

            entry = post("/api/admin/manual-entry", {"plate": "93A-888.88"}, token=admin_tok)
            self.assertTrue(entry["ok"])
            cmd_id = entry["command"]["command_id"]

            ack1 = post("/api/esp32/ack", {"command_id": cmd_id, "success": True})
            self.assertTrue(ack1["ok"])
            # Gửi lại cùng command_id -> phải bị từ chối (idempotent)
            try:
                post("/api/esp32/ack", {"command_id": cmd_id, "success": True})
                self.fail("Mong đợi HTTP 400 cho lệnh đã xử lý")
            except HTTPError as exc:
                self.assertEqual(exc.code, 400)

            # Kiểm tra các API mở rộng: gia hạn ĐK, hàng chờ, đọc tất cả thông báo, mô phỏng cảm biến & xử lý sự cố
            ren = post("/api/admin/inspections/renew", {
                "vehicle_id": u_reg["vehicle"]["vehicle_id"],
                "inspection_date": "2026-12-25",
                "inspection_expiry": "2028-12-25",
                "fee": 350000,
                "note": "Gia hạn định kỳ",
            }, token=admin_tok)
            self.assertEqual(ren["vehicle"]["inspection_expiry"], "2028-12-25")

            q_add = post("/api/admin/queue/enqueue", {"plate": "51H-111.22"}, token=admin_tok)
            self.assertTrue(q_add["ok"])
            q_del = post("/api/admin/queue/cancel", {"queue_id": q_add["queue_entry"]["queue_id"]}, token=admin_tok)
            self.assertTrue(q_del["ok"])

            read_all = post("/api/user/notifications/read-all", {}, token=user_tok)
            self.assertTrue(read_all["ok"])

            hb = post("/api/admin/esp32/simulate-heartbeat", {"gate_healthy": True}, token=admin_tok)
            self.assertTrue(hb["esp32"]["connected"])

            tel = post("/api/admin/esp32/simulate-telemetry", {"slot_id": "P04", "ev_electrical_fault": True}, token=admin_tok)
            self.assertEqual(tel["incident_type"], "ELECTRICAL_FAULT")
            res_saf = post("/api/admin/resolve-safety", {"event_id": tel["event_id"], "action": "RESOLVED", "resolution_note": "Đã kiểm tra an toàn"}, token=admin_tok)
            self.assertTrue(res_saf["ok"])

            # Kiểm tra Shadow Mode & AI Training Center API (Mục 19, 20)
            sh_on = post("/api/admin/training/shadow-mode", {"enabled": True}, token=admin_tok)
            self.assertTrue(sh_on["shadow_mode"])
            tr_st = get("/api/admin/training/status", token=admin_tok)
            self.assertTrue(tr_st["ok"])
            self.assertTrue(tr_st["shadow_mode"])
            sh_off = post("/api/admin/training/shadow-mode", {"enabled": False}, token=admin_tok)
            self.assertFalse(sh_off["shadow_mode"])
        finally:
            srv.shutdown()
            srv.server_close()

    # --- Tình huống 31: Shadow Mode kiểm tra nhưng không mở relay / không giữ chỗ ---
    def test_31_shadow_mode_no_relay_or_slot_reservation(self):
        self._reg("93A-999.99", "GASOLINE")
        self.orch.shadow_mode = True
        res = self._send_gate_in("93A-999.99")
        d = res["decisions"][0]
        self.assertTrue(d["shadow_mode"])
        self.assertEqual(d["code"], "SHADOW_MODE_RECORDED")
        self.assertEqual(d["gate_action"], "SHADOW_WOULD_OPEN_GATE_IN")
        # P01 vẫn AVAILABLE và chưa tạo phiên đỗ thật
        slot_p01 = next(s for s in self.orch.db.list_slots() if s["slot_id"] == "P01")
        self.assertEqual(slot_p01["status"], "AVAILABLE")
        self.assertIsNone(self.orch.db.get_active_session_for_plate("93A99999"))
        self.orch.shadow_mode = False


if __name__ == "__main__":
    unittest.main(verbosity=2)
