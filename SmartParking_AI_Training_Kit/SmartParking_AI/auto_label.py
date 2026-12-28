# -*- coding: utf-8 -*-
"""
Module Tự động Gán nhãn Đề xuất (Auto Labeling - Mục 6):
  1. Phát hiện phương tiện (YOLO pretrained class car=2, truck=7, bus=5; LOẠI TRỪ xe máy class 3).
  2. Phát hiện biển số (models/bien_so.onnx hoặc YOLO detector).
  3. Gắn từng biển số vào đúng bounding box ô tô bao ngoài.
  4. Cắt biển số + OCR (RapidOCR) + phân biệt plate1 (1 dòng) / plate2 (2 dòng).
  5. Chuẩn hóa biển số (plates.normalize_extended).
  6. Phân loại độ tin cậy: HIGH_CONFIDENCE, NEED_REVIEW, LOW_CONFIDENCE, REJECTED, VERIFIED.
  7. Xuất nhãn đề xuất vào annotations/ + báo cáo hàng chờ xác minh reports/auto_label_report.json.
     Không tự coi pseudo-label là ground truth cho Validation/Test!
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
from typing import Dict, List, Optional

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from plates import normalize_extended
from smart_parking.vision import VisionEngine

IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def classify_plate_layout(crop: np.ndarray, raw_ocr: str) -> str:
    h, w = crop.shape[:2]
    ratio = w / max(1.0, float(h))
    return "plate2" if ratio < 2.15 else "plate1"


def format_ocr_text_for_layout(raw_ocr: str, ptype: str, display_plate: Optional[str]) -> str:
    cleaned = " ".join((raw_ocr or "").upper().split())
    alnum = re.sub(r"[^A-Z0-9]", "", cleaned)
    if not alnum:
        return ""
    if ptype == "plate2":
        parts = [re.sub(r"[^A-Z0-9]", "", p) for p in cleaned.split(" ") if re.sub(r"[^A-Z0-9]", "", p)]
        if len(parts) >= 2:
            return f"{parts[0]}/{''.join(parts[1:])}"
        if display_plate and "-" in display_plate:
            a, b = display_plate.split("-", 1)
            return f"{re.sub(r'[^A-Z0-9]', '', a)}/{re.sub(r'[^A-Z0-9]', '', b)}"
        if len(alnum) >= 6:
            split_at = max(2, len(alnum) - 5)
            return f"{alnum[:split_at]}/{alnum[split_at:]}"
        return ""
    return re.sub(r"[^A-Z0-9]", "", (display_plate or alnum))


def run_auto_label(
    raw_dir: Path,
    ann_dir: Path,
    report_path: Path,
    yolo_car_model: Optional[str] = "yolov8n.pt",
    overwrite: bool = False,
    limit: int = 0,
) -> Dict:
    vision = VisionEngine()
    car_detector = None
    if yolo_car_model:
        try:
            from ultralytics import YOLO
            car_detector = YOLO(yolo_car_model)
        except Exception:
            car_detector = None

    files = sorted(p for p in raw_dir.rglob("*") if p.is_file() and p.suffix.lower() in IMG_EXT)
    if limit > 0:
        files = files[:limit]

    tier_counts = Counter()
    processed = 0
    skipped_existing = 0
    need_review_queue = []
    ccby4_ocr_budget = {"train": 30, "valid": 30, "test": 10}

    for img_p in files:
        rel = img_p.relative_to(raw_dir)
        if len(rel.parts) < 3:
            continue
        target = ann_dir / rel.with_suffix(".json")
        if target.exists() and not overwrite:
            skipped_existing += 1
            continue

        seed_p = target.with_suffix(".seed.json")
        hint_p = target.with_suffix(".hint.json")
        seed_data = json.loads(seed_p.read_text(encoding="utf-8")) if seed_p.is_file() else {}
        hint_data = json.loads(hint_p.read_text(encoding="utf-8")) if hint_p.is_file() else {}

        if seed_data.get("is_negative_motorbike"):
            payload = {
                "image": rel.as_posix(),
                "group": rel.parts[0],
                "camera": rel.parts[1],
                "status": "VERIFIED",
                "verified": True,
                "is_negative_motorbike": True,
                "source": "cc_by_4_negative_motorbike",
                "objects": [],
            }
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tier_counts["VERIFIED_NEGATIVE_MOTORBIKE"] += 1
            processed += 1
            continue

        img = cv2.imdecode(np.fromfile(str(img_p), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        H, W = img.shape[:2]

        # 1. Phát hiện ô tô 4 bánh (COCO: 2=car, 5=bus, 7=truck; loại trừ 3=motorcycle, 1=bicycle)
        cars = []
        motorbikes = []
        if car_detector is not None:
            res = car_detector.predict(img, conf=0.35, verbose=False)[0]
            for b in res.boxes:
                cls_id = int(b.cls.item())
                conf = float(b.conf.item())
                x1, y1, x2, y2 = [max(0, min(W if i % 2 == 0 else H, int(round(v)))) for i, v in enumerate(b.xyxy[0].tolist())]
                if cls_id in (2, 5, 7) and (x2 - x1) >= 24 and (y2 - y1) >= 24:
                    cars.append({"box": [x1, y1, x2, y2], "conf": conf})
                elif cls_id in (1, 3):
                    motorbikes.append([x1, y1, x2, y2])

        # 2. Lấy ứng viên biển số: ưu tiên nhãn gốc (CC BY 4.0 seed hoặc YOLO GT local), fallback VisionEngine
        plate_candidates = []
        gt_plate_source = ""
        if seed_data.get("objects"):
            gt_plate_source = "cc_by_4"
            sp_tag = "train" if "ccby4_train_" in rel.as_posix() else ("valid" if "ccby4_valid_" in rel.as_posix() else ("test" if "ccby4_test_" in rel.as_posix() else ""))
            for o in seed_data["objects"]:
                x1, y1, x2, y2 = [int(v) for v in o["box"]]
                raw_ocr, ocr_c = "", 0.0
                if sp_tag and ccby4_ocr_budget.get(sp_tag, 0) > 0 and (x2 - x1) >= 75 and (y2 - y1) >= 18:
                    crop = img[y1:y2, x1:x2]
                    if crop.size > 0:
                        try:
                            rw = min(320, max(160, (x2 - x1) * 2))
                            rh = min(160, max(40, int(round(rw * (y2 - y1) / max(1, x2 - x1)))))
                            res, _ = vision.get_ocr()(cv2.resize(crop, (rw, rh), interpolation=cv2.INTER_CUBIC), use_cls=False)
                            if res:
                                parts = [vision._clean_ocr_chunk(it[1]) for it in sorted(res, key=lambda x: sum(pt[1] for pt in x[0]) / 4.0)]
                                cand = re.sub(r"[^A-Z0-9]", "", " ".join(parts).upper())
                                conf_v = sum(float(it[2]) for it in res) / len(res)
                                if 5 <= len(cand) <= 9 and any(c.isdigit() for c in cand) and conf_v >= 0.88:
                                    raw_ocr = " ".join(p for p in parts if p)
                                    ocr_c = conf_v
                                    ccby4_ocr_budget[sp_tag] -= 1
                        except Exception:
                            pass
                plate_candidates.append({
                    "box_px": [x1, y1, x2, y2],
                    "raw_ocr": raw_ocr,
                    "ocr_conf": round(float(ocr_c), 3),
                    "det_conf": 0.99,
                    "gt_box": True,
                })
        elif hint_data.get("yolo_label") and Path(hint_data["yolo_label"]).is_file():
            gt_plate_source = "local_yolo_gt"
            hint_txt = (hint_data.get("plate_hint") or "").strip()
            hint_alnum = re.sub(r"[^A-Z0-9]", "", hint_txt.upper())
            for line in Path(hint_data["yolo_label"]).read_text(encoding="utf-8").splitlines():
                parts = line.strip().split()
                if len(parts) < 5:
                    continue
                _, cx, cy, bw, bh = [float(v) for v in parts[:5]]
                x1 = max(0, int(round((cx - bw / 2.0) * W)))
                y1 = max(0, int(round((cy - bh / 2.0) * H)))
                x2 = min(W, int(round((cx + bw / 2.0) * W)))
                y2 = min(H, int(round((cy + bh / 2.0) * H)))
                if x2 - x1 < 6 or y2 - y1 < 6:
                    continue
                raw_txt, ocr_c = "", 0.0
                if len(hint_alnum) >= 6:
                    raw_txt, ocr_c = hint_txt, 0.99
                else:
                    crop = img[y1:y2, x1:x2]
                    if crop.size > 0:
                        try:
                            enh = vision.enhance_plate_crop(crop)
                            res, _ = vision.get_ocr()(enh, use_cls=False)
                            if res:
                                r_sorted = sorted(res, key=lambda it: sum(pt[1] for pt in it[0]) / 4.0)
                                chunks = [vision._clean_ocr_chunk(it[1]) for it in r_sorted if vision._clean_ocr_chunk(it[1])]
                                if chunks:
                                    raw_txt = " ".join(chunks)
                                    ocr_c = sum(float(it[2]) for it in r_sorted) / len(r_sorted)
                        except Exception:
                            pass
                    if not raw_txt and hint_txt:
                        raw_txt, ocr_c = hint_txt, 0.95
                plate_candidates.append({
                    "box_px": [x1, y1, x2, y2],
                    "raw_ocr": raw_txt,
                    "ocr_conf": float(ocr_c),
                    "det_conf": 0.99,
                    "gt_box": True,
                })
        else:
            gt_plate_source = "pseudo"
            det_res = vision.detect_vehicles_and_plates(img, plate_conf=0.35)
            for p in det_res.get("plates", []):
                bx1, by1, bx2, by2 = p["bbox"]
                plate_candidates.append({
                    "box_px": [max(0, int(round(bx1 * W))), max(0, int(round(by1 * H))), min(W, int(round(bx2 * W))), min(H, int(round(by2 * H)))],
                    "raw_ocr": p.get("raw_ocr", ""),
                    "ocr_conf": float(p.get("ocr_conf", 0.0)),
                    "det_conf": float(p.get("det_conf", 0.0)),
                    "gt_box": False,
                })

        objects = [{"class": "car", "box": c["box"], "det_conf": round(c["conf"], 3)} for c in cars]
        img_tiers = []
        all_cars_real = True

        for pc in plate_candidates:
            x1, y1, x2, y2 = pc["box_px"]
            if x2 - x1 < 8 or y2 - y1 < 6:
                continue

            # Bỏ qua nếu biển số nằm trong khung xe máy (không gán vào lớp biển số ô tô)
            pcx, pcy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            if any(mx1 <= pcx <= mx2 and my1 <= pcy <= my2 for mx1, my1, mx2, my2 in motorbikes):
                tier_counts["REJECTED_MOTORBIKE"] += 1
                continue

            # Gắn vào ô tô bao ngoài; nếu car box hơi lệch nhẹ (<15px) ở mép dưới thì nới car box bao trọn GT plate
            enclosing = [o for o in objects if o["class"] == "car" and o["box"][0] - 12 <= pcx <= o["box"][2] + 12 and o["box"][1] - 12 <= pcy <= o["box"][3] + 12]
            if not enclosing:
                all_cars_real = False
                est_car = [
                    max(0, int(x1 - (x2 - x1) * 1.8)),
                    max(0, int(y1 - (y2 - y1) * 3.5)),
                    min(W, int(x2 + (x2 - x1) * 1.8)),
                    min(H, int(y2 + (y2 - y1) * 1.8)),
                ]
                est_car = [min(est_car[0], x1), min(est_car[1], y1), max(est_car[2], x2), max(est_car[3], y2)]
                objects.append({"class": "car", "box": est_car, "det_conf": 0.4, "estimated": True})
            else:
                cbox = enclosing[0]["box"]
                cbox[0] = min(cbox[0], x1)
                cbox[1] = min(cbox[1], y1)
                cbox[2] = max(cbox[2], x2)
                cbox[3] = max(cbox[3], y2)

            crop = img[y1:y2, x1:x2]
            raw_ocr = pc["raw_ocr"]
            ocr_conf = pc["ocr_conf"]
            det_conf = pc["det_conf"]
            norm = normalize_extended(raw_ocr)
            ptype = classify_plate_layout(crop, raw_ocr)

            if pc["gt_box"] and all_cars_real:
                tier = "HIGH_CONFIDENCE"
            elif norm["is_car"] and ocr_conf >= 0.85 and det_conf >= 0.55 and all_cars_real:
                tier = "HIGH_CONFIDENCE"
            elif norm["plate_type"] == "MOTORBIKE_REJECTED" and gt_plate_source != "local_yolo_gt":
                tier = "REJECTED"
            elif det_conf >= 0.45 and (norm["is_car"] or ocr_conf >= 0.55 or pc["gt_box"]):
                tier = "NEED_REVIEW"
            else:
                tier = "LOW_CONFIDENCE"

            img_tiers.append(tier)
            tier_counts[tier] += 1
            if tier == "REJECTED":
                continue

            alnum_ocr = re.sub(r"[^A-Z0-9]", "", (raw_ocr or "").upper())
            keep_text = (
                norm["is_car"]
                or (gt_plate_source == "local_yolo_gt" and 6 <= len(alnum_ocr) <= 10 and sum(c.isdigit() for c in alnum_ocr) >= 4 and ocr_conf >= 0.75)
                or (gt_plate_source == "cc_by_4" and 5 <= len(alnum_ocr) <= 9 and ocr_conf >= 0.88)
            )
            txt_fmt = format_ocr_text_for_layout(raw_ocr, ptype, norm.get("display_plate")) if keep_text else ""
            objects.append({
                "class": ptype,
                "box": [x1, y1, x2, y2],
                "text": txt_fmt,
                "raw_ocr": raw_ocr,
                "det_conf": round(det_conf, 3),
                "ocr_conf": round(ocr_conf, 3),
                "confidence_tier": tier,
            })

        is_gt_verified = bool(gt_plate_source in ("cc_by_4", "local_yolo_gt") and img_tiers and all(t == "HIGH_CONFIDENCE" for t in img_tiers) and all_cars_real)
        overall_tier = (
            "VERIFIED" if is_gt_verified else (
                "HIGH_CONFIDENCE"
                if img_tiers and all(t == "HIGH_CONFIDENCE" for t in img_tiers)
                else ("LOW_CONFIDENCE" if not objects else "NEED_REVIEW")
            )
        )
        payload = {
            "image": rel.as_posix(),
            "group": rel.parts[0],
            "camera": rel.parts[1],
            "status": overall_tier,
            "verified": is_gt_verified,
            "source": gt_plate_source,
            "objects": objects,
        }
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        processed += 1
        if overall_tier != "HIGH_CONFIDENCE":
            need_review_queue.append({"image": rel.as_posix(), "status": overall_tier, "n_objects": len(objects)})

    report = {
        "processed_images": processed,
        "skipped_existing": skipped_existing,
        "tier_counts": dict(tier_counts),
        "need_review_count": len(need_review_queue),
        "need_review_sample": need_review_queue[:50],
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Auto Labeling Proposal Pipeline (Mục 6)")
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--ann", default="annotations")
    ap.add_argument("--report", default="../../reports/auto_label_report.json")
    ap.add_argument("--car-model", default="yolov8n.pt")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    print(json.dumps(run_auto_label(Path(args.raw), Path(args.ann), Path(args.report), args.car_model, args.overwrite, args.limit), ensure_ascii=False, indent=2))
