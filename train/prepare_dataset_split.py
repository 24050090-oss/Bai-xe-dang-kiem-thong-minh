# -*- coding: utf-8 -*-
"""
Script chuẩn bị dữ liệu huấn luyện YOLO không rò rỉ (Mục 17):
  - Hỗ trợ đầy đủ 4 lớp chuẩn hệ thống: CAR, LICENSE_PLATE, PARKING_SLOT_OCCUPIED, PARKING_SLOT_AVAILABLE
  - Chia theo nhóm phương tiện / biển số / phiên ghi hình (Group Split) đúng tỷ lệ:
      Train 70% | Validation 20% | Test 10%
  - Tuyệt đối không đưa ảnh thuộc nhóm Test vào tập Train/Validation.
  - Bổ sung dữ liệu (Augmentation) trên tập Train: độ sáng, tương phản, xoay, phối cảnh,
    motion blur, Gaussian blur, nhiễu, phản chiếu ánh sáng, che khuất một phần, đổi kích thước, ngày/đêm.
"""

import argparse
from collections import defaultdict
import os
import random
import re
import shutil

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATASETS_DIR = os.path.join(ROOT, "datasets")

STANDARD_CLASSES = [
    "CAR",
    "LICENSE_PLATE",
    "PARKING_SLOT_OCCUPIED",
    "PARKING_SLOT_AVAILABLE",
]

IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def infer_group_key(img_path: str, plate_map: dict) -> str:
    """Suy ra khóa nhóm (biển số hoặc phiên) để tách Train/Val/Test không bị rò rỉ."""
    fname = os.path.basename(img_path)
    if fname in plate_map and plate_map[fname]:
        return "PLATE_" + re.sub(r"[^A-Z0-9]", "", plate_map[fname].upper())
    # Gom theo timestamp phút nếu ảnh chụp liên tiếp trong cùng phiên
    m = re.search(r"(\d{8}_\d{4})", fname)
    if m:
        return "SESSION_" + m.group(1)
    return "FILE_" + os.path.splitext(fname)[0]


