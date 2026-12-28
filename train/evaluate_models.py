# -*- coding: utf-8 -*-
"""
Script đánh giá thực nghiệm mô hình AI hiện có trên dữ liệu thật trong `datasets/` (Mục 18 & 20):
  - Không tạo kết quả giả lập: đo trực tiếp trên tập ảnh & nhãn thật hiện có.
  - Đo Precision / Recall phát hiện khung biển số (IoU >= 0.5) của `models/bien_so.onnx`.
  - Đo thời gian xử lý trung bình mỗi khung hình (latency ms).
  - Đo độ chính xác OCR + chuẩn hóa biển số trên các ảnh có ground truth trong `plate_texts.csv`.
"""

import csv
import json
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from smart_parking.plate_normalizer import normalize_plate, strip_plate_noise
from smart_parking.tracker import compute_iou
from smart_parking.vision import VisionEngine


def load_yolo_boxes(lbl_path: str):
    boxes = []
    if not os.path.isfile(lbl_path):
        return boxes
    with open(lbl_path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            v = line.split()
            if len(v) == 5:
                xc, yc, w, h = map(float, v[1:])
                boxes.append((xc - w / 2.0, yc - h / 2.0, xc + w / 2.0, yc + h / 2.0))
    return boxes


def evaluate_plate_detection(vision: VisionEngine, max_images: int = 80):
    img_dir = os.path.join(ROOT, "datasets", "bien_so", "images")
    lbl_dir = os.path.join(ROOT, "datasets", "bien_so", "labels")
    detector = vision.get_model("bien_so")
    if detector is None:
        return {"available": False, "reason": "Không tìm thấy models/bien_so.onnx"}

    files = sorted(f for f in os.listdir(img_dir) if f.lower().endswith((".jpg", ".jpeg", ".png")))[:max_images]
    tp = fp = fn = 0
    latencies = []

    for fn_name in files:
        ip = os.path.join(img_dir, fn_name)
        lp = os.path.join(lbl_dir, os.path.splitext(fn_name)[0] + ".txt")
        gt_boxes = load_yolo_boxes(lp)
        if not os.path.isfile(lp):
            continue
        img = cv2.imdecode(np.fromfile(ip, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        t0 = time.perf_counter()
        preds = detector.detect(img, conf_thres=0.35)
        latencies.append((time.perf_counter() - t0) * 1000.0)

        matched_gt = set()
        for p in preds:
            best_iou, best_gi = 0.0, -1
            for gi, gb in enumerate(gt_boxes):
                if gi in matched_gt:
                    continue
                iou = compute_iou(p["bbox"], gb)
                if iou > best_iou:
                    best_iou, best_gi = iou, gi
            if best_iou >= 0.50 and best_gi >= 0:
                tp += 1
                matched_gt.add(best_gi)
            else:
                fp += 1
        fn += len(gt_boxes) - len(matched_gt)

    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "available": True,
        "images_evaluated": len(latencies),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
    }


def evaluate_ocr_on_csv(vision: VisionEngine):
    csv_path = os.path.join(ROOT, "datasets", "bien_so", "plate_texts.csv")
    img_dir = os.path.join(ROOT, "datasets", "bien_so", "images")
    if not os.path.isfile(csv_path):
        return {"available": False, "reason": "Không tìm thấy plate_texts.csv"}

    rows = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        for r in csv.reader(f):
            if len(r) >= 2 and r[0] != "image" and r[1].strip():
                rows.append((r[0], r[1].strip()))

    total = exact = 0
    latencies = []
    details = []
    for fname, gt_raw in rows:
        ip = os.path.join(img_dir, fname)
        if not os.path.isfile(ip):
            continue
        img = cv2.imdecode(np.fromfile(ip, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        t0 = time.perf_counter()
        res = vision.detect_vehicles_and_plates(img)
        latencies.append((time.perf_counter() - t0) * 1000.0)
        gt_canon = strip_plate_noise(gt_raw)
        pred_raw = res["plates"][0]["raw_ocr"] if res["plates"] else ""
        pred_canon = strip_plate_noise(pred_raw)
        ok = (pred_canon == gt_canon)
        total += 1
        if ok:
            exact += 1
        details.append({"image": fname, "gt": gt_canon, "pred": pred_canon, "match": ok})

    return {
        "available": True,
        "samples": total,
        "exact_matches": exact,
        "full_plate_accuracy": round(exact / total, 4) if total else 0.0,
        "avg_pipeline_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "sample_details": details,
    }


def main():
    vision = VisionEngine()
    det_metrics = evaluate_plate_detection(vision)
    ocr_metrics = evaluate_ocr_on_csv(vision)
    report = {
        "plate_detection_bien_so_onnx": det_metrics,
        "end_to_end_ocr_on_plate_texts_csv": ocr_metrics,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
