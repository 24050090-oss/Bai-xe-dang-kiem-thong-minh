# -*- coding: utf-8 -*-
"""
Huấn luyện Detector YOLO11 (Mục 10 & Mục 13):
  - Tự lựa chọn yolo11n / yolo11s / yolo11m phù hợp VRAM GPU thực tế.
  - Hỗ trợ Mixed Precision (AMP), AdamW, patience=20, seed=42, fliplr=0, flipud=0.
  - Hỗ trợ --resume tiếp tục từ checkpoint bị gián đoạn.
  - Xuất tách biệt trọng số & kết quả vào models/detector/ (best.pt, last.pt, results.csv, plots, best.onnx, model_info.json).
"""

import argparse
import datetime
import json
from pathlib import Path
import shutil

import torch
from ultralytics import YOLO

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def auto_select_hardware_defaults():
    if not torch.cuda.is_available():
        return {"model": "yolo11n.pt", "imgsz": 640, "batch": 4, "device": "cpu", "amp": False}
    vram_gb = torch.cuda.get_device_properties(0).total_memory / 1e9
    if vram_gb >= 8.0:
        return {"model": "yolo11s.pt", "imgsz": 960, "batch": 8, "device": "0", "amp": True}
    return {"model": "yolo11n.pt", "imgsz": 640, "batch": 4, "device": "0", "amp": True}


def main():
    hw = auto_select_hardware_defaults()
    p = argparse.ArgumentParser(description="Train YOLO11 Detector for CK-HTTM")
    p.add_argument("--data", default="dataset/data.yaml")
    p.add_argument("--epochs", type=int, default=100)
    p.add_argument("--imgsz", type=int, default=hw["imgsz"])
    p.add_argument("--batch", type=int, default=hw["batch"])
    p.add_argument("--device", default=hw["device"])
    p.add_argument("--model", default=hw["model"])
    p.add_argument("--lr0", type=float, default=0.002)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--export-dir", default=str(ROOT / "models" / "detector"))
    p.add_argument("--export-onnx", action="store_true")
    a = p.parse_args()

    run_name = "parking"
    project_dir = str(HERE / "runs" / "detector")
    last_ckpt = Path(project_dir) / run_name / "weights" / "last.pt"

    if a.resume and last_ckpt.is_file():
        yolo = YOLO(str(last_ckpt))
        yolo.train(resume=True)
    else:
        yolo = YOLO(a.model)
        yolo.train(
            data=a.data,
            epochs=a.epochs,
            imgsz=a.imgsz,
            batch=a.batch,
            device=a.device,
            optimizer="AdamW",
            lr0=a.lr0,
            amp=hw["amp"] and a.device != "cpu",
            workers=0,
            patience=20,
            seed=42,
            fliplr=0.0,
            flipud=0.0,
            degrees=5.0,
            mosaic=0.3,
            project=project_dir,
            name=run_name,
            exist_ok=True,
            plots=True,
        )

    run_dir = Path(project_dir) / run_name
    exp_dir = Path(a.export_dir)
    exp_dir.mkdir(parents=True, exist_ok=True)

    artifacts = [
        ("weights/best.pt", "best.pt"),
        ("weights/last.pt", "last.pt"),
        ("results.csv", "results.csv"),
        ("confusion_matrix.png", "confusion_matrix.png"),
        ("PR_curve.png", "PR_curve.png"),
        ("F1_curve.png", "F1_curve.png"),
        ("results.png", "results.png"),
    ]
    copied = []
    for src_rel, dst_name in artifacts:
        src_p = run_dir / src_rel
        if src_p.is_file():
            shutil.copy2(src_p, exp_dir / dst_name)
            copied.append(dst_name)

    best_pt = exp_dir / "best.pt"
    if a.export_onnx and best_pt.is_file():
        exported = Path(YOLO(str(best_pt)).export(format="onnx", imgsz=a.imgsz, opset=12, simplify=True))
        target_onnx = exp_dir / "best.onnx"
        if exported.resolve() != target_onnx.resolve():
            shutil.copy2(exported, target_onnx)
        copied.append("best.onnx")

    info = {
        "model_type": "YOLO_DETECTOR",
        "base_weights": a.model,
        "trained_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "version": "1.0.0",
        "classes": {0: "car", 1: "plate1", 2: "plate2"},
        "imgsz": a.imgsz,
        "epochs_requested": a.epochs,
        "device": a.device,
        "gpu_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
        "dataset_yaml": str(Path(a.data).resolve()),
        "exported_files": copied,
    }
    (exp_dir / "model_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Exported detector ->", exp_dir)


if __name__ == "__main__":
    main()
