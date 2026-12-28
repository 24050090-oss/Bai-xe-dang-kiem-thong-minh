# -*- coding: utf-8 -*-
"""
Script chuẩn bị & tinh chỉnh mô hình OCR biển số Việt Nam (PaddleOCR Recognition, Mục 17):
  - Cắt vùng biển số từ nhãn YOLO + `datasets/bien_so/plate_texts.csv`.
  - Phân tách 70% Train / 20% Val / 10% Test theo biển số (tránh rò rỉ dữ liệu).
  - Sinh từ điển ký tự biển số Việt Nam (`vn_plate_dict.txt`: 0-9, A-Z, '-', '.').
  - Sinh file cấu hình tinh chỉnh PaddleOCR (`ppocr_vn_plate_rec.yml`) và hướng dẫn lệnh `tools/train.py`.
"""

import argparse
import csv
import os
import random
import re

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATASETS_DIR = os.path.join(ROOT, "datasets")

VN_PLATE_CHARS = list("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-.")


def main():
    ap = argparse.ArgumentParser(description="Chuan bi & tinh chinh PaddleOCR cho bien so Viet Nam")
    ap.add_argument("--out", default=os.path.join(HERE, "_work_ocr"))
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    csv_path = os.path.join(DATASETS_DIR, "bien_so", "plate_texts.csv")
    img_dir = os.path.join(DATASETS_DIR, "bien_so", "images")
    lbl_dir = os.path.join(DATASETS_DIR, "bien_so", "labels")

    os.makedirs(os.path.join(args.out, "crops"), exist_ok=True)
    dict_path = os.path.join(args.out, "vn_plate_dict.txt")
    with open(dict_path, "w", encoding="utf-8") as f:
        for ch in VN_PLATE_CHARS:
            f.write(ch + "\n")

    samples = []
    if os.path.isfile(csv_path):
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            for row in csv.reader(f):
                if len(row) < 2 or row[0] == "image":
                    continue
                fname, txt = row[0], row[1].strip().upper()
                if not txt:
                    continue
                ip = os.path.join(img_dir, fname)
                lp = os.path.join(lbl_dir, os.path.splitext(fname)[0] + ".txt")
                if not os.path.isfile(ip):
                    continue
                im = cv2.imdecode(np.fromfile(ip, np.uint8), cv2.IMREAD_COLOR)
                if im is None:
                    continue
                H, W = im.shape[:2]
                crop = im
                if os.path.isfile(lp):
                    with open(lp, encoding="utf-8", errors="ignore") as lf:
                        for line in lf:
                            v = line.split()
                            if len(v) == 5:
                                xc, yc, bw, bh = map(float, v[1:])
                                x1, y1 = max(0, int((xc - bw / 2) * W)), max(0, int((yc - bh / 2) * H))
                                x2, y2 = min(W, int((xc + bw / 2) * W)), min(H, int((yc + bh / 2) * H))
                                if x2 > x1 + 4 and y2 > y1 + 4:
                                    crop = im[y1:y2, x1:x2]
                                break
                out_crop = os.path.join(args.out, "crops", fname)
                ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
                if ok:
                    buf.tofile(out_crop)
                    samples.append((f"crops/{fname}", re.sub(r"\s+", "", txt)))

    random.Random(args.seed).shuffle(samples)
    n = len(samples)
    n_train = int(n * 0.7)
    n_val = int(n * 0.2)
    splits = {
        "train": samples[:n_train],
        "val": samples[n_train:n_train + n_val],
        "test": samples[n_train + n_val:],
    }
    for sp, items in splits.items():
        with open(os.path.join(args.out, f"rec_gt_{sp}.txt"), "w", encoding="utf-8") as f:
            for rel_p, label in items:
                f.write(f"{rel_p}\t{label}\n")

    cfg_path = os.path.join(args.out, "ppocr_vn_plate_rec.yml")
    with open(cfg_path, "w", encoding="utf-8") as f:
        f.write(
            f"""Global:
  use_gpu: true
  epoch_num: 100
  log_smooth_window: 20
  print_batch_step: 10
  save_model_dir: ./output/vn_plate_rec/
  save_epoch_step: 10
  eval_batch_step: [0, 200]
  character_dict_path: {dict_path.replace(os.sep, '/')}
  max_text_length: 12
  use_space_char: false
Architecture:
  model_type: rec
  algorithm: SVTR_LCNet
  Transform: null
  Backbone:
    name: PPLCNetV3
    scale: 0.95
  Head:
    name: MultiHead
    head_list:
      - CTCHead:
          Neck:
            name: svtr
            dims: 120
            depth: 2
            hidden_dims: 120
            kernel_size: [1, 3]
            use_guide: True
          Head:
            fc_decay: 0.00001
      - NRTRHead:
          nrtr_dim: 384
          max_text_length: 12
Train:
  dataset:
    name: SimpleDataSet
    data_dir: {args.out.replace(os.sep, '/')}
    label_file_list: [{os.path.join(args.out, 'rec_gt_train.txt').replace(os.sep, '/')}]
  loader:
    shuffle: true
    batch_size_per_card: 32
    num_workers: 2
Eval:
  dataset:
    name: SimpleDataSet
    data_dir: {args.out.replace(os.sep, '/')}
    label_file_list: [{os.path.join(args.out, 'rec_gt_val.txt').replace(os.sep, '/')}]
  loader:
    shuffle: false
    batch_size_per_card: 32
    num_workers: 2
"""
        )

    print(f"Da chuan bi OCR dataset tai: {args.out}")
    print(f"  Tong mau co nhan text: {n} (train={len(splits['train'])}, val={len(splits['val'])}, test={len(splits['test'])})")
    print(f"  Tu dien ky tu: {dict_path}")
    print(f"  Cau hinh PaddleOCR: {cfg_path}")
    print("  Lenh fine-tune (khi cai PaddleOCR repo): python tools/train.py -c " + cfg_path)


if __name__ == "__main__":
    main()
