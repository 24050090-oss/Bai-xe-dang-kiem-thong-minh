# -*- coding: utf-8 -*-
"""
Module Thị giác máy tính & AI (Mục 3, 5, 6, 11, 13):
  - Phát hiện biển số bằng YOLOv8 ONNX (`models/bien_so.onnx`).
  - Phát hiện ô tô 4 bánh (ONNX nếu đã train `models/car.onnx` / `models/loai_xe.onnx`, kèm fallback contour/motion/plate-anchor thực tế).
  - Cắt vùng ảnh ROI biển số, đánh giá độ nét (Laplacian), hiệu chỉnh góc nghiêng/phối cảnh, tăng cường ánh sáng yếu/chói (CLAHE), đọc OCR bằng RapidOCR (PaddleOCR ONNX) cho cả biển 1 dòng & 2 dòng.
  - Quản lý 3 luồng camera độc lập: GATE_IN, GATE_OUT, PARKING_LOT.
"""

import ast
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from smart_parking.config import MODELS_DIR
from smart_parking.plate_normalizer import normalize_plate


class OnnxYoloDetector:
    """Suy luận YOLOv8 ONNX bằng onnxruntime."""

    def __init__(self, onnx_path: str, default_names: Optional[Dict[int, str]] = None):
        import onnxruntime as ort

        self.path = onnx_path
        so = ort.SessionOptions()
        so.intra_op_num_threads = 4
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(onnx_path, sess_options=so, providers=["CPUExecutionProvider"])
        inp = self.sess.get_inputs()[0]
        self.in_name = inp.name
        shape = inp.shape
        self.img_h = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) else 640
        self.img_w = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) else 640

        meta = self.sess.get_modelmeta().custom_metadata_map or {}
        names = dict(default_names or {})
        if "names" in meta:
            try:
                parsed = ast.literal_eval(meta["names"])
                if isinstance(parsed, dict):
                    names = {int(k): str(v) for k, v in parsed.items()}
            except Exception:
                pass
        self.names = names

    def detect(self, img: np.ndarray, conf_thres: float = 0.35, iou_thres: float = 0.45) -> List[Dict[str, Any]]:
        if img is None or img.size == 0:
            return []
        H, W = img.shape[:2]
        r = min(self.img_h / H, self.img_w / W)
        nw, nh = int(round(W * r)), int(round(H * r))
        dw, dh = (self.img_w - nw) / 2.0, (self.img_h - nh) / 2.0
        top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
        left, right = int(round(dw - 0.1)), int(round(dw + 0.1))

        resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        padded = cv2.copyMakeBorder(resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))
        blob = padded[:, :, ::-1].astype(np.float32) / 255.0
        blob = np.ascontiguousarray(np.transpose(blob, (2, 0, 1))[None])

        out = self.sess.run(None, {self.in_name: blob})[0]
        pred = out[0].T
        if pred.shape[0] == 0 or pred.shape[1] < 5:
            return []

        scores_all = pred[:, 4:]
        cls_ids = np.argmax(scores_all, axis=1)
        confs = scores_all[np.arange(pred.shape[0]), cls_ids]
        keep = confs >= conf_thres
        if not np.any(keep):
            return []

        pred = pred[keep]
        cls_ids = cls_ids[keep]
        confs = confs[keep]

        boxes_xywh = []
        for row in pred:
            cx, cy, bw, bh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
            x1 = ((cx - bw / 2.0) - left) / r
            y1 = ((cy - bh / 2.0) - top) / r
            boxes_xywh.append([x1, y1, bw / r, bh / r])

        idxs = cv2.dnn.NMSBoxes(boxes_xywh, confs.tolist(), conf_thres, iou_thres)
        if len(idxs) == 0:
            return []

        results = []
        for i in np.array(idxs).flatten():
            x1, y1, bw, bh = boxes_xywh[i]
            x1 = max(0.0, min(float(W), x1))
            y1 = max(0.0, min(float(H), y1))
            x2 = max(0.0, min(float(W), x1 + bw))
            y2 = max(0.0, min(float(H), y1 + bh))
            if x2 - x1 <= 2 or y2 - y1 <= 2:
                continue
            cid = int(cls_ids[i])
            results.append({
                "cls": cid,
                "name": self.names.get(cid, f"cls_{cid}"),
                "conf": round(float(confs[i]), 3),
                "bbox": (x1 / W, y1 / H, x2 / W, y2 / H),
                "xc": (x1 + x2) / 2.0 / W,
                "yc": (y1 + y2) / 2.0 / H,
                "w": (x2 - x1) / W,
                "h": (y2 - y1) / H,
            })
        results.sort(key=lambda d: d["conf"], reverse=True)
        return results