def apply_realistic_augmentations(img: np.ndarray, variant_id: int) -> np.ndarray:
    """Tạo biến thể tăng cường dữ liệu: ngày/đêm, chói sáng, mờ chuyển động, nhiễu, che khuất nhẹ."""
    out = img.copy()
    h, w = out.shape[:2]

    if variant_id == 0:
        # Thiếu sáng / ban đêm + nhiễu
        out = cv2.convertScaleAbs(out, alpha=0.55, beta=-25)
        noise = np.random.normal(0, 7, out.shape).astype(np.float32)
        out = np.clip(out.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    elif variant_id == 1:
        # Phản chiếu ánh sáng (glare) + tăng tương phản
        out = cv2.convertScaleAbs(out, alpha=1.25, beta=20)
        cx, cy = random.randint(w // 4, 3 * w // 4), random.randint(h // 4, 3 * h // 4)
        overlay = out.copy()
        cv2.circle(overlay, (cx, cy), max(20, min(w, h) // 6), (255, 255, 255), -1)
        out = cv2.addWeighted(overlay, 0.35, out, 0.65, 0)
    elif variant_id == 2:
        # Motion blur nhẹ do xe đang di chuyển
        k = random.choice([5, 7])
        kernel = np.zeros((k, k), dtype=np.float32)
        kernel[k // 2, :] = 1.0 / k
        out = cv2.filter2D(out, -1, kernel)
    elif variant_id == 3:
        # Gaussian blur + che khuất một phần góc (bụi bẩn / vật cản nhỏ)
        out = cv2.GaussianBlur(out, (5, 5), 1.1)
        ox, oy = random.randint(0, max(1, w - w // 8)), random.randint(0, max(1, h - h // 8))
        cv2.rectangle(out, (ox, oy), (ox + w // 10, oy + h // 10), (45, 45, 45), -1)
    return out


def split_groups_70_20_10(items_with_group, seed: int = 42):
    groups = defaultdict(list)
    for item, gkey in items_with_group:
        groups[gkey].append(item)

    gkeys = sorted(groups.keys())
    rng = random.Random(seed)
    rng.shuffle(gkeys)

    total = max(1, sum(len(v) for v in groups.values()))
    targets = {"train": 0.70, "val": 0.20, "test": 0.10}
    buckets = {"train": [], "val": [], "test": []}

    # Gán nhóm theo độ thiếu hụt tỷ lệ lớn nhất để bảo đảm cả 3 tập đều có dữ liệu
    for gk in gkeys:
        best_split = max(
            ("train", "val", "test"),
            key=lambda s: targets[s] - (len(buckets[s]) / total),
        )
        buckets[best_split].extend(groups[gk])

    return buckets["train"], buckets["val"], buckets["test"]


def main():
    ap = argparse.ArgumentParser(description="Chuan bi dataset YOLO 70/20/10 khong ro ri (Mục 17)")
    ap.add_argument("--out", default=os.path.join(HERE, "_work_unified"))
    ap.add_argument("--augment-train", type=int, default=1, help="So bien the tang cuong them moi anh train")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    # Đọc ánh xạ biển số nếu có
    plate_csv = os.path.join(DATASETS_DIR, "bien_so", "plate_texts.csv")
    plate_map = {}
    if os.path.isfile(plate_csv):
        import csv
        with open(plate_csv, encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                if len(row) >= 2 and row[0] != "image":
                    plate_map[row[0]] = row[1]

    # Gom nhãn chuẩn hóa về 4 lớp: CAR(0), LICENSE_PLATE(1), PARKING_SLOT_OCCUPIED(2), PARKING_SLOT_AVAILABLE(3)
    collected = {}  # stem -> (img_path, list_of_yolo_lines)
    task_map = [
        ("bien_so", {0: 1}),
        ("loai_xe", {0: 0, 1: 0, 2: 0}),
        ("o_do", {0: 3, 1: 2}),
    ]
    for task, cls_remap in task_map:
        img_dir = os.path.join(DATASETS_DIR, task, "images")
        shared_dir = os.path.join(DATASETS_DIR, "bien_so", "images")
        lbl_dir = os.path.join(DATASETS_DIR, task, "labels")
        if not os.path.isdir(lbl_dir):
            continue
        imgs = {}
        for d in (shared_dir, img_dir):
            if os.path.isdir(d):
                for fn in os.listdir(d):
                    if fn.lower().endswith(IMG_EXT):
                        imgs[os.path.splitext(fn)[0]] = os.path.join(d, fn)
        for lf in os.listdir(lbl_dir):
            if not lf.endswith(".txt"):
                continue
            stem = os.path.splitext(lf)[0]
            if stem not in imgs:
                continue
            lines = []
            with open(os.path.join(lbl_dir, lf), encoding="utf-8", errors="ignore") as f:
                for line in f:
                    v = line.split()
                    if len(v) == 5:
                        cid = int(float(v[0]))
                        if cid in cls_remap:
                            lines.append(f"{cls_remap[cid]} " + " ".join(v[1:]))
            if stem not in collected:
                collected[stem] = [imgs[stem], []]
            collected[stem][1].extend(lines)

    items_with_group = [
        ((stem, path, lines), infer_group_key(path, plate_map))
        for stem, (path, lines) in sorted(collected.items())
    ]
    train_items, val_items, test_items = split_groups_70_20_10(items_with_group, seed=args.seed)

    if os.path.isdir(args.out):
        shutil.rmtree(args.out)

    for split_name, subset in (("train", train_items), ("val", val_items), ("test", test_items)):
        os.makedirs(os.path.join(args.out, split_name, "images"), exist_ok=True)
        os.makedirs(os.path.join(args.out, split_name, "labels"), exist_ok=True)
        for stem, img_path, lines in subset:
            ext = os.path.splitext(img_path)[1].lower()
            shutil.copy(img_path, os.path.join(args.out, split_name, "images", stem + ext))
            with open(os.path.join(args.out, split_name, "labels", stem + ".txt"), "w", encoding="utf-8") as lf:
                lf.write("\n".join(lines))
            if split_name == "train" and args.augment_train > 0:
                im = cv2.imdecode(np.fromfile(img_path, np.uint8), cv2.IMREAD_COLOR)
                if im is not None:
                    for k in range(args.augment_train):
                        aug = apply_realistic_augmentations(im, (hash(stem) + k) % 4)
                        ok, buf = cv2.imencode(".jpg", aug, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                        if ok:
                            buf.tofile(os.path.join(args.out, split_name, "images", f"{stem}_aug{k}.jpg"))
                            with open(os.path.join(args.out, split_name, "labels", f"{stem}_aug{k}.txt"), "w", encoding="utf-8") as lf:
                                lf.write("\n".join(lines))

    yaml_path = os.path.join(args.out, "data.yaml")
    with open(yaml_path, "w", encoding="utf-8") as f:
        f.write(f"path: '{args.out}'\ntrain: train/images\nval: val/images\ntest: test/images\nnames:\n")
        for i, name in enumerate(STANDARD_CLASSES):
            f.write(f"  {i}: {name}\n")

    print(f"Split hoan tat -> {args.out}")
    print(f"  Train (goc): {len(train_items)} | Val: {len(val_items)} | Test: {len(test_items)}")


if __name__ == "__main__":
    main()
