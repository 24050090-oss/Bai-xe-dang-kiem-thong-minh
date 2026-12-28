# -*- coding: utf-8 -*-
"""
Quản lý tiến trình AI Training Center (Mục 20):
  - Đọc số liệu thật từ báo cáo, manifest, results.csv và trọng số mô hình.
  - Khởi chạy / dừng an toàn các tiến trình thu thập, làm sạch, gán nhãn, chia dataset,
    huấn luyện YOLO11, huấn luyện CRNN OCR, đánh giá Test và triển khai trọng số đã phê duyệt.
"""

import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from smart_parking.config import BASE_DIR, MODELS_DIR

ROOT = Path(BASE_DIR)
KIT_DIR = ROOT / "SmartParking_AI_Training_Kit" / "SmartParking_AI"
REPORTS_DIR = ROOT / "reports"


def _read_json(p: Path, default=None):
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _read_csv_rows(p: Path) -> List[Dict[str, Any]]:
    if not p.is_file():
        return []
    try:
        with p.open(encoding="utf-8", newline="") as f:
            return [{k.strip(): v.strip() for k, v in r.items() if k} for r in csv.DictReader(f)]
    except Exception:
        return []


class TrainingManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._active_job: str = ""
        self._started_at: float = 0.0
        self._last_exit_code: Optional[int] = None
        self._log_tail: List[str] = []

    def _python_bin(self) -> str:
        venv_py = ROOT / ".venv_ai" / "Scripts" / "python.exe"
        return str(venv_py) if venv_py.is_file() else sys.executable

    def _watch_proc(self, proc: subprocess.Popen):
        assert proc.stdout is not None
        for line in proc.stdout:
            with self._lock:
                self._log_tail.append(line.rstrip())
                if len(self._log_tail) > 80:
                    self._log_tail.pop(0)
        rc = proc.wait()
        with self._lock:
            self._last_exit_code = rc
            if self._proc is proc:
                self._proc = None

    def start_job(self, job: str, params: Optional[Dict] = None) -> Dict[str, Any]:
        params = params or {}
        py = self._python_bin()
        cmd_map = {
            "audit": [py, str(KIT_DIR / "env_audit.py")],
            "collect": [py, str(KIT_DIR / "collect_datasets.py")],
            "clean": [py, str(KIT_DIR / "clean_dataset.py")],
            "auto_label": [py, str(KIT_DIR / "auto_label.py"), "--limit", str(int(params.get("limit", 100)))],
            "prepare": [py, str(KIT_DIR / "prepare.py"), "--augment-train", str(int(params.get("augment_train", 1)))],
            "train_detector": [
                py,
                str(KIT_DIR / "train_detector.py"),
                "--epochs",
                str(int(params.get("epochs", 20))),
                "--export-onnx",
            ],
            "train_ocr": [
                py,
                str(KIT_DIR / "train_ocr.py"),
                "--epochs",
                str(int(params.get("epochs", 30))),
                "--force",
            ],
            "evaluate": [py, str(KIT_DIR / "evaluate.py")],
        }
        if job not in cmd_map:
            return {"ok": False, "error": f"Tác vụ không hợp lệ: {job}"}

        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return {"ok": False, "error": f"Đang có tiến trình chạy: {self._active_job}"}
            self._active_job = job
            self._started_at = time.time()
            self._last_exit_code = None
            self._log_tail = [f"$ {' '.join(cmd_map[job])}"]
            proc = subprocess.Popen(
                cmd_map[job],
                cwd=str(KIT_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self._proc = proc
            threading.Thread(target=self._watch_proc, args=(proc,), daemon=True).start()
        return {"ok": True, "job": job, "pid": proc.pid}

    def stop_job(self) -> Dict[str, Any]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                return {"ok": False, "error": "Không có tiến trình nào đang chạy"}
            self._proc.terminate()
            return {"ok": True, "stopped_job": self._active_job}

    def deploy_approved_detector(self, vision_engine=None) -> Dict[str, Any]:
        src_onnx = Path(MODELS_DIR) / "detector" / "best.onnx"
        src_pt = Path(MODELS_DIR) / "detector" / "best.pt"
        if not src_onnx.is_file() and not src_pt.is_file():
            return {"ok": False, "error": "Chưa có trọng số models/detector/best.onnx để triển khai"}
        deployed = []
        if src_onnx.is_file():
            dst_onnx = Path(MODELS_DIR) / "bien_so.onnx"
            if dst_onnx.is_file():
                shutil.copy2(dst_onnx, Path(MODELS_DIR) / "bien_so_backup.onnx")
            shutil.copy2(src_onnx, dst_onnx)
            deployed.append("bien_so.onnx")
        if src_pt.is_file():
            dst_pt = Path(MODELS_DIR) / "bien_so.pt"
            if dst_pt.is_file():
                shutil.copy2(dst_pt, Path(MODELS_DIR) / "bien_so_backup.pt")
            shutil.copy2(src_pt, dst_pt)
            deployed.append("bien_so.pt")
        if vision_engine is not None:
            with vision_engine._lock:
                vision_engine._models.clear()
        return {"ok": True, "deployed": deployed}

    def get_status(self) -> Dict[str, Any]:
        raw_dir = KIT_DIR / "raw"
        ann_dir = KIT_DIR / "annotations"
        quar_dir = KIT_DIR / "quarantine"
        img_exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

        raw_count = sum(1 for p in raw_dir.rglob("*") if p.is_file() and p.suffix.lower() in img_exts) if raw_dir.is_dir() else 0
        ann_files = [p for p in ann_dir.rglob("*.json") if not p.name.endswith(".hint.json") and not p.name.endswith(".seed.json")] if ann_dir.is_dir() else []
        need_review = 0
        verified = 0
        for af in ann_files:
            d = _read_json(af, {})
            if d.get("verified") or d.get("status") == "VERIFIED":
                verified += 1
            elif d.get("status") in ("NEED_REVIEW", "LOW_CONFIDENCE"):
                need_review += 1

        quar_count = sum(1 for p in quar_dir.rglob("*") if p.is_file() and p.suffix.lower() in img_exts) if quar_dir.is_dir() else 0

        det_rows = _read_csv_rows(Path(MODELS_DIR) / "detector" / "results.csv")
        ocr_rows = _read_csv_rows(Path(MODELS_DIR) / "ocr" / "training_results.csv")
        det_info = _read_json(Path(MODELS_DIR) / "detector" / "model_info.json", {})
        ocr_info = _read_json(Path(MODELS_DIR) / "ocr" / "model_config.json", {})
        env_audit = _read_json(REPORTS_DIR / "environment_audit.json", {})
        det_report = _read_json(REPORTS_DIR / "detector_report.json", {})
        ocr_report = _read_json(REPORTS_DIR / "ocr_report.json", {})
        ds_stats = _read_json(KIT_DIR / "dataset" / "dataset_statistics.json", {})

        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            elapsed = round(time.time() - self._started_at, 1) if running else 0.0
            proc_state = {
                "running": running,
                "active_job": self._active_job,
                "elapsed_sec": elapsed,
                "last_exit_code": self._last_exit_code,
                "log_tail": list(self._log_tail[-25:]),
            }

        return {
            "process": proc_state,
            "dataset": {
                "raw_images": raw_count,
                "labeled_images": len(ann_files),
                "verified_images": verified,
                "need_review_images": need_review,
                "quarantined_images": quar_count,
                "split_statistics": ds_stats,
            },
            "training": {
                "detector_history": det_rows[-50:],
                "ocr_history": ocr_rows[-50:],
                "detector_info": det_info,
                "ocr_info": ocr_info,
            },
            "evaluation": {
                "detector": det_report,
                "ocr": ocr_report,
            },
            "hardware": {
                "gpu_name": ((env_audit.get("packages") or {}).get("torch") or {}).get("gpu_name", "Checking"),
                "vram_gb": ((env_audit.get("packages") or {}).get("torch") or {}).get("vram_gb", 0),
                "cuda_available": ((env_audit.get("packages") or {}).get("torch") or {}).get("cuda_available", False),
                "recommended": env_audit.get("recommended_config", {}),
            },
            "active_weights": {
                "detector_bien_so_onnx": (Path(MODELS_DIR) / "bien_so.onnx").is_file(),
                "detector_best_pt": (Path(MODELS_DIR) / "detector" / "best.pt").is_file(),
                "ocr_best_pt": (Path(MODELS_DIR) / "ocr" / "best.pt").is_file(),
            },
        }
