# -*- coding: utf-8 -*-
"""
Module Camera Dataset Collector (Mục 4):
  - Hỗ trợ USB Webcam, IP Camera, RTSP, Video MP4 cho 3 camera (entry, parking, exit).
  - Chụp ảnh theo khoảng thời gian, khi phát hiện phương tiện, khi có biển số mới,
    khi góc nhìn thay đổi (IoU/dịch chuyển), hoặc khi có nhiều phương tiện đồng thời.
  - Tự động loại bỏ khung hình trùng lặp (SHA256 / dHash) và ảnh quá mờ (Laplacian).
  - Lưu ảnh gốc + metadata JSON (camera, timestamp, session_id, source, reason).
"""

import argparse
import hashlib
import json
from pathlib import Path
import time
from typing import Dict, List, Optional

import cv2
import numpy as np


def compute_dhash(img: np.ndarray, hash_size: int = 8) -> int:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    resized = cv2.resize(gray, (hash_size + 1, hash_size))
    diff = resized[:, 1:] > resized[:, :-1]
    val = 0
    for i, bit in enumerate(diff.flatten()):
        if bit:
            val |= 1 << i
    return val


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def measure_sharpness(img: np.ndarray) -> float:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


class CameraDatasetCollector:
    def __init__(
        self,
        out_root: Path,
        session_id: str,
        camera_role: str,
        source_desc: str,
        min_sharpness: float = 45.0,
        min_dhash_dist: int = 6,
        interval_sec: float = 2.0,
    ):
        self.out_dir = Path(out_root) / session_id / camera_role
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.session_id = session_id
        self.camera_role = camera_role
        self.source_desc = source_desc
        self.min_sharpness = float(min_sharpness)
        self.min_dhash_dist = int(min_dhash_dist)
        self.interval_sec = float(interval_sec)

        self._seen_sha256: set = set()
        self._last_dhash: Optional[int] = None
        self._last_save_ts: float = 0.0
        self._seen_plates: set = set()
        self._last_centers: List[tuple] = []
        self.saved_count = 0
        self.skipped_blur = 0
        self.skipped_dup = 0

    def should_capture(
        self,
        frame: np.ndarray,
        detected_cars: Optional[List[tuple]] = None,
        detected_plates: Optional[List[str]] = None,
        now_ts: Optional[float] = None,
    ) -> tuple[bool, str]:
        ts = now_ts if now_ts is not None else time.time()
        sharp = measure_sharpness(frame)
        if sharp < self.min_sharpness:
            self.skipped_blur += 1
            return False, f"too_blurry({sharp:.1f})"

        dh = compute_dhash(frame)
        if self._last_dhash is not None and hamming_distance(dh, self._last_dhash) < self.min_dhash_dist:
            self.skipped_dup += 1
            return False, "near_duplicate"

        reason = ""
        cars = detected_cars or []
        plates = [p for p in (detected_plates or []) if p]

        new_plate = any(p not in self._seen_plates for p in plates)
        if new_plate:
            reason = "new_plate"
        elif len(cars) >= 2:
            reason = "multi_vehicle"
        elif cars and self._viewpoint_changed(cars):
            reason = "viewpoint_changed"
        elif cars and (ts - self._last_save_ts) >= self.interval_sec:
            reason = "vehicle_detected_interval"
        elif (ts - self._last_save_ts) >= self.interval_sec * 2.5:
            reason = "periodic_interval"

        if not reason:
            return False, "no_trigger"
        return True, reason

    def _viewpoint_changed(self, cars: List[tuple]) -> bool:
        centers = [((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0) for b in cars]
        if len(centers) != len(self._last_centers):
            return True
        for (cx1, cy1), (cx2, cy2) in zip(centers, self._last_centers):
            if abs(cx1 - cx2) > 0.06 or abs(cy1 - cy2) > 0.06:
                return True
        return False

    def save_frame(
        self,
        frame: np.ndarray,
        reason: str,
        detected_cars: Optional[List[tuple]] = None,
        detected_plates: Optional[List[str]] = None,
        now_ts: Optional[float] = None,
    ) -> Optional[Path]:
        ts = now_ts if now_ts is not None else time.time()
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        if not ok:
            return None
        raw_bytes = buf.tobytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        if sha in self._seen_sha256:
            self.skipped_dup += 1
            return None

        self._seen_sha256.add(sha)
        self._last_dhash = compute_dhash(frame)
        self._last_save_ts = ts
        if detected_plates:
            self._seen_plates.update(p for p in detected_plates if p)
        if detected_cars:
            self._last_centers = [((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0) for b in detected_cars]

        fname = f"{self.camera_role}_{time.strftime('%Y%m%d_%H%M%S')}_{self.saved_count:04d}.jpg"
        img_path = self.out_dir / fname
        img_path.write_bytes(raw_bytes)

        meta = {
            "image": fname,
            "camera": self.camera_role,
            "session_id": self.session_id,
            "source": self.source_desc,
            "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "trigger_reason": reason,
            "sharpness": round(measure_sharpness(frame), 2),
            "sha256": sha,
        }
        img_path.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        self.saved_count += 1
        return img_path


def run_capture(source: str, session_id: str, camera_role: str, out_root: Path, max_frames: int = 50, interval_sec: float = 1.5):
    src = int(source) if source.isdigit() else source
    cap = cv2.VideoCapture(src)
    if not cap or not cap.isOpened():
        raise RuntimeError(f"Không mở được nguồn camera/video: {source}")

    collector = CameraDatasetCollector(out_root, session_id, camera_role, str(source), interval_sec=interval_sec)
    try:
        while collector.saved_count < max_frames:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            do_cap, reason = collector.should_capture(frame)
            if do_cap:
                collector.save_frame(frame, reason)
            time.sleep(0.05)
    finally:
        cap.release()

    return {
        "saved": collector.saved_count,
        "skipped_blur": collector.skipped_blur,
        "skipped_dup": collector.skipped_dup,
        "out_dir": str(collector.out_dir),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Camera Dataset Collector (USB/IP/RTSP/MP4)")
    ap.add_argument("--source", required=True, help="Webcam index (0,1), RTSP URL, hoặc file MP4")
    ap.add_argument("--session", required=True)
    ap.add_argument("--camera", choices=["entry", "parking", "exit"], required=True)
    ap.add_argument("--out", default="raw")
    ap.add_argument("--max-frames", type=int, default=50)
    ap.add_argument("--interval", type=float, default=1.5)
    args = ap.parse_args()
    print(json.dumps(run_capture(args.source, args.session, args.camera, Path(args.out), args.max_frames, args.interval), ensure_ascii=False, indent=2))
