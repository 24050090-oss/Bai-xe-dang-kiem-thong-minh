# -*- coding: utf-8 -*-
"""
Kiểm tra toàn diện môi trường phần cứng, phần mềm, camera, API và khuyến nghị cấu hình train (Mục 2).
"""

import json
import os
from pathlib import Path
import platform
import shutil
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
REPORT_PATH = ROOT / "reports" / "environment_audit.json"


def check_module(name: str):
    try:
        m = __import__(name)
        info = {"installed": True, "version": str(getattr(m, "__version__", "installed"))}
        if name == "torch":
            info["cuda_available"] = bool(m.cuda.is_available())
            info["device_count"] = int(m.cuda.device_count())
            if m.cuda.is_available():
                props = m.cuda.get_device_properties(0)
                info["gpu_name"] = props.name
                info["vram_gb"] = round(props.total_memory / 1e9, 2)
        return info
    except Exception as e:
        return {"installed": False, "error": f"{type(e).__name__}: {e}"}


def recommend_training_config(torch_info: dict) -> dict:
    vram = float(torch_info.get("vram_gb", 0.0)) if torch_info.get("cuda_available") else 0.0
    if vram >= 8.0:
        return {"yolo_model": "yolo11s.pt", "imgsz": 960, "batch": 16, "device": "0", "amp": True, "ocr_batch": 64}
    if vram >= 3.5:
        return {"yolo_model": "yolo11n.pt", "imgsz": 640, "batch": 4, "device": "0", "amp": True, "ocr_batch": 32, "note": "4GB VRAM: ưu tiên yolo11n imgsz=640 batch=4 (hoặc imgsz=960 batch=2)"}
    return {"yolo_model": "yolo11n.pt", "imgsz": 640, "batch": 4, "device": "cpu", "amp": False, "ocr_batch": 32}


def check_cameras(max_idx: int = 2):
    try:
        import cv2
        cams = []
        for idx in range(max_idx + 1):
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
            ok = bool(cap and cap.isOpened())
            if cap is not None:
                cap.release()
            cams.append({"index": idx, "available": ok})
        return cams
    except Exception as e:
        return [{"error": str(e)}]


def check_backend(url: str = "http://127.0.0.1:8080/api/health"):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": str(e)}


def run_audit() -> dict:
    du = shutil.disk_usage(ROOT)
    ram_gb = None
    try:
        import psutil
        ram_gb = round(psutil.virtual_memory().total / 1e9, 2)
    except Exception:
        pass

    torch_info = check_module("torch")
    report = {
        "python": sys.version,
        "executable": sys.executable,
        "os": platform.platform(),
        "cpu_threads": os.cpu_count(),
        "ram_gb": ram_gb,
        "disk_free_gb": round(du.free / 1e9, 2),
        "disk_total_gb": round(du.total / 1e9, 2),
        "packages": {
            "torch": torch_info,
            "torchvision": check_module("torchvision"),
            "ultralytics": check_module("ultralytics"),
            "cv2": check_module("cv2"),
            "onnxruntime": check_module("onnxruntime"),
            "rapidocr_onnxruntime": check_module("rapidocr_onnxruntime"),
            "paddleocr": check_module("paddleocr"),
            "imagehash": check_module("imagehash"),
            "PIL": check_module("PIL"),
        },
        "recommended_config": recommend_training_config(torch_info),
        "cameras": check_cameras(),
        "backend_api": check_backend(),
        "sqlite_db_exists": (ROOT / "data" / "smart_parking.db").is_file(),
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_audit(), ensure_ascii=False, indent=2))