class VisionEngine:
    """Bộ xử lý AI thực tế: YOLO biển số + tăng cường ảnh ROI + deskew + RapidOCR."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ocr = None
        self._models: Dict[str, Optional[OnnxYoloDetector]] = {}

    def get_ocr(self):
        with self._lock:
            if self._ocr is None:
                from rapidocr_onnxruntime import RapidOCR
                self._ocr = RapidOCR(use_cls=False)
            return self._ocr

    def get_model(self, name: str) -> Optional[OnnxYoloDetector]:
        path = os.path.join(MODELS_DIR, f"{name}.onnx")
        if not os.path.isfile(path):
            return None
        with self._lock:
            if name not in self._models:
                try:
                    self._models[name] = OnnxYoloDetector(path)
                except Exception:
                    self._models[name] = None
            return self._models[name]

    @staticmethod
    def measure_sharpness(crop: np.ndarray) -> float:
        """Đo độ nét Laplacian để ưu tiên khung hình rõ nét (Mục 6)."""
        if crop is None or crop.size == 0:
            return 0.0
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())

    @staticmethod
    def enhance_plate_crop(crop: np.ndarray) -> np.ndarray:
        """Cải thiện ảnh biển số trong điều kiện ánh sáng yếu, chói hoặc mờ nhẹ."""
        if crop is None or crop.size == 0:
            return crop
        ch, cw = crop.shape[:2]
        if cw < 240:
            scale = 240.0 / max(1, cw)
            crop = cv2.resize(crop, (int(cw * scale), max(24, int(ch * scale))), interpolation=cv2.INTER_CUBIC)
        lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(4, 4))
        l2 = clahe.apply(l)
        enhanced = cv2.cvtColor(cv2.merge((l2, a, b)), cv2.COLOR_LAB2BGR)
        # Giảm nhiễu nhẹ & tăng nét vừa phải (Smart Plate Focus ROI software sharpening)
        denoised = cv2.bilateralFilter(enhanced, 5, 35, 35)
        blur = cv2.GaussianBlur(denoised, (0, 0), 1.0)
        sharp = cv2.addWeighted(denoised, 1.42, blur, -0.42, 0)
        return sharp

    @staticmethod
    def mitigate_motion_blur(crop: np.ndarray) -> np.ndarray:
        """Giảm mờ chuyển động nhẹ ở mức phần mềm bằng kernel tăng nét định hướng."""
        if crop is None or crop.size == 0:
            return crop
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
        return cv2.filter2D(crop, -1, kernel)

    @staticmethod
    def deskew_plate_crop(crop: np.ndarray) -> np.ndarray:
        """Hiệu chỉnh góc nghiêng nhẹ của biển số dựa trên hướng các cạnh chính."""
        if crop is None or crop.size == 0:
            return crop
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 60, 180)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=max(20, crop.shape[1] // 4), minLineLength=crop.shape[1] // 3, maxLineGap=10)
        if lines is None:
            return crop
        angles = []
        for x1, y1, x2, y2 in np.reshape(lines, (-1, 4)):
            dx, dy = float(x2 - x1), float(y2 - y1)
            if abs(dx) > 10:
                ang = float(np.degrees(np.arctan2(dy, dx)))
                if -20.0 <= ang <= 20.0:
                    angles.append(ang)
        if not angles:
            return crop
        median_angle = float(np.median(angles))
        if abs(median_angle) < 1.2:
            return crop
        h, w = crop.shape[:2]
        M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), median_angle, 1.0)
        return cv2.warpAffine(crop, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)

    @staticmethod
    def _clean_ocr_chunk(text: str) -> str:
        s = re.sub(r"[^A-Z0-9.\-\s]", "", (text or "").upper())
        return re.sub(r"\s+", " ", s).strip()

    @staticmethod
    def _merge_two_line_items(raw_items: List[Dict]) -> List[Dict]:
        items = sorted(raw_items, key=lambda d: (d["y1"], d["x1"]))
        used = [False] * len(items)
        merged = []
        for i, a in enumerate(items):
            if used[i]:
                continue
            group = [a]
            used[i] = True
            changed = True
            while changed:
                changed = False
                gx1, gy1 = min(g["x1"] for g in group), min(g["y1"] for g in group)
                gx2, gy2 = max(g["x2"] for g in group), max(g["y2"] for g in group)
                gw, avg_h = max(1.0, gx2 - gx1), sum(g["y2"] - g["y1"] for g in group) / len(group)
                gcx = (gx1 + gx2) / 2.0
                for j, b in enumerate(items):
                    if used[j]:
                        continue
                    bw, bh = max(1.0, b["x2"] - b["x1"]), max(1.0, b["y2"] - b["y1"])
                    bcx = (b["x1"] + b["x2"]) / 2.0
                    horiz_ok = abs(gcx - bcx) <= max(gw, bw) * 0.75
                    overlap_x = min(gx2, b["x2"]) - max(gx1, b["x1"]) >= -max(gw, bw) * 0.25
                    v_gap = b["y1"] - gy2 if b["y1"] >= gy1 else gy1 - b["y2"]
                    vert_ok = -max(avg_h, bh) * 1.1 <= v_gap <= max(avg_h, bh) * 1.65
                    size_ok = 0.35 <= (avg_h / bh) <= 2.8
                    if horiz_ok and overlap_x and vert_ok and size_ok:
                        group.append(b)
                        used[j] = True
                        changed = True

            group.sort(key=lambda g: (g["y1"], g["x1"]))
            full_text = " ".join(g["text"] for g in group if g["text"]).strip()
            alnum = re.sub(r"[^A-Z0-9]", "", full_text)
            if len(alnum) < 4 or sum(c.isdigit() for c in alnum) < 3:
                continue
            avg_conf = sum(g["conf"] for g in group) / len(group)
            merged.append({
                "x1": min(g["x1"] for g in group),
                "y1": min(g["y1"] for g in group),
                "x2": max(g["x2"] for g in group),
                "y2": max(g["y2"] for g in group),
                "text": full_text,
                "conf": round(avg_conf, 3),
            })
        return merged

    def read_plate_crop(self, crop: np.ndarray) -> Tuple[str, float, float]:
        """Đọc OCR trên vùng ảnh biển số; thử cả ảnh deskew và ảnh tăng cường, chọn kết quả tự tin nhất."""
        if crop is None or crop.size == 0:
            return "", 0.0, 0.0
        sharpness = self.measure_sharpness(crop)
        ocr = self.get_ocr()

        candidates = []
        deskewed = self.deskew_plate_crop(crop)
        enhanced = self.enhance_plate_crop(deskewed)
        variants = [enhanced, deskewed]
        if sharpness < 160.0:
            variants.append(self.mitigate_motion_blur(enhanced))

        for var in variants:
            ch, cw = var.shape[:2]
            if cw < 240:
                scale = 240.0 / max(1, cw)
                var = cv2.resize(var, (int(cw * scale), max(24, int(ch * scale))), interpolation=cv2.INTER_CUBIC)
            res, _ = ocr(var)
            if not res:
                continue
            res_sorted = sorted(res, key=lambda item: sum(pt[1] for pt in item[0]) / 4.0)
            parts = [self._clean_ocr_chunk(item[1]) for item in res_sorted if self._clean_ocr_chunk(item[1])]
            if not parts:
                continue
            joined = " ".join(parts)
            avg_conf = sum(float(item[2]) for item in res_sorted) / len(res_sorted)
            norm = normalize_plate(joined, ocr_confidence=avg_conf, allow_ocr_fix=True)
            score = avg_conf + (0.2 if (norm.valid and norm.is_car) else 0.0)
            candidates.append((score, joined, round(avg_conf, 3)))
            if norm.valid and norm.is_car and avg_conf >= 0.85:
                break

        if not candidates:
            return "", 0.0, round(sharpness, 1)
        candidates.sort(key=lambda x: x[0], reverse=True)
        _, best_txt, best_conf = candidates[0]
        return best_txt, best_conf, round(sharpness, 1)

    def detect_vehicles_and_plates(self, frame: np.ndarray, plate_conf: float = 0.35, car_conf: float = 0.40) -> Dict[str, Any]:
        """
        Phát hiện phương tiện và biển số trong khung hình:
          - Dùng YOLO `bien_so.onnx` để tìm khung biển số.
          - Dùng YOLO `car.onnx` / `loai_xe.onnx` nếu có để tìm khung ô tô;
            nếu chưa có model car riêng, suy ra vùng xe bao quanh biển số để Tracking ổn định.
        """
        if frame is None or frame.size == 0:
            return {"plates": [], "vehicles": []}
        H, W = frame.shape[:2]

        plates = []
        yolo_plate = self.get_model("bien_so")
        if yolo_plate is not None:
            for yd in yolo_plate.detect(frame, conf_thres=plate_conf):
                x1, y1, x2, y2 = yd["bbox"]
                pad_x, pad_y = (x2 - x1) * 0.08, (y2 - y1) * 0.10
                px1 = max(0, int((x1 - pad_x) * W))
                py1 = max(0, int((y1 - pad_y) * H))
                px2 = min(W, int((x2 + pad_x) * W))
                py2 = min(H, int((y2 + pad_y) * H))
                crop = frame[py1:py2, px1:px2]
                txt, ocr_conf, sharp = self.read_plate_crop(crop)
                norm = normalize_plate(txt, ocr_confidence=ocr_conf, allow_ocr_fix=True) if txt else None
                plates.append({
                    "bbox": yd["bbox"],
                    "det_conf": yd["conf"],
                    "raw_ocr": txt,
                    "ocr_conf": ocr_conf,
                    "sharpness": sharp,
                    "normalized": norm.to_dict() if norm else None,
                    "source": "yolo+ocr",
                })

        # Fallback toàn ảnh bằng RapidOCR nếu YOLO biển số chưa bắt được (hoặc chưa có model)
        if not plates:
            res, _ = self.get_ocr()(frame, use_cls=False)
            raw_items = []
            if res:
                for poly, txt, conf in res:
                    cleaned = self._clean_ocr_chunk(txt)
                    if len(re.sub(r"[^A-Z0-9]", "", cleaned)) < 2 or float(conf) < 0.45:
                        continue
                    xs, ys = [float(p[0]) for p in poly], [float(p[1]) for p in poly]
                    raw_items.append({
                        "x1": max(0.0, min(xs)),
                        "y1": max(0.0, min(ys)),
                        "x2": min(float(W), max(xs)),
                        "y2": min(float(H), max(ys)),
                        "text": cleaned,
                        "conf": float(conf),
                    })
            for d in self._merge_two_line_items(raw_items):
                bx1, by1 = max(0.0, d["x1"] / W), max(0.0, d["y1"] / H)
                bx2, by2 = min(1.0, d["x2"] / W), min(1.0, d["y2"] / H)
                norm = normalize_plate(d["text"], ocr_confidence=d["conf"], allow_ocr_fix=True)
                plates.append({
                    "bbox": (bx1, by1, bx2, by2),
                    "det_conf": d["conf"],
                    "raw_ocr": d["text"],
                    "ocr_conf": d["conf"],
                    "sharpness": self.measure_sharpness(frame[int(d["y1"]):int(d["y2"]), int(d["x1"]):int(d["x2"])]),
                    "normalized": norm.to_dict(),
                    "source": "ocr_fallback",
                })

        vehicles = []
        yolo_car = self.get_model("car") or self.get_model("loai_xe")
        if yolo_car is not None:
            for cd in yolo_car.detect(frame, conf_thres=car_conf):
                vehicles.append({"bbox": cd["bbox"], "conf": cd["conf"], "cls_name": cd["name"], "source": "yolo"})

        # Nếu chưa có model car riêng hoặc có biển số chưa ghép được xe -> tạo khung xe ước lượng quanh biển số để track
        for p in plates:
            px1, py1, px2, py2 = p["bbox"]
            pcx, pcy = (px1 + px2) / 2.0, (py1 + py2) / 2.0
            matched = any(vx1 <= pcx <= vx2 and vy1 <= pcy <= vy2 for v in vehicles for vx1, vy1, vx2, vy2 in [v["bbox"]])
            if not matched:
                pw, ph = px2 - px1, py2 - py1
                vx1 = max(0.0, pcx - pw * 2.2)
                vy1 = max(0.0, pcy - ph * 4.2)
                vx2 = min(1.0, pcx + pw * 2.2)
                vy2 = min(1.0, pcy + ph * 2.2)
                vehicles.append({"bbox": (vx1, vy1, vx2, vy2), "conf": p["det_conf"], "cls_name": "CAR", "source": "plate_anchor"})

        return {"plates": plates, "vehicles": vehicles}


class CameraChannel:
    """Quản lý một kênh camera (live webcam/stream hoặc nhận frame qua API/upload)."""

    def __init__(self, camera_id: str, title: str, source: Optional[Any] = None, timeout_sec: float = 5.0):
        self.camera_id = camera_id
        self.title = title
        self.source = source
        self.timeout_sec = float(timeout_sec)
        self.lock = threading.RLock()
        self.latest_frame: Optional[np.ndarray] = None
        self.latest_annotated_jpeg: bytes = self._make_placeholder(f"{camera_id}: Cho tin hieu camera...")
        self.last_frame_ts: float = 0.0
        self.connected: bool = False
        self.last_detections: Dict[str, Any] = {"tracks": [], "plates": [], "slot_states": {}}
        self.error: str = ""
        self._cap = None
        self._running = False
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def _make_placeholder(msg: str) -> bytes:
        img = np.zeros((420, 760, 3), dtype=np.uint8)
        img[:] = (18, 24, 38)
        cv2.putText(img, "CK-HTTM SMART INSPECTION PARKING", (36, 175), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (56, 189, 248), 2)
        cv2.putText(img, msg, (36, 225), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (226, 232, 240), 2)
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        return buf.tobytes() if ok else b""

    def start_capture(self, source: Any):
        self.stop_capture()
        self.source = source
        self._running = True
        self._thread = threading.Thread(target=self._capture_loop, name=f"cam_{self.camera_id}", daemon=True)
        self._thread.start()

    def stop_capture(self):
        self._running = False
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None

    def _capture_loop(self):
        be = cv2.CAP_DSHOW if (os.name == "nt" and isinstance(self.source, int)) else cv2.CAP_ANY
        cap = cv2.VideoCapture(self.source, be)
        if not cap or not cap.isOpened():
            with self.lock:
                self.connected = False
                self.error = f"Không mở được nguồn camera {self.source}"
                self.latest_annotated_jpeg = self._make_placeholder(f"{self.camera_id}: Mat ket noi ({self.source})")
            return
        self._cap = cap
        while self._running:
            ok, frame = cap.read()
            if not ok or frame is None:
                with self.lock:
                    self.connected = False
                    self.error = "Mất tín hiệu khung hình"
                time.sleep(0.2)
                continue
            self.push_frame(frame)
            time.sleep(0.03)
        cap.release()

    def push_frame(self, frame: np.ndarray):
        with self.lock:
            self.latest_frame = frame.copy()
            self.last_frame_ts = time.time()
            self.connected = True
            self.error = ""

    def mark_disconnected(self, reason: str = "Camera mất kết nối"):
        with self.lock:
            self.connected = False
            self.error = reason
            self.latest_annotated_jpeg = self._make_placeholder(f"{self.camera_id}: {reason}")

    def is_healthy(self) -> bool:
        with self.lock:
            if not self.connected or self.last_frame_ts <= 0:
                return False
            return (time.time() - self.last_frame_ts) <= self.timeout_sec

    def get_status(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "camera_id": self.camera_id,
                "title": self.title,
                "connected": self.is_healthy(),
                "source": str(self.source) if self.source is not None else "API_STREAM",
                "last_frame_ts": self.last_frame_ts,
                "error": self.error,
                "last_detections": self.last_detections,
            }
