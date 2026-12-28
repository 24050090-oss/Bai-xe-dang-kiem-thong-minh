# -*- coding: utf-8 -*-
"""
Đánh giá độc lập toàn diện trên tập Test (Mục 13 & Mục 14):
  - Detector: Precision, Recall, mAP50, mAP50-95, F1 Score, FP, FN, Confusion Matrix.
  - OCR (CRNN best.pt + so sánh với RapidOCR pretrained): Character Accuracy, CER,
    Full Plate Accuracy, tỷ lệ UNKNOWN, tỷ lệ đúng 1 dòng vs 2 dòng.
  - Hiệu năng: FPS, Inference Time, OCR Time, End-to-End Latency, RAM/VRAM.
  - Xuất báo cáo thật tại reports/detector_report.json, reports/ocr_report.json,
    reports/camera_evaluation.json, reports/dataset_report.json.
"""

import argparse
import csv
import json
from pathlib import Path
import sys
import time

from PIL import Image
import numpy as np
import torch
from ultralytics import YOLO

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from plates import normalize, normalize_extended
from train_ocr import OCR, decode, image_tensor


def iou(a, b):
    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = w * h
    return inter / max(1, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def levenshtein(a: str, b: str) -> int:
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        ndp = [i]
        for j, cb in enumerate(b, 1):
            ndp.append(min(ndp[-1] + 1, dp[j] + 1, dp[j - 1] + (0 if ca == cb else 1)))
        dp = ndp
    return dp[-1]


@torch.no_grad()
def read_plate(model, im, kind, dev):
    parts = [im] if kind == "plate1" else [im.crop((0, 0, im.width, im.height // 2)), im.crop((0, im.height // 2, im.width, im.height))]
    if any(x.height < 1 or x.width < 1 for x in parts):
        return None, 0.0
    r = [decode(model(image_tensor(x).unsqueeze(0).to(dev))[:, 0].cpu()) for x in parts]
    raw = "".join(x[0] for x in r)
    ext = normalize_extended(raw)
    key = normalize(raw) or ext.get("plate_key") or (raw if len(raw) >= 4 else None)
    return key, min(x[1] for x in r)


def fraction(n, d):
    return round(n / d, 4) if d else None


def main():
    p = argparse.ArgumentParser(description="Evaluate Detector + OCR on Test Set")
    p.add_argument("--detector", default=str(ROOT / "models" / "detector" / "best.pt"))
    p.add_argument("--ocr", default=str(ROOT / "models" / "ocr" / "best.pt"))
    p.add_argument("--data", default="dataset")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--conf", type=float, default=0.35)
    p.add_argument("--ocr-conf", type=float, default=0.75)
    p.add_argument("--device", default="0" if torch.cuda.is_available() else "cpu")
    a = p.parse_args()

    root = Path(a.data)
    dev = "cuda:" + a.device if a.device.isdigit() else a.device

    det = YOLO(a.detector)
    ocr = None
    if Path(a.ocr).is_file():
        ocr = OCR().to(dev)
        ocr.load_state_dict(torch.load(a.ocr, map_location=dev, weights_only=True))
        ocr.eval()

    vision_baseline = None
    try:
        from smart_parking.vision import VisionEngine
        vision_baseline = VisionEngine()
    except Exception:
        vision_baseline = None

    m = det.val(
        data=str(root / "data.yaml"),
        split="test",
        imgsz=a.imgsz,
        device=a.device,
        workers=0,
        plots=True,
        project=str(HERE / "runs" / "evaluation"),
        name="detector",
        exist_ok=True,
    )

    prec = float(m.box.mp)
    rec = float(m.box.mr)
    f1 = round((2 * prec * rec / (prec + rec)), 4) if (prec + rec) > 0 else 0.0

    # Đếm FP/FN + Latency + OCR trên từng ảnh Test
    tp = fp = fn = 0
    total_plates = gt_correct = detected_readable = e2e_correct = pred_count = unknown = 0
    line1_tot = line1_ok = line2_tot = line2_ok = 0
    char_edits = char_total = 0
    rapid_ok = rapid_char_edits = 0
    det_lats = []
    ocr_lats = []
    e2e_lats = []
    per_camera = {}
    cases = []

    test_manifest = root / "test_manifest.json"
    if not test_manifest.is_file():
        test_manifest = root / "test.json"

    for d in json.loads(test_manifest.read_text(encoding="utf-8")):
        im = Image.open(root / d["image"]).convert("RGB")
        t_start = time.perf_counter()

        gt_all = d["objects"]
        gt_plates = [x for x in gt_all if x["class"].startswith("plate")]
        readable = [i for i, x in enumerate(gt_plates) if x.get("text")]
        total_plates += len(readable)

        if ocr is not None:
            for i in readable:
                g = gt_plates[i]
                gt_clean = g["text"].replace("/", "").upper()
                gt_norm = normalize(gt_clean) or normalize_extended(gt_clean).get("plate_key") or gt_clean
                t_o0 = time.perf_counter()
                k, c = read_plate(ocr, im.crop(g["box"]), g["class"], dev)
                ocr_lats.append((time.perf_counter() - t_o0) * 1000.0)
                pred_str = k or ""
                char_edits += levenshtein(pred_str, gt_norm)
                char_total += len(gt_norm)
                match = int(pred_str == gt_norm)
                gt_correct += match
                if g["class"] == "plate1":
                    line1_tot += 1
                    line1_ok += match
                else:
                    line2_tot += 1
                    line2_ok += match
                if vision_baseline is not None:
                    bgr_crop = np.asarray(im.crop(g["box"]))[:, :, ::-1]
                    r_txt, _rc, _rs = vision_baseline.read_plate_crop(bgr_crop)
                    r_clean = "".join(ch for ch in (r_txt or "").upper() if ch.isalnum())
                    r_norm = normalize(r_clean) or normalize_extended(r_clean).get("plate_key") or r_clean
                    rapid_char_edits += levenshtein(r_norm, gt_norm)
                    if r_norm == gt_norm:
                        rapid_ok += 1

        t_d0 = time.perf_counter()
        r = det.predict(im, device=a.device, imgsz=a.imgsz, conf=a.conf, verbose=False)[0]
        det_lats.append((time.perf_counter() - t_d0) * 1000.0)

        # TP/FP/FN cho tất cả class
        pred_all = []
        pred_plates = []
        for b in r.boxes:
            cls = int(b.cls.item())
            box = b.xyxy[0].cpu().tolist()
            score = float(b.conf.item())
            pred_all.append((cls, box, score))
            if cls in (1, 2):
                k, c = (read_plate(ocr, im.crop(tuple(map(int, box))), "plate1" if cls == 1 else "plate2", dev) if ocr else (None, 0.0))
                pred_plates.append((box, k if c >= a.ocr_conf else None, score))

        used_gt_all = set()
        for p_cls, p_box, _ in sorted(pred_all, key=lambda x: -x[2]):
            best_i = -1
            best_ov = 0.0
            for gi, g in enumerate(gt_all):
                if gi in used_gt_all or ["car", "plate1", "plate2"].index(g["class"]) != p_cls:
                    continue
                ov = iou(p_box, g["box"])
                if ov > best_ov:
                    best_ov, best_i = ov, gi
            if best_ov >= 0.5 and best_i >= 0:
                tp += 1
                used_gt_all.add(best_i)
            else:
                fp += 1
        fn += len(gt_all) - len(used_gt_all)

        pred_count += len(pred_plates)
        unknown += sum(x[1] is None for x in pred_plates)
        used_p = set()
        image_correct = 0
        for box, key, score in sorted(pred_plates, key=lambda x: -x[2]):
            cands = [(iou(box, g["box"]), i) for i, g in enumerate(gt_plates) if i not in used_p]
            ov, i = max(cands, default=(0.0, -1))
            if ov >= 0.5:
                used_p.add(i)
                if i in readable:
                    detected_readable += 1
                    gt_clean = gt_plates[i]["text"].replace("/", "").upper()
                    gt_norm = normalize(gt_clean) or normalize_extended(gt_clean).get("plate_key") or gt_clean
                    if key == gt_norm:
                        e2e_correct += 1
                        image_correct += 1

        e2e_ms = (time.perf_counter() - t_start) * 1000.0
        e2e_lats.append(e2e_ms)
        cam = d.get("camera", "unknown")
        per_camera.setdefault(cam, {"images": 0, "readable_gt": 0, "correct": 0})
        per_camera[cam]["images"] += 1
        per_camera[cam]["readable_gt"] += len(readable)
        per_camera[cam]["correct"] += image_correct
        cases.append({"image": d["image"], "camera": cam, "readable_gt": len(readable), "predicted_plates": len(pred_plates), "correct": image_correct})

    ram_mb = 0.0
    try:
        import psutil
        ram_mb = round(psutil.Process().memory_info().rss / 1e6, 1)
    except Exception:
        pass
    vram_mb = round(torch.cuda.max_memory_allocated() / 1e6, 1) if torch.cuda.is_available() else 0.0

    avg_det_ms = round(sum(det_lats) / len(det_lats), 2) if det_lats else 0.0
    avg_ocr_ms = round(sum(ocr_lats) / len(ocr_lats), 2) if ocr_lats else 0.0
    avg_e2e_ms = round(sum(e2e_lats) / len(e2e_lats), 2) if e2e_lats else 0.0

    detector_report = {
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "mAP50": round(float(m.box.map50), 4),
        "mAP50_95": round(float(m.box.map), 4),
        "f1_score": f1,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "avg_inference_ms": avg_det_ms,
        "fps": round(1000.0 / avg_det_ms, 2) if avg_det_ms > 0 else 0.0,
        "device": a.device,
    }
    cer = round(char_edits / char_total, 4) if char_total else None
    rapid_cer = round(rapid_char_edits / char_total, 4) if (char_total and vision_baseline is not None) else None
    ocr_report = {
        "readable_test_plates": total_plates,
        "character_accuracy": round(1.0 - cer, 4) if cer is not None else None,
        "cer": cer,
        "full_plate_accuracy_on_gt": fraction(gt_correct, total_plates),
        "line1_accuracy": fraction(line1_ok, line1_tot),
        "line2_accuracy": fraction(line2_ok, line2_tot),
        "abstained_rate": fraction(unknown, pred_count),
        "avg_ocr_ms": avg_ocr_ms,
        "rapidocr_pretrained_comparison": {
            "full_plate_accuracy_on_gt": fraction(rapid_ok, total_plates) if vision_baseline is not None else None,
            "character_accuracy": round(1.0 - rapid_cer, 4) if rapid_cer is not None else None,
            "cer": rapid_cer,
        },
    }
    cam_report = {
        "e2e_detected_readable": detected_readable,
        "e2e_exact_correct": e2e_correct,
        "e2e_exact_recall": fraction(e2e_correct, total_plates),
        "avg_e2e_latency_ms": avg_e2e_ms,
        "ram_mb": ram_mb,
        "vram_peak_mb": vram_mb,
        "per_camera": per_camera,
        "per_image": cases,
    }

    reports_dir = ROOT / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "detector_report.json").write_text(json.dumps(detector_report, indent=2), encoding="utf-8")
    (reports_dir / "ocr_report.json").write_text(json.dumps(ocr_report, indent=2), encoding="utf-8")
    (reports_dir / "camera_evaluation.json").write_text(json.dumps(cam_report, indent=2), encoding="utf-8")
    if (root / "dataset_statistics.json").is_file():
        (reports_dir / "dataset_report.json").write_text((root / "dataset_statistics.json").read_text(encoding="utf-8"), encoding="utf-8")

    # Vẫn giữ bản tương thích tại runs/evaluation/report.json
    legacy_path = HERE / "runs" / "evaluation" / "report.json"
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_path.write_text(json.dumps({"detector": detector_report, "ocr": ocr_report, "camera": cam_report}, indent=2), encoding="utf-8")
    print(json.dumps({"detector": detector_report, "ocr": ocr_report}, indent=2))


if __name__ == "__main__":
    main()
