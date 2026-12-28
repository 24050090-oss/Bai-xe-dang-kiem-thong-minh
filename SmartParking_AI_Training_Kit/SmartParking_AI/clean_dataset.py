# -*- coding: utf-8 -*-
"""
Module Làm sạch Dataset (Mục 5):
  - Kiểm tra ảnh lỗi, không mở được, trùng SHA256, gần trùng dHash/pHash, độ phân giải nhỏ.
  - Kiểm tra nhãn: thiếu nhãn, sai class, bbox ngoài biên, bbox không hợp lệ, biển số không nằm trong xe.
  - Không xóa dữ liệu gốc: chuyển tệp cần loại bỏ vào quarantine/ để kiểm tra lại.
  - Tạo báo cáo trước & sau khi làm sạch tại reports/dataset_clean_report.json.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
from typing import Dict, List

import cv2
import numpy as np
from PIL import Image

CLASSES = ("car", "plate1", "plate2")
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def dhash64(im: Image.Image):
    g = im.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
    arr = np.asarray(g, dtype=np.uint8)
    if float(arr.std()) < 2.0:
        return None
    diff = arr[:, 1:] > arr[:, :-1]
    val = 0
    for i, bit in enumerate(diff.flatten()):
        if bit:
            val |= 1 << i
    return val


def clean_raw_and_annotations(
    raw_dir: Path,
    ann_dir: Path,
    quarantine_dir: Path,
    report_path: Path,
    min_width: int = 160,
    min_height: int = 120,
    near_dup_hamming: int = 3,
    require_annotations: bool = False,
) -> Dict:
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)

    all_images = sorted(p for p in raw_dir.rglob("*") if p.is_file() and p.suffix.lower() in IMG_EXT)
    reasons = Counter()
    seen_sha = {}
    seen_dhash: List[tuple] = []
    kept = []

    def move_to_quarantine(img_p: Path, ann_p: Path, reason: str):
        reasons[reason] += 1
        rel = img_p.relative_to(raw_dir)
        q_img = quarantine_dir / "raw" / rel
        q_img.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(img_p), str(q_img))
        if ann_p.is_file():
            q_ann = quarantine_dir / "annotations" / rel.with_suffix(".json")
            q_ann.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(ann_p), str(q_ann))

    for img_p in all_images:
        rel = img_p.relative_to(raw_dir)
        ann_p = ann_dir / rel.with_suffix(".json")

        # 1. Kiểm tra ảnh mở được & hợp lệ
        try:
            with Image.open(img_p) as im:
                im.verify()
            with Image.open(img_p) as im:
                w, h = im.size
                dh = dhash64(im)
        except Exception:
            move_to_quarantine(img_p, ann_p, "corrupt_image")
            continue

        # 2. Độ phân giải tối thiểu
        if w < min_width or h < min_height:
            move_to_quarantine(img_p, ann_p, "low_resolution")
            continue

        # 3. Trùng hoàn toàn SHA256
        sha = hashlib.sha256(img_p.read_bytes()).hexdigest()
        if sha in seen_sha:
            move_to_quarantine(img_p, ann_p, "exact_duplicate_sha256")
            continue
        seen_sha[sha] = str(rel)

        # 4. Gần trùng perceptual dHash
        if dh is not None:
            is_near_dup = any((dh ^ prev_dh).bit_count() <= near_dup_hamming for prev_dh, _ in seen_dhash)
            if is_near_dup:
                move_to_quarantine(img_p, ann_p, "near_duplicate_dhash")
                continue
            seen_dhash.append((dh, str(rel)))

        # 5. Kiểm tra nhãn (nếu tồn tại hoặc bắt buộc)
        if not ann_p.is_file():
            if require_annotations:
                move_to_quarantine(img_p, ann_p, "missing_annotation")
                continue
        else:
            try:
                data = json.loads(ann_p.read_text(encoding="utf-8"))
                objs = data.get("objects", [])
                invalid_reason = None
                car_boxes = []
                plate_boxes = []
                for o in objs:
                    cls = o.get("class")
                    box = o.get("box", [])
                    if cls not in CLASSES or len(box) != 4:
                        invalid_reason = "invalid_class_or_box"
                        break
                    x1, y1, x2, y2 = map(float, box)
                    if not (0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h) or (x2 - x1) < 4 or (y2 - y1) < 4:
                        invalid_reason = "out_of_bounds_or_tiny_box"
                        break
                    if cls == "car":
                        car_boxes.append((x1, y1, x2, y2))
                    else:
                        plate_boxes.append((x1, y1, x2, y2))
                if not invalid_reason:
                    for px1, py1, px2, py2 in plate_boxes:
                        if not any(cx1 <= px1 and cy1 <= py1 and cx2 >= px2 and cy2 >= py2 for cx1, cy1, cx2, cy2 in car_boxes):
                            invalid_reason = "plate_outside_car"
                            break
                if invalid_reason:
                    move_to_quarantine(img_p, ann_p, invalid_reason)
                    continue
            except Exception:
                move_to_quarantine(img_p, ann_p, "corrupt_annotation")
                continue

        kept.append(str(rel))

    report = {
        "before_total_images": len(all_images),
        "after_clean_images": len(kept),
        "quarantined_total": sum(reasons.values()),
        "quarantine_reasons": dict(reasons),
        "quarantine_dir": str(quarantine_dir),
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Clean dataset & move bad samples to quarantine")
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--ann", default="annotations")
    ap.add_argument("--quarantine", default="quarantine")
    ap.add_argument("--report", default="../../reports/dataset_clean_report.json")
    ap.add_argument("--require-annotations", action="store_true")
    args = ap.parse_args()
    res = clean_raw_and_annotations(
        Path(args.raw), Path(args.ann), Path(args.quarantine), Path(args.report),
        require_annotations=args.require_annotations,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
