# -*- coding: utf-8 -*-
"""
================================================================
  WEB LOCALHOST THU THẬP DỮ LIỆU TRAIN AI — CK-HTTM
================================================================
  Chạy trên Python chuẩn + OpenCV (không cần cài Flask/FastAPI).
  Hỗ trợ webcam rời (USB), stream MJPEG độ trễ thấp, chụp ảnh
  nhanh theo 4 bài toán AI:
    1. bien_so    : Nhận diện khung biển số (+ tùy chọn lưu text OCR)
    2. loai_xe    : Nhận diện loại xe (xe_4_cho, xe_7_cho, xe_tai)
    3. nhien_lieu : Nhận diện loại nhiên liệu (xe_xang, xe_dau, xe_dien)
    4. o_do       : Nhận diện khung ô đỗ (o_trong, co_xe) + lưu slots JSON

  Chạy:
    python web_thu_thap.py
    python web_thu_thap.py --cam 1 --port 8000
================================================================
"""

import argparse
import csv
import datetime
import json
import mimetypes
import os
import re
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(HERE, "static")
DATASETS_DIR = os.path.join(HERE, "datasets")
CONFIGS_DIR = os.path.join(HERE, "configs")
MODELS_DIR = os.path.join(HERE, "models")
SLOTS_FILE = os.path.join(CONFIGS_DIR, "parking_slots.json")

IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")

TASKS = {
    "bien_so": {
        "title": "Biển số xe",
        "default_classes": ["bien_so"],
    },
    "loai_xe": {
        "title": "Loại xe (4/7 chỗ / Xe tải)",
        "default_classes": ["xe_4_cho", "xe_7_cho", "xe_tai"],
    },
    "nhien_lieu": {
        "title": "Loại nhiên liệu",
        "default_classes": ["xe_xang", "xe_dau", "xe_dien"],
    },
    "o_do": {
        "title": "Khung ô đỗ",
        "default_classes": ["o_trong", "co_xe"],
    },
}


def ensure_dirs():
    """Khởi tạo cấu trúc thư mục datasets/, configs/ và classes.txt mặc định nếu chưa có."""
    os.makedirs(CONFIGS_DIR, exist_ok=True)
    for task, cfg in TASKS.items():
        tdir = os.path.join(DATASETS_DIR, task)
        os.makedirs(os.path.join(tdir, "images"), exist_ok=True)
        os.makedirs(os.path.join(tdir, "labels"), exist_ok=True)
        cfile = os.path.join(tdir, "classes.txt")
        if not os.path.exists(cfile):
            with open(cfile, "w", encoding="utf-8") as f:
                f.write("\n".join(cfg["default_classes"]) + "\n")
    if not os.path.exists(SLOTS_FILE):
        with open(SLOTS_FILE, "w", encoding="utf-8") as f:
            json.dump({"slots": []}, f, ensure_ascii=False, indent=2)


def read_classes(task):
    """Đọc danh sách tên lớp của một nhiệm vụ AI từ classes.txt."""
    cfile = os.path.join(DATASETS_DIR, task, "classes.txt")
    if os.path.exists(cfile):
        with open(cfile, encoding="utf-8-sig") as f:
            cls = [x.strip() for x in f if x.strip() and not x.strip().startswith("#")]
        if cls:
            return cls
    return list(TASKS[task]["default_classes"])


def read_plate_rows():
    """Đọc đầy đủ bảng ánh xạ biển số + loại xe + nhiên liệu từ datasets/bien_so/plate_texts.csv."""
    p = os.path.join(DATASETS_DIR, "bien_so", "plate_texts.csv")
    out = {}
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig", newline="") as f:
            for row in csv.reader(f):
                if len(row) >= 2 and row[0] != "image":
                    out[row[0]] = {
                        "plate_text": row[1],
                        "loai_xe": row[2] if len(row) > 2 else "",
                        "nhien_lieu": row[3] if len(row) > 3 else "",
                    }
    return out


def read_plate_texts():
    """Đọc ánh xạ tên ảnh -> chữ biển số từ datasets/bien_so/plate_texts.csv."""
    return {k: v["plate_text"] for k, v in read_plate_rows().items()}


def upsert_plate_text(filename, text, loai_xe="", nhien_lieu=""):
    """Cập nhật hoặc xóa thông tin biển số (+ loại xe, nhiên liệu nếu có) trong plate_texts.csv."""
    p = os.path.join(DATASETS_DIR, "bien_so", "plate_texts.csv")
    data = read_plate_rows()
    text = (text or "").strip().upper()
    loai_xe = (loai_xe or "").strip()
    nhien_lieu = (nhien_lieu or "").strip()
    if text or loai_xe or nhien_lieu:
        prev = data.get(filename, {})
        data[filename] = {
            "plate_text": text if text else prev.get("plate_text", ""),
            "loai_xe": loai_xe if loai_xe else prev.get("loai_xe", ""),
            "nhien_lieu": nhien_lieu if nhien_lieu else prev.get("nhien_lieu", ""),
        }
    else:
        data.pop(filename, None)
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["image", "plate_text", "loai_xe", "nhien_lieu"])
        for k in sorted(data):
            r = data[k]
            w.writerow([k, r["plate_text"], r["loai_xe"], r["nhien_lieu"]])


def parse_yolo_file(lbl_path):
    """Đọc file nhãn YOLO .txt -> danh sách dict {cls, xc, yc, w, h}."""
    boxes = []
    if not os.path.exists(lbl_path):
        return boxes
    with open(lbl_path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            v = line.split()
            if len(v) == 5:
                try:
                    boxes.append({
                        "cls": int(float(v[0])),
                        "xc": float(v[1]),
                        "yc": float(v[2]),
                        "w": float(v[3]),
                        "h": float(v[4]),
                    })
                except ValueError:
                    pass
    return boxes


def write_yolo_file(lbl_path, boxes):
    """Ghi danh sách box chuẩn hóa YOLO vào file .txt."""
    lines = []
    for b in boxes:
        xc = max(0.0, min(1.0, float(b["xc"])))
        yc = max(0.0, min(1.0, float(b["yc"])))
        w = max(0.0, min(1.0, float(b["w"])))
        h = max(0.0, min(1.0, float(b["h"])))
        if w <= 0.002 or h <= 0.002:
            continue
        lines.append(f"{int(b['cls'])} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}")
    with open(lbl_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def save_jpg(path, img, quality=95):
    """Lưu ảnh JPG an toàn (hỗ trợ đường dẫn có dấu tiếng Việt trên Windows)."""
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Không mã hóa được ảnh JPG")
    buf.tofile(path)


def dataset_summary(task, filter_mode="all"):
    """Thống kê dataset và trả danh sách ảnh kèm trạng thái nhãn."""
    if task == "xe_bien_so":
        return unified_vehicle_plate_summary(filter_mode)

    classes = read_classes(task)
    img_dir = os.path.join(DATASETS_DIR, task, "images")
    lbl_dir = os.path.join(DATASETS_DIR, task, "labels")
    shared_img_dir = os.path.join(DATASETS_DIR, "bien_so", "images")
    plate_rows = read_plate_rows() if task == "bien_so" else {}

    counts_per_class = {i: 0 for i in range(len(classes))}
    total = labeled = unlabeled = empty_neg = total_boxes = 0
    items = []

    if task in ("loai_xe", "nhien_lieu"):
        # Hỗ trợ ảnh lưu chung trong bien_so/images/ để không trùng lặp 3 bản
        img_map = {}
        for d in (shared_img_dir, img_dir):
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(IMG_EXT):
                        img_map[f] = os.path.join(d, f)
        lbl_stems = {os.path.splitext(f)[0] for f in os.listdir(lbl_dir) if f.endswith(".txt")}
        own_imgs = set(os.listdir(img_dir)) if os.path.isdir(img_dir) else set()
        files = sorted(
            (f for f, p in img_map.items() if f in own_imgs or os.path.splitext(f)[0] in lbl_stems),
            key=lambda x: os.path.getmtime(img_map[x]),
            reverse=True,
        )
    else:
        img_map = {f: os.path.join(img_dir, f) for f in os.listdir(img_dir) if f.lower().endswith(IMG_EXT)}
        files = sorted(img_map.keys(), key=lambda x: os.path.getmtime(img_map[x]), reverse=True)

    for fname in files:
        total += 1
        stem = os.path.splitext(fname)[0]
        lbl_path = os.path.join(lbl_dir, stem + ".txt")
        has_lbl = os.path.exists(lbl_path)
        boxes = parse_yolo_file(lbl_path) if has_lbl else []
        n_boxes = len(boxes)

        if has_lbl:
            labeled += 1
            if n_boxes == 0:
                empty_neg += 1
            total_boxes += n_boxes
            for b in boxes:
                cid = b["cls"]
                if cid in counts_per_class:
                    counts_per_class[cid] += 1
        else:
            unlabeled += 1

        if filter_mode == "labeled" and not has_lbl:
            continue
        if filter_mode == "unlabeled" and has_lbl:
            continue

        item = {
            "name": fname,
            "has_label": has_lbl,
            "n_boxes": n_boxes,
            "classes": sorted({b["cls"] for b in boxes}),
        }
        if task == "bien_so":
            meta = plate_rows.get(fname, {})
            item["plate_text"] = meta.get("plate_text", "")
            item["loai_xe"] = meta.get("loai_xe", "")
            item["nhien_lieu"] = meta.get("nhien_lieu", "")
        items.append(item)

    return {
        "task": task,
        "title": TASKS[task]["title"],
        "classes": classes,
        "stats": {
            "total": total,
            "labeled": labeled,
            "unlabeled": unlabeled,
            "empty_neg": empty_neg,
            "total_boxes": total_boxes,
            "per_class": [
                {"id": i, "name": name, "count": counts_per_class[i]}
                for i, name in enumerate(classes)
            ],
        },
        "items": items,
    }


def unified_vehicle_plate_summary(filter_mode="all"):
    """Kho ảnh hợp nhất (1 ảnh/lần chụp) hiển thị đầy đủ biển số + loại xe + nhiên liệu."""
    bs_img_dir = os.path.join(DATASETS_DIR, "bien_so", "images")
    bs_lbl_dir = os.path.join(DATASETS_DIR, "bien_so", "labels")
    lx_lbl_dir = os.path.join(DATASETS_DIR, "loai_xe", "labels")
    nl_lbl_dir = os.path.join(DATASETS_DIR, "nhien_lieu", "labels")
    lx_classes = read_classes("loai_xe")
    nl_classes = read_classes("nhien_lieu")
    plate_rows = read_plate_rows()

    files = sorted(
        (f for f in os.listdir(bs_img_dir) if f.lower().endswith(IMG_EXT)),
        key=lambda x: os.path.getmtime(os.path.join(bs_img_dir, x)),
        reverse=True,
    )
    items = []
    labeled = unlabeled = 0
    for fname in files:
        stem = os.path.splitext(fname)[0]
        bs_boxes = parse_yolo_file(os.path.join(bs_lbl_dir, stem + ".txt"))
        lx_boxes = parse_yolo_file(os.path.join(lx_lbl_dir, stem + ".txt"))
        nl_boxes = parse_yolo_file(os.path.join(nl_lbl_dir, stem + ".txt"))
        has_lbl = (
            os.path.exists(os.path.join(bs_lbl_dir, stem + ".txt"))
            or os.path.exists(os.path.join(lx_lbl_dir, stem + ".txt"))
            or os.path.exists(os.path.join(nl_lbl_dir, stem + ".txt"))
        )
        if has_lbl:
            labeled += 1
        else:
            unlabeled += 1
        if filter_mode == "labeled" and not has_lbl:
            continue
        if filter_mode == "unlabeled" and has_lbl:
            continue

        meta = plate_rows.get(fname, {})
        lx_name = meta.get("loai_xe", "")
        if not lx_name and lx_boxes and 0 <= lx_boxes[0]["cls"] < len(lx_classes):
            lx_name = lx_classes[lx_boxes[0]["cls"]]
        nl_name = meta.get("nhien_lieu", "")
        if not nl_name and nl_boxes and 0 <= nl_boxes[0]["cls"] < len(nl_classes):
            nl_name = nl_classes[nl_boxes[0]["cls"]]

        items.append({
            "name": fname,
            "has_label": has_lbl,
            "n_boxes": len(bs_boxes) + len(lx_boxes),
            "n_plate_boxes": len(bs_boxes),
            "n_car_boxes": max(len(lx_boxes), len(nl_boxes)),
            "plate_text": meta.get("plate_text", ""),
            "loai_xe": lx_name,
            "nhien_lieu": nl_name,
        })

    return {
        "task": "xe_bien_so",
        "title": "Kho ảnh Xe & Biển số",
        "classes": read_classes("bien_so"),
        "loai_xe_classes": lx_classes,
        "nhien_lieu_classes": nl_classes,
        "stats": {
            "total": len(files),
            "labeled": labeled,
            "unlabeled": unlabeled,
            "empty_neg": 0,
            "total_boxes": sum(it["n_boxes"] for it in items),
            "per_class": [],
        },
        "items": items,
    }


_OCR_LOCK = threading.Lock()
_OCR_INSTANCE = None
_YOLO_LOCK = threading.Lock()
_YOLO_CACHE = {}  # task -> (mtime, OnnxYolo)


class OnnxYolo:
    """Suy luận YOLOv8 ONNX bằng onnxruntime (không cần PyTorch/Ultralytics)."""

    def __init__(self, onnx_path, default_names=None):
        import ast
        import onnxruntime as ort

        self.path = onnx_path
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        so.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(onnx_path, sess_options=so, providers=["CPUExecutionProvider"])
        inp = self.sess.get_inputs()[0]
        self.in_name = inp.name
        shape = inp.shape
        self.img_h = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) else 640
        self.img_w = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) else 640

        meta = self.sess.get_modelmeta().custom_metadata_map or {}
        names = dict(default_names or {})
        if "names" in meta:
            try:
                parsed = ast.literal_eval(meta["names"])
                if isinstance(parsed, dict):
                    names = {int(k): str(v) for k, v in parsed.items()}
            except Exception:
                pass
        self.names = names

    def detect(self, img, conf_thres=0.35, iou_thres=0.45):
        """Nhận diện đối tượng trên ảnh BGR. Trả danh sách {cls, name, conf, xc, yc, w, h}."""
        H, W = img.shape[:2]
        r = min(self.img_h / H, self.img_w / W)
        nw, nh = int(round(W * r)), int(round(H * r))
        dw, dh = (self.img_w - nw) / 2.0, (self.img_h - nh) / 2.0
        top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
        left, right = int(round(dw - 0.1)), int(round(dw + 0.1))

        resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        padded = cv2.copyMakeBorder(resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))
        blob = padded[:, :, ::-1].astype(np.float32) / 255.0
        blob = np.ascontiguousarray(np.transpose(blob, (2, 0, 1))[None])

        out = self.sess.run(None, {self.in_name: blob})[0]
        pred = out[0].T  # (N, 4 + nc)
        if pred.shape[0] == 0 or pred.shape[1] < 5:
            return []

        scores_all = pred[:, 4:]
        cls_ids = np.argmax(scores_all, axis=1)
        confs = scores_all[np.arange(pred.shape[0]), cls_ids]
        keep = confs >= conf_thres
        if not np.any(keep):
            return []

        pred = pred[keep]
        cls_ids = cls_ids[keep]
        confs = confs[keep]

        boxes_xywh = []
        for row in pred:
            cx, cy, bw, bh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
            x1 = ((cx - bw / 2.0) - left) / r
            y1 = ((cy - bh / 2.0) - top) / r
            boxes_xywh.append([x1, y1, bw / r, bh / r])

        idxs = cv2.dnn.NMSBoxes(boxes_xywh, confs.tolist(), conf_thres, iou_thres)
        if len(idxs) == 0:
            return []

        results = []
        for i in np.array(idxs).flatten():
            x1, y1, bw, bh = boxes_xywh[i]
            x1 = max(0.0, min(float(W), x1))
            y1 = max(0.0, min(float(H), y1))
            x2 = max(0.0, min(float(W), x1 + bw))
            y2 = max(0.0, min(float(H), y1 + bh))
            if x2 - x1 <= 2 or y2 - y1 <= 2:
                continue
            cid = int(cls_ids[i])
            results.append({
                "cls": cid,
                "name": self.names.get(cid, f"cls_{cid}"),
                "conf": round(float(confs[i]), 3),
                "xc": (x1 + x2) / 2.0 / W,
                "yc": (y1 + y2) / 2.0 / H,
                "w": (x2 - x1) / W,
                "h": (y2 - y1) / H,
            })
        results.sort(key=lambda d: d["conf"], reverse=True)
        return results


def get_yolo_model(task):
    """Nạp model models/<task>.onnx nếu tồn tại (tự nạp lại khi file mới hơn)."""
    path = os.path.join(MODELS_DIR, f"{task}.onnx")
    if not os.path.isfile(path):
        return None
    mtime = os.path.getmtime(path)
    with _YOLO_LOCK:
        cached = _YOLO_CACHE.get(task)
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            cls_names = {i: n for i, n in enumerate(read_classes(task))}
            model = OnnxYolo(path, default_names=cls_names)
            _YOLO_CACHE[task] = (mtime, model)
            return model
        except Exception:
            return None


def yolo_status():
    """Trả trạng thái sẵn sàng của các model ONNX trong models/."""
    return {t: os.path.isfile(os.path.join(MODELS_DIR, f"{t}.onnx")) for t in TASKS}


def get_ocr():
    """Khởi tạo RapidOCR lười (tắt bộ phân loại góc chữ để tăng tốc)."""
    global _OCR_INSTANCE
    with _OCR_LOCK:
        if _OCR_INSTANCE is None:
            from rapidocr_onnxruntime import RapidOCR
            _OCR_INSTANCE = RapidOCR(use_cls=False)
        return _OCR_INSTANCE


def clean_plate_text(raw):
    """Chuẩn hóa chuỗi chữ biển số đọc từ OCR (giữ dấu cách giữa 2 hàng nếu có)."""
    s = re.sub(r"[^A-Z0-9.\-\s]", "", (raw or "").upper())
    return re.sub(r"\s+", " ", s).strip()


def _merge_plate_lines(raw_items):
    """Gộp các dòng chữ xếp chồng theo chiều dọc (biển 2 hàng như '60A4' + '299.69') thành 1 khung biển đầy đủ."""
    items = sorted(raw_items, key=lambda d: (d["y1"], d["x1"]))
    used = [False] * len(items)
    merged = []

    for i, a in enumerate(items):
        if used[i]:
            continue
        group = [a]
        used[i] = True
        changed = True
        while changed:
            changed = False
            gx1 = min(g["x1"] for g in group)
            gy1 = min(g["y1"] for g in group)
            gx2 = max(g["x2"] for g in group)
            gy2 = max(g["y2"] for g in group)
            gw, gh = max(1.0, gx2 - gx1), max(1.0, gy2 - gy1)
            gcx = (gx1 + gx2) / 2.0
            avg_h = sum(g["y2"] - g["y1"] for g in group) / len(group)

            for j, b in enumerate(items):
                if used[j]:
                    continue
                bw = max(1.0, b["x2"] - b["x1"])
                bh = max(1.0, b["y2"] - b["y1"])
                bcx = (b["x1"] + b["x2"]) / 2.0
                horiz_ok = abs(gcx - bcx) <= max(gw, bw) * 0.75
                overlap_x = min(gx2, b["x2"]) - max(gx1, b["x1"]) >= -max(gw, bw) * 0.25
                v_gap = b["y1"] - gy2 if b["y1"] >= gy1 else gy1 - b["y2"]
                vert_ok = -max(avg_h, bh) * 1.1 <= v_gap <= max(avg_h, bh) * 1.65
                size_ok = 0.35 <= (avg_h / bh) <= 2.8
                if horiz_ok and overlap_x and vert_ok and size_ok:
                    group.append(b)
                    used[j] = True
                    changed = True

        group.sort(key=lambda g: (g["y1"], g["x1"]))
        full_text = " ".join(g["text"] for g in group if g["text"]).strip()
        alnum = re.sub(r"[^A-Z0-9]", "", full_text)
        n_digits = sum(1 for c in alnum if c.isdigit())
        if len(alnum) < 4 or n_digits < 3 or re.search(r"[A-Z]{4,}", alnum):
            continue
        x1 = min(g["x1"] for g in group)
        y1 = min(g["y1"] for g in group)
        x2 = max(g["x2"] for g in group)
        y2 = max(g["y2"] for g in group)
        avg_conf = sum(g["conf"] for g in group) / len(group)
        is_plate_like = bool(re.search(r"\d{2}[A-Z]", alnum))
        merged.append({
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "text": full_text,
            "conf": round(avg_conf, 3),
            "score": (2 if is_plate_like else 0) + (1 if len(group) >= 2 else 0) + avg_conf,
        })

    merged.sort(key=lambda d: d["score"], reverse=True)
    return merged


def ocr_on_image(img, box=None, use_yolo=True):
    """Nhận diện biển số bằng YOLO (bien_so.onnx nếu có) + RapidOCR đọc đủ 2 hàng; kèm YOLO loại xe nếu đã train."""
    H, W = img.shape[:2]
    ocr = get_ocr()

    def _read_crop(b):
        xc, yc, bw, bh = float(b["xc"]), float(b["yc"]), float(b["w"]), float(b["h"])
        pad_x, pad_y = bw * 0.10, bh * 0.10
        x1 = max(0, int((xc - bw / 2 - pad_x) * W))
        y1 = max(0, int((yc - bh / 2 - pad_y) * H))
        x2 = min(W, int((xc + bw / 2 + pad_x) * W))
        y2 = min(H, int((yc + bh / 2 + pad_y) * H))
        crop = img[y1:y2, x1:x2]
        if crop.size == 0:
            return "", 0.0
        ch, cw = crop.shape[:2]
        if cw < 240:
            scale = 240.0 / max(1, cw)
            crop = cv2.resize(crop, (int(cw * scale), int(ch * scale)), interpolation=cv2.INTER_CUBIC)
        res, _ = ocr(crop)
        if not res:
            return "", 0.0
        res_sorted = sorted(res, key=lambda item: sum(pt[1] for pt in item[0]) / 4.0)
        parts = [clean_plate_text(item[1]) for item in res_sorted if clean_plate_text(item[1])]
        joined = " ".join(parts)
        avg_conf = sum(float(item[2]) for item in res_sorted) / len(res_sorted)
        return joined, round(avg_conf, 3)

    if box:
        joined, avg_conf = _read_crop(box)
        return {
            "ok": True,
            "plate_text": joined,
            "conf": avg_conf,
            "detections": [{"xc": float(box["xc"]), "yc": float(box["yc"]), "w": float(box["w"]), "h": float(box["h"]), "text": joined, "conf": avg_conf, "source": "ocr"}],
            "car_detections": [],
        }

    # 1. Thu dung YOLO bien_so.onnx truoc (chinh xac khung bien so tren xe mo hinh / xe that)
    detections = []
    yolo_plate = get_yolo_model("bien_so") if use_yolo else None
    if yolo_plate is not None:
        for yd in yolo_plate.detect(img, conf_thres=0.35):
            txt, ocr_conf = _read_crop(yd)
            detections.append({
                "xc": yd["xc"], "yc": yd["yc"], "w": yd["w"], "h": yd["h"],
                "text": txt,
                "conf": ocr_conf if txt else yd["conf"],
                "det_conf": yd["conf"],
                "source": "yolo+ocr",
            })

    # 2. Neu YOLO chua bat duoc (hoac chua co bien_so.onnx) -> fallback RapidOCR toan anh + gop 2 hang
    if not detections:
        res, _ = ocr(img, use_cls=False)
        raw_items = []
        if res:
            for poly, txt, conf in res:
                cleaned = clean_plate_text(txt)
                alnum = re.sub(r"[^A-Z0-9]", "", cleaned)
                if len(alnum) < 2 or float(conf) < 0.40:
                    continue
                xs = [float(p[0]) for p in poly]
                ys = [float(p[1]) for p in poly]
                raw_items.append({
                    "x1": max(0.0, min(xs)),
                    "y1": max(0.0, min(ys)),
                    "x2": min(float(W), max(xs)),
                    "y2": min(float(H), max(ys)),
                    "text": cleaned,
                    "conf": float(conf),
                })

        for d in _merge_plate_lines(raw_items):
            pw = d["x2"] - d["x1"]
            ph = d["y2"] - d["y1"]
            pad_x, pad_y = pw * 0.06, ph * 0.08
            x1 = max(0.0, d["x1"] - pad_x)
            y1 = max(0.0, d["y1"] - pad_y)
            x2 = min(float(W), d["x2"] + pad_x)
            y2 = min(float(H), d["y2"] + pad_y)
            detections.append({
                "xc": (x1 + x2) / 2.0 / W,
                "yc": (y1 + y2) / 2.0 / H,
                "w": max(0.02, (x2 - x1) / W),
                "h": max(0.02, (y2 - y1) / H),
                "text": d["text"],
                "conf": d["conf"],
                "source": "ocr",
            })

    # 3. Nhan dien loai xe / nhien lieu bang YOLO neu da train model .onnx
    car_detections = []
    yolo_lx = get_yolo_model("loai_xe")
    if yolo_lx is not None:
        for cd in yolo_lx.detect(img, conf_thres=0.35):
            car_detections.append(cd | {"task": "loai_xe"})
    yolo_nl = get_yolo_model("nhien_lieu")
    if yolo_nl is not None:
        for cd in yolo_nl.detect(img, conf_thres=0.35):
            car_detections.append(cd | {"task": "nhien_lieu"})

    with_txt = [d for d in detections if d.get("text")]
    best = with_txt[0] if with_txt else (detections[0] if detections else None)
    return {
        "ok": True,
        "plate_text": best["text"] if best else "",
        "conf": best["conf"] if best else 0.0,
        "detections": detections,
        "car_detections": car_detections,
        "yolo": yolo_status(),
    }


def draw_ai_overlay(vis, plate_boxes, car_boxes, plate_text=""):
    """Vẽ khung YOLO + số biển trực tiếp lên ảnh xem trước (không làm bẩn raw frame)."""
    H, W = vis.shape[:2]
    for c in car_boxes:
        x1 = max(0, int((c["xc"] - c["w"] / 2) * W))
        y1 = max(0, int((c["yc"] - c["h"] / 2) * H))
        x2 = min(W - 1, int((c["xc"] + c["w"] / 2) * W))
        y2 = min(H - 1, int((c["yc"] + c["h"] / 2) * H))
        cv2.rectangle(vis, (x1, y1), (x2, y2), (248, 189, 56), 2)
        lbl = f"{c.get('name', 'xe')} {int(c.get('conf', 0) * 100)}%"
        (tw, th), _ = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
        ly = max(th + 8, y1)
        cv2.rectangle(vis, (x1, ly - th - 8), (x1 + tw + 10, ly), (248, 189, 56), -1)
        cv2.putText(vis, lbl, (x1 + 5, ly - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (15, 23, 42), 2)

    for idx, b in enumerate(plate_boxes):
        x1 = max(0, int((b["xc"] - b["w"] / 2) * W))
        y1 = max(0, int((b["yc"] - b["h"] / 2) * H))
        x2 = min(W - 1, int((b["xc"] + b["w"] / 2) * W))
        y2 = min(H - 1, int((b["yc"] + b["h"] / 2) * H))
        col = (34, 197, 94)  # xanh la sang khi dang bam theo bien so
        cv2.rectangle(vis, (x1, y1), (x2, y2), col, 3)
        ptxt = (b.get("text") or (plate_text if idx == 0 else "") or "").strip()
        lbl = ptxt if ptxt else "BIEN SO"
        (tw, th), _ = cv2.getTextSize(lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.75, 2)
        ly = y1 if y1 >= th + 14 else min(H - 4, y2 + th + 12)
        cv2.rectangle(vis, (x1, ly - th - 12), (x1 + tw + 14, ly), col, -1)
        cv2.putText(vis, lbl, (x1 + 7, ly - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (15, 23, 42), 2)

    if plate_text:
        hud = f"BIEN SO: {plate_text}"
        (tw, th), _ = cv2.getTextSize(hud, cv2.FONT_HERSHEY_SIMPLEX, 0.85, 2)
        cv2.rectangle(vis, (14, 14), (28 + tw, 28 + th), (15, 23, 42), -1)
        cv2.rectangle(vis, (14, 14), (28 + tw, 28 + th), (34, 197, 94), 2)
        cv2.putText(vis, hud, (21, 21 + th), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (74, 222, 128), 2)


class CameraManager:
    """Quản lý webcam rời, luồng YOLO theo dõi thời gian thực (~14 FPS) và luồng OCR bất đồng bộ."""

    def __init__(self, cam_index=None, width=1280, height=720):
        self.lock = threading.Lock()
        self.cap = None
        self.cam_index = cam_index
        self.req_w = width
        self.req_h = height
        self.actual_w = 0
        self.actual_h = 0
        self.flip_h = False
        self.rotate = 0
        self.fps = 0.0
        self.err = ""
        self.running = True
        self.latest_frame = None
        self.latest_jpeg = self._make_placeholder("Đang kết nối webcam...")
        self.frame_seq = 0

        # Trang thai Live AI theo thoi gian thuc + template tracker 30 FPS
        self.live_ai = False
        self.ai_lock = threading.Lock()
        self.ai_plate_boxes = []
        self.ai_car_boxes = []
        self.ai_plate_text = ""
        self.ai_fps = 0.0
        self._last_yolo_hit_ts = 0.0
        self._last_fallback_ocr_ts = 0.0
        self._last_ocr_box_ts = 0.0
        self._track_tpl = None
        self._track_box = None
        self._track_miss_ts = 0.0
        self._track_w = 480
        self._track_h = 270

        self._thread = threading.Thread(target=self._loop, name="camera", daemon=True)
        self._yolo_thread = threading.Thread(target=self._yolo_loop, name="yolo_live", daemon=True)
        self._ocr_thread = threading.Thread(target=self._ocr_loop, name="ocr_async", daemon=True)
        self._thread.start()
        self._yolo_thread.start()
        self._ocr_thread.start()

    @staticmethod
    def _make_placeholder(msg):
        """Tạo khung ảnh thông báo khi chưa có tín hiệu webcam."""
        img = np.zeros((480, 854, 3), dtype=np.uint8)
        img[:] = (26, 30, 38)
        cv2.putText(img, "CK-HTTM AI DATA COLLECTOR", (40, 210), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (96, 165, 250), 2)
        cv2.putText(img, msg, (40, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (226, 232, 240), 2)
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        return buf.tobytes() if ok else b""

    @staticmethod
    def _open_capture(idx, w, h, allow_fallback=True):
        """Mở webcam trên Windows ưu tiên DirectShow (nhanh và ổn định cho webcam rời)."""
        backends = [cv2.CAP_DSHOW, cv2.CAP_ANY] if (os.name == "nt" and allow_fallback) else (
            [cv2.CAP_DSHOW] if os.name == "nt" else [cv2.CAP_ANY]
        )
        for be in backends:
            cap = cv2.VideoCapture(idx, be)
            if cap is not None and cap.isOpened():
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
                ok, frame = cap.read()
                if ok and frame is not None:
                    return cap, frame
                cap.release()
            elif cap is not None:
                cap.release()
        return None, None

    def _apply_transform(self, frame):
        """Áp dụng lật ngang / xoay khung hình theo cấu hình người dùng."""
        if self.flip_h:
            frame = cv2.flip(frame, 1)
        if self.rotate == 90:
            frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
        elif self.rotate == 180:
            frame = cv2.rotate(frame, cv2.ROTATE_180)
        elif self.rotate == 270:
            frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return frame

    def _connect_locked(self, idx, w, h):
        """Đóng camera cũ (nếu có) và mở camera mới trong vùng khóa."""
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

        candidates = [idx] if idx is not None else [1, 0, 2, 3]
        for c in candidates:
            cap, frame = self._open_capture(c, w, h, allow_fallback=(idx is not None))
            if cap is not None:
                self.cap = cap
                self.cam_index = c
                self.req_w, self.req_h = w, h
                frame = self._apply_transform(frame)
                self.actual_h, self.actual_w = frame.shape[:2]
                self.latest_frame = frame
                ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
                if ok:
                    self.latest_jpeg = buf.tobytes()
                self.err = ""
                return True
        self.err = "Khong mo duoc webcam (thu doi cong USB hoac dong app khac dang dung camera)"
        self.latest_frame = None
        self.latest_jpeg = self._make_placeholder("Khong tim thay webcam - Kiem tra cap USB / chon cong khac")
        return False

    def select(self, idx=None, width=None, height=None, flip_h=None, rotate=None):
        """Đổi camera, độ phân giải hoặc chế độ xoay/lật."""
        with self.lock:
            if flip_h is not None:
                self.flip_h = bool(flip_h)
            if rotate is not None and int(rotate) in (0, 90, 180, 270):
                self.rotate = int(rotate)
            need_reopen = (
                (idx is not None and int(idx) != self.cam_index)
                or (width is not None and int(width) != self.req_w)
                or (height is not None and int(height) != self.req_h)
                or (self.cap is None)
            )
            if need_reopen:
                new_idx = self.cam_index if idx is None else int(idx)
                new_w = self.req_w if width is None else int(width)
                new_h = self.req_h if height is None else int(height)
                return self._connect_locked(new_idx, new_w, new_h)
            return True

    def list_cameras(self, max_idx=4):
        """Dò danh sách camera khả dụng mà không làm gián đoạn camera đang chạy."""
        found = []
        with self.lock:
            active_idx = self.cam_index
            active_ok = self.cap is not None and self.cap.isOpened()
            active_w, active_h = self.actual_w, self.actual_h

        if active_ok and active_idx is not None:
            found.append({"index": active_idx, "label": f"Camera {active_idx} ({active_w}x{active_h}) [Đang dùng]", "active": True})

        for i in range(max_idx + 1):
            if active_ok and i == active_idx:
                continue
            cap, frame = self._open_capture(i, 640, 480, allow_fallback=False)
            if cap is not None:
                h, w = frame.shape[:2]
                found.append({"index": i, "label": f"Camera {i} ({w}x{h})", "active": False})
                cap.release()
        found.sort(key=lambda x: x["index"])
        return found

    def get_frame(self):
        """Trả bản sao frame BGR độ phân giải đầy đủ hiện tại."""
        with self.lock:
            return None if self.latest_frame is None else self.latest_frame.copy()

    def get_status(self):
        """Trả trạng thái kết nối và thông số camera hiện tại (không chặn nếu đang dò camera)."""
        acquired = self.lock.acquire(timeout=0.1)
        try:
            return {
                "connected": self.cap is not None and self.latest_frame is not None,
                "cam_index": self.cam_index,
                "width": self.actual_w,
                "height": self.actual_h,
                "req_w": self.req_w,
                "req_h": self.req_h,
                "flip_h": self.flip_h,
                "rotate": self.rotate,
                "fps": round(self.fps, 1),
                "error": self.err,
            }
        finally:
            if acquired:
                self.lock.release()

    def set_live_ai(self, enabled):
        """Bật/tắt chế độ theo dõi AI thời gian thực."""
        with self.ai_lock:
            self.live_ai = bool(enabled)
            if not self.live_ai:
                self.ai_plate_boxes = []
                self.ai_car_boxes = []
                self.ai_plate_text = ""
                self.ai_fps = 0.0
                self._track_tpl = None
                self._track_box = None
                self._track_miss_ts = 0.0

    def _set_tracker_locked(self, frame, box):
        """Khởi tạo/cập nhật mẫu ảnh xám (480x270) để bám khung theo từng frame ở tốc độ cao."""
        tw, th = self._track_w, self._track_h
        gray = cv2.cvtColor(cv2.resize(frame, (tw, th)), cv2.COLOR_BGR2GRAY)
        bw = max(int(round(box["w"] * tw)), 20)
        bh = max(int(round(box["h"] * th)), 14)
        cx = int(round(box["xc"] * tw))
        cy = int(round(box["yc"] * th))
        x1 = max(0, min(tw - bw, cx - bw // 2))
        y1 = max(0, min(th - bh, cy - bh // 2))
        x2 = min(tw, x1 + bw)
        y2 = min(th, y1 + bh)
        if x2 - x1 >= 10 and y2 - y1 >= 8:
            self._track_tpl = gray[y1:y2, x1:x2].copy()
            self._track_box = dict(box)
            self._track_miss_ts = 0.0

    def _track_frame(self, frame):
        """Cập nhật vị trí khung biển số ngay trên frame camera hiện tại (~3ms bằng matchTemplate)."""
        with self.ai_lock:
            if not self.live_ai or self._track_tpl is None or self._track_box is None:
                return
            tpl = self._track_tpl
            tb = dict(self._track_box)
        th_p, tw_p = tpl.shape[:2]
        tw, th = self._track_w, self._track_h
        gray = cv2.cvtColor(cv2.resize(frame, (tw, th)), cv2.COLOR_BGR2GRAY)
        cx = int(round(tb["xc"] * tw))
        cy = int(round(tb["yc"] * th))
        sx1 = max(0, cx - tw_p // 2 - 80)
        sy1 = max(0, cy - th_p // 2 - 60)
        sx2 = min(tw, cx + tw_p // 2 + 80)
        sy2 = min(th, cy + th_p // 2 + 60)
        roi = gray[sy1:sy2, sx1:sx2]
        if roi.shape[0] < th_p or roi.shape[1] < tw_p:
            return
        res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        now = time.perf_counter()
        with self.ai_lock:
            if not self.live_ai or self._track_box is None:
                return
            if max_val >= 0.45:
                nx1 = sx1 + max_loc[0]
                ny1 = sy1 + max_loc[1]
                nxc = (nx1 + tw_p / 2.0) / tw
                nyc = (ny1 + th_p / 2.0) / th
                self._track_box["xc"] = nxc
                self._track_box["yc"] = nyc
                self._track_miss_ts = 0.0
                if self.ai_plate_boxes:
                    self.ai_plate_boxes[0]["xc"] = nxc
                    self.ai_plate_boxes[0]["yc"] = nyc
            else:
                if self._track_miss_ts == 0.0:
                    self._track_miss_ts = now
                elif now - self._track_miss_ts > 0.30:
                    self._track_tpl = None
                    self._track_box = None
                    self.ai_plate_boxes = []

    def get_live_ai_state(self):
        """Trả kết quả theo dõi AI hiện tại (< 1ms)."""
        with self.ai_lock:
            return {
                "enabled": self.live_ai,
                "plate_text": self.ai_plate_text,
                "plate_boxes": list(self.ai_plate_boxes),
                "car_boxes": list(self.ai_car_boxes),
                "ai_fps": round(self.ai_fps, 1),
            }

    def _yolo_loop(self):
        """Vòng lặp YOLO chạy liên tục (~14 FPS) bám theo biển số/xe di chuyển."""
        t0 = time.perf_counter()
        n = 0
        while self.running:
            if not self.live_ai:
                time.sleep(0.08)
                continue
            frame = self.get_frame()
            if frame is None:
                time.sleep(0.05)
                continue

            yolo_plate = get_yolo_model("bien_so")
            yolo_lx = get_yolo_model("loai_xe")
            yolo_nl = get_yolo_model("nhien_lieu")

            new_plates = []
            if yolo_plate is not None:
                for yd in yolo_plate.detect(frame, conf_thres=0.28):
                    new_plates.append({
                        "xc": yd["xc"], "yc": yd["yc"], "w": yd["w"], "h": yd["h"],
                        "conf": yd["conf"], "source": "yolo",
                    })
            new_cars = []
            if yolo_lx is not None:
                for cd in yolo_lx.detect(frame, conf_thres=0.35):
                    new_cars.append(cd | {"task": "loai_xe"})
            if yolo_nl is not None:
                for cd in yolo_nl.detect(frame, conf_thres=0.35):
                    new_cars.append(cd | {"task": "nhien_lieu"})

            now = time.perf_counter()
            with self.ai_lock:
                if new_plates:
                    self.ai_plate_boxes = new_plates
                    self._last_yolo_hit_ts = now
                    self._set_tracker_locked(frame, new_plates[0])
                elif now - self._last_yolo_hit_ts > 0.35 and self._track_tpl is None:
                    if self.ai_plate_boxes and self.ai_plate_boxes[0].get("source") == "yolo":
                        self.ai_plate_boxes = []
                    if now - self._last_yolo_hit_ts > 1.5 and now - self._last_fallback_ocr_ts > 1.5:
                        self.ai_plate_text = ""
                self.ai_car_boxes = new_cars

            n += 1
            dt = now - t0
            if dt >= 1.0:
                self.ai_fps = n / dt
                n = 0
                t0 = now
            time.sleep(0.005)

    def _ocr_loop(self):
        """Vòng lặp OCR bất đồng bộ: đọc chữ biển số và khởi tạo template bám cho biển mới."""
        while self.running:
            if not self.live_ai:
                time.sleep(0.15)
                continue
            frame = self.get_frame()
            if frame is None:
                time.sleep(0.1)
                continue

            with self.ai_lock:
                pboxes = list(self.ai_plate_boxes)
                has_tpl = self._track_tpl is not None
                last_hit = self._last_yolo_hit_ts
            now = time.perf_counter()

            try:
                if pboxes:
                    # Đã có khung (YOLO hoặc Tracker) -> chỉ cắt đúng vùng khung để đọc chữ & làm mới template
                    res = ocr_on_image(frame, box=pboxes[0], use_yolo=False)
                    txt = (res.get("plate_text") or "").strip()
                    with self.ai_lock:
                        if txt:
                            self.ai_plate_text = txt
                        if self.live_ai and pboxes:
                            self._set_tracker_locked(frame, pboxes[0])
                        self._last_ocr_box_ts = now
                    time.sleep(0.85 if has_tpl else 0.3)
                    continue

                # Chưa khóa được khung nào -> quét OCR ở 640px để tìm biển (hỗ trợ cả biển 2 hàng)
                if now - last_hit > 0.5:
                    H, W = frame.shape[:2]
                    scale = 640.0 / max(1, W)
                    small = cv2.resize(frame, (640, max(1, int(H * scale)))) if W > 640 else frame
                    res = ocr_on_image(small, box=None, use_yolo=False)
                    dets = res.get("detections") or []
                    with self.ai_lock:
                        if self.live_ai and not self.ai_plate_boxes and dets:
                            best = dets[0]
                            box_dict = {
                                "xc": best["xc"], "yc": best["yc"], "w": best["w"], "h": best["h"],
                                "conf": best["conf"], "source": "ocr", "text": best.get("text", ""),
                            }
                            self.ai_plate_boxes = [box_dict]
                            self.ai_plate_text = res.get("plate_text") or best.get("text", "")
                            self._set_tracker_locked(frame, box_dict)
                            self._last_fallback_ocr_ts = time.perf_counter()
                        elif self.live_ai and not dets and (time.perf_counter() - self._last_yolo_hit_ts > 1.5):
                            self.ai_plate_text = ""
            except Exception:
                pass
            time.sleep(0.25)

    def _loop(self):
        """Vòng lặp đọc camera nền, bám khung biển số tức thì (~30 FPS) và vẽ overlay xem trước."""
        with self.lock:
            self._connect_locked(self.cam_index, self.req_w, self.req_h)
        t0 = time.perf_counter()
        n = 0
        while self.running:
            with self.lock:
                cap = self.cap
            if cap is None:
                time.sleep(0.3)
                continue
            ok, frame = cap.read()
            if not ok or frame is None:
                with self.lock:
                    self.err = "Mat tin hieu webcam"
                time.sleep(0.1)
                continue

            frame = self._apply_transform(frame)
            vis = frame
            if self.live_ai:
                self._track_frame(frame)
                with self.ai_lock:
                    pboxes = list(self.ai_plate_boxes)
                    cboxes = list(self.ai_car_boxes)
                    ptxt = self.ai_plate_text
                if pboxes or cboxes:
                    vis = frame.copy()
                    draw_ai_overlay(vis, pboxes, cboxes, ptxt)

            ok_jpg, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
            with self.lock:
                self.actual_h, self.actual_w = frame.shape[:2]
                self.latest_frame = frame
                if ok_jpg:
                    self.latest_jpeg = buf.tobytes()
                self.frame_seq += 1
                self.err = ""
            n += 1
            dt = time.perf_counter() - t0
            if dt >= 1.0:
                self.fps = n / dt
                n = 0
                t0 = time.perf_counter()
            time.sleep(0.005)

    def stop(self):
        """Dừng luồng camera và giải phóng thiết bị."""
        self.running = False
        with self.lock:
            if self.cap is not None:
                self.cap.release()
                self.cap = None


class CollectorHandler(BaseHTTPRequestHandler):
    """HTTP API + Web UI server cho công cụ thu thập dữ liệu train AI."""

    protocol_version = "HTTP/1.1"
    cam: CameraManager = None  # gán lúc khởi tạo server

    def log_message(self, format, *args):
        return

    def _send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, code, data, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            index_file = os.path.join(STATIC_DIR, "index.html")
            with open(index_file, "rb") as f:
                return self._send_bytes(200, f.read(), "text/html; charset=utf-8")

        if path == "/video_feed":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            last_seq = -1
            try:
                while self.cam.running:
                    with self.cam.lock:
                        seq = self.cam.frame_seq
                        jpg = self.cam.latest_jpeg
                    if seq != last_seq or seq == 0:
                        last_seq = seq
                        hdr = (
                            f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpg)}\r\n\r\n"
                        ).encode("ascii")
                        self.wfile.write(hdr + jpg + b"\r\n")
                        self.wfile.flush()
                    time.sleep(0.025)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

        if path == "/api/snapshot.jpg":
            frame = self.cam.get_frame()
            if frame is None:
                return self._send_bytes(200, self.cam.latest_jpeg, "image/jpeg")
            ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            return self._send_bytes(200, buf.tobytes() if ok else self.cam.latest_jpeg, "image/jpeg")

        if path == "/api/camera/status":
            return self._send_json(200, self.cam.get_status())

        if path == "/api/live_ai/state":
            return self._send_json(200, self.cam.get_live_ai_state())

        if path == "/api/camera/list":
            return self._send_json(200, {"cameras": self.cam.list_cameras(), "status": self.cam.get_status()})

        if path == "/api/overview":
            return self._send_json(200, {
                "tasks": {t: dataset_summary(t, "all")["stats"] | {"title": TASKS[t]["title"], "classes": read_classes(t)} for t in TASKS},
                "yolo": yolo_status(),
            })

        if path == "/api/slots":
            with open(SLOTS_FILE, encoding="utf-8-sig") as f:
                return self._send_json(200, json.load(f))

        if path.startswith("/api/dataset/"):
            task = path.split("/")[-1]
            if task not in TASKS and task != "xe_bien_so":
                return self._send_json(404, {"error": "Task không tồn tại"})
            fmode = qs.get("filter", ["all"])[0]
            return self._send_json(200, dataset_summary(task, fmode))

        if path.startswith("/api/image/"):
            parts = path.split("/")
            if len(parts) != 5:
                return self._send_json(400, {"error": "Đường dẫn không hợp lệ"})
            _, _, _, task, fname = parts
            fname = urllib.parse.unquote(fname)
            if (task not in TASKS and task != "xe_bien_so") or not SAFE_NAME_RE.match(fname):
                return self._send_json(404, {"error": "Không tìm thấy"})
            real_task = "bien_so" if task == "xe_bien_so" else task
            fpath = os.path.join(DATASETS_DIR, real_task, "images", fname)
            if not os.path.isfile(fpath) and real_task in ("loai_xe", "nhien_lieu"):
                fpath = os.path.join(DATASETS_DIR, "bien_so", "images", fname)
            if not os.path.isfile(fpath):
                return self._send_json(404, {"error": "Tệp không tồn tại"})
            ctype = mimetypes.guess_type(fpath)[0] or "image/jpeg"
            with open(fpath, "rb") as f:
                return self._send_bytes(200, f.read(), ctype)

        if path.startswith("/api/label/"):
            parts = path.split("/")
            if len(parts) != 5:
                return self._send_json(400, {"error": "Đường dẫn không hợp lệ"})
            _, _, _, task, fname = parts
            fname = urllib.parse.unquote(fname)
            if (task not in TASKS and task != "xe_bien_so") or not SAFE_NAME_RE.match(fname):
                return self._send_json(404, {"error": "Không tìm thấy"})
            stem = os.path.splitext(fname)[0]
            if task == "xe_bien_so":
                bs_lbl = os.path.join(DATASETS_DIR, "bien_so", "labels", stem + ".txt")
                lx_lbl = os.path.join(DATASETS_DIR, "loai_xe", "labels", stem + ".txt")
                nl_lbl = os.path.join(DATASETS_DIR, "nhien_lieu", "labels", stem + ".txt")
                bs_boxes = parse_yolo_file(bs_lbl)
                lx_boxes = parse_yolo_file(lx_lbl)
                nl_boxes = parse_yolo_file(nl_lbl)
                lx_cls = read_classes("loai_xe")
                nl_cls = read_classes("nhien_lieu")
                meta = read_plate_rows().get(fname, {})
                lx_idx = lx_boxes[0]["cls"] if lx_boxes else (lx_cls.index(meta["loai_xe"]) if meta.get("loai_xe") in lx_cls else 0)
                nl_idx = nl_boxes[0]["cls"] if nl_boxes else (nl_cls.index(meta["nhien_lieu"]) if meta.get("nhien_lieu") in nl_cls else 0)
                car_boxes = lx_boxes if lx_boxes else nl_boxes
                return self._send_json(200, {
                    "name": fname,
                    "has_label": any(os.path.exists(p) for p in (bs_lbl, lx_lbl, nl_lbl)),
                    "plate_boxes": bs_boxes,
                    "car_boxes": car_boxes,
                    "plate_text": meta.get("plate_text", ""),
                    "loai_xe_idx": lx_idx,
                    "nhien_lieu_idx": nl_idx,
                    "loai_xe_classes": lx_cls,
                    "nhien_lieu_classes": nl_cls,
                })
            lbl_path = os.path.join(DATASETS_DIR, task, "labels", stem + ".txt")
            out = {
                "name": fname,
                "has_label": os.path.exists(lbl_path),
                "boxes": parse_yolo_file(lbl_path),
                "classes": read_classes(task),
            }
            if task == "bien_so":
                out["plate_text"] = read_plate_texts().get(fname, "")
            return self._send_json(200, out)

        return self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            data = self._read_json()
        except Exception as e:
            return self._send_json(400, {"error": f"JSON lỗi: {e}"})

        if path == "/api/camera/select":
            ok = self.cam.select(
                idx=data.get("index"),
                width=data.get("width"),
                height=data.get("height"),
                flip_h=data.get("flip_h"),
                rotate=data.get("rotate"),
            )
            return self._send_json(200 if ok else 500, {"ok": ok, "status": self.cam.get_status()})

        if path == "/api/slots":
            slots = data.get("slots", [])
            with open(SLOTS_FILE, "w", encoding="utf-8") as f:
                json.dump({"slots": slots}, f, ensure_ascii=False, indent=2)
            return self._send_json(200, {"ok": True, "count": len(slots)})

        if path == "/api/live_ai":
            self.cam.set_live_ai(bool(data.get("enabled", False)))
            return self._send_json(200, {"ok": True, **self.cam.get_live_ai_state()})

        if path == "/api/ocr_plate":
            task = data.get("task")
            fname = data.get("image_name")
            if task and fname:
                if (task not in TASKS and task != "xe_bien_so") or not SAFE_NAME_RE.match(fname):
                    return self._send_json(400, {"ok": False, "error": "Tham số ảnh không hợp lệ"})
                real_task = "bien_so" if task == "xe_bien_so" else task
                fpath = os.path.join(DATASETS_DIR, real_task, "images", fname)
                if not os.path.isfile(fpath) and real_task in ("loai_xe", "nhien_lieu"):
                    fpath = os.path.join(DATASETS_DIR, "bien_so", "images", fname)
                if not os.path.isfile(fpath):
                    return self._send_json(404, {"ok": False, "error": "Không tìm thấy ảnh"})
                img = cv2.imdecode(np.fromfile(fpath, np.uint8), cv2.IMREAD_COLOR)
            else:
                img = self.cam.get_frame()
            if img is None:
                return self._send_json(503, {"ok": False, "error": "Chưa có ảnh từ camera"})
            try:
                out = ocr_on_image(img, box=data.get("box"))
                return self._send_json(200, out)
            except Exception as e:
                return self._send_json(500, {"ok": False, "error": f"Lỗi OCR: {e}"})

        if path == "/api/capture":
            frame = self.cam.get_frame()
            if frame is None:
                return self._send_json(503, {"ok": False, "error": "Chưa có khung hình từ webcam"})
            tasks = data.get("tasks") or []
            if isinstance(tasks, str):
                tasks = [tasks]
            valid_tasks = [t for t in tasks if t in TASKS]
            if not valid_tasks:
                return self._send_json(400, {"ok": False, "error": "Chưa chọn mục tiêu dataset"})

            annotations = data.get("annotations") or {}
            mark_empty = bool(data.get("mark_empty", False))
            plate_text = data.get("plate_text", "")
            if "bien_so" in valid_tasks and data.get("auto_ocr_plate") and not annotations.get("bien_so"):
                try:
                    # Chạy nhanh YOLO bien_so.onnx (~69ms) trên đúng khung hình vừa chụp để khớp 100% vị trí
                    yolo_plate = get_yolo_model("bien_so")
                    ydets = yolo_plate.detect(frame, conf_thres=0.35) if yolo_plate is not None else []
                    if ydets:
                        annotations["bien_so"] = [
                            {"cls": 0, "xc": d["xc"], "yc": d["yc"], "w": d["w"], "h": d["h"]}
                            for d in ydets[:1]
                        ]
                        if not plate_text:
                            res_p = ocr_on_image(frame, box=ydets[0])
                            plate_text = res_p.get("plate_text") or self.cam.ai_plate_text
                    else:
                        st_ai = self.cam.get_live_ai_state()
                        if st_ai["plate_boxes"]:
                            annotations["bien_so"] = [
                                {"cls": 0, "xc": d["xc"], "yc": d["yc"], "w": d["w"], "h": d["h"]}
                                for d in st_ai["plate_boxes"][:1]
                            ]
                        if not plate_text and st_ai["plate_text"]:
                            plate_text = st_ai["plate_text"]
                except Exception:
                    pass
            prefix = re.sub(r"[^A-Za-z0-9_-]", "", str(data.get("prefix", "cam"))) or "cam"
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            fname = f"{prefix}_{stamp}.jpg"
            saved = []

            # Luu 1 anh duy nhat cho nhom Xe & Bien so (tai bien_so/images/) de khong trung lap 3 ban
            vehicle_tasks = [t for t in valid_tasks if t in ("bien_so", "loai_xe", "nhien_lieu")]
            if vehicle_tasks:
                save_jpg(os.path.join(DATASETS_DIR, "bien_so", "images", fname), frame, quality=95)
                for t in vehicle_tasks:
                    boxes = annotations.get(t) or []
                    lbl_path = os.path.join(DATASETS_DIR, t, "labels", f"{prefix}_{stamp}.txt")
                    if boxes:
                        write_yolo_file(lbl_path, boxes)
                    elif mark_empty:
                        write_yolo_file(lbl_path, [])
                    saved.append({"task": t, "file": fname, "n_boxes": len(boxes)})
                lx_name = str(data.get("loai_xe_name", ""))
                nl_name = str(data.get("nhien_lieu_name", ""))
                if plate_text or lx_name or nl_name:
                    upsert_plate_text(fname, plate_text, loai_xe=lx_name, nhien_lieu=nl_name)

            if "o_do" in valid_tasks:
                save_jpg(os.path.join(DATASETS_DIR, "o_do", "images", fname), frame, quality=95)
                boxes = annotations.get("o_do") or []
                lbl_path = os.path.join(DATASETS_DIR, "o_do", "labels", f"{prefix}_{stamp}.txt")
                if boxes:
                    write_yolo_file(lbl_path, boxes)
                elif mark_empty:
                    write_yolo_file(lbl_path, [])
                saved.append({"task": "o_do", "file": fname, "n_boxes": len(boxes)})

            return self._send_json(200, {"ok": True, "saved": saved})

        if path == "/api/upload":
            import base64
            task = data.get("task")
            if task not in TASKS and task != "xe_bien_so":
                return self._send_json(400, {"ok": False, "error": "Task không hợp lệ"})
            real_task = "bien_so" if task in ("xe_bien_so", "loai_xe", "nhien_lieu") else task
            b64 = data.get("image_base64", "")
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            raw = base64.b64decode(b64)
            arr = np.frombuffer(raw, np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is None:
                return self._send_json(400, {"ok": False, "error": "Không đọc được ảnh tải lên"})
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            fname = f"up_{stamp}.jpg"
            save_jpg(os.path.join(DATASETS_DIR, real_task, "images", fname), img, quality=95)
            return self._send_json(200, {"ok": True, "file": fname})

        if path.startswith("/api/label/"):
            parts = path.split("/")
            if len(parts) != 5:
                return self._send_json(400, {"error": "Đường dẫn không hợp lệ"})
            _, _, _, task, fname = parts
            fname = urllib.parse.unquote(fname)
            if (task not in TASKS and task != "xe_bien_so") or not SAFE_NAME_RE.match(fname):
                return self._send_json(404, {"error": "Không tìm thấy"})
            stem = os.path.splitext(fname)[0]
            if task == "xe_bien_so":
                bs_lbl = os.path.join(DATASETS_DIR, "bien_so", "labels", stem + ".txt")
                lx_lbl = os.path.join(DATASETS_DIR, "loai_xe", "labels", stem + ".txt")
                nl_lbl = os.path.join(DATASETS_DIR, "nhien_lieu", "labels", stem + ".txt")
                plate_boxes = data.get("plate_boxes") or []
                car_boxes = data.get("car_boxes") or []
                lx_idx = int(data.get("loai_xe_idx", 0))
                nl_idx = int(data.get("nhien_lieu_idx", 0))
                if plate_boxes:
                    write_yolo_file(bs_lbl, [{"cls": 0, **b} for b in plate_boxes])
                elif os.path.exists(bs_lbl):
                    os.remove(bs_lbl)
                if car_boxes:
                    write_yolo_file(lx_lbl, [{"cls": lx_idx, "xc": b["xc"], "yc": b["yc"], "w": b["w"], "h": b["h"]} for b in car_boxes])
                    write_yolo_file(nl_lbl, [{"cls": nl_idx, "xc": b["xc"], "yc": b["yc"], "w": b["w"], "h": b["h"]} for b in car_boxes])
                else:
                    for p in (lx_lbl, nl_lbl):
                        if os.path.exists(p):
                            os.remove(p)
                lx_cls = read_classes("loai_xe")
                nl_cls = read_classes("nhien_lieu")
                lx_name = lx_cls[lx_idx] if 0 <= lx_idx < len(lx_cls) else ""
                nl_name = nl_cls[nl_idx] if 0 <= nl_idx < len(nl_cls) else ""
                upsert_plate_text(fname, data.get("plate_text", ""), loai_xe=lx_name, nhien_lieu=nl_name)
                return self._send_json(200, {"ok": True})

            lbl_path = os.path.join(DATASETS_DIR, task, "labels", stem + ".txt")
            if data.get("clear"):
                if os.path.exists(lbl_path):
                    os.remove(lbl_path)
            else:
                boxes = data.get("boxes") or []
                write_yolo_file(lbl_path, boxes)
            if task == "bien_so" and "plate_text" in data:
                upsert_plate_text(fname, data.get("plate_text", ""))
            return self._send_json(200, {"ok": True})

        if path.startswith("/api/classes/"):
            task = path.split("/")[-1]
            if task not in TASKS:
                return self._send_json(404, {"error": "Task không tồn tại"})
            cls_list = [str(x).strip() for x in (data.get("classes") or []) if str(x).strip()]
            if not cls_list:
                return self._send_json(400, {"error": "Danh sách lớp không được rỗng"})
            cfile = os.path.join(DATASETS_DIR, task, "classes.txt")
            with open(cfile, "w", encoding="utf-8") as f:
                f.write("\n".join(cls_list) + "\n")
            return self._send_json(200, {"ok": True, "classes": cls_list})

        return self._send_json(404, {"error": "Not found"})

    def do_DELETE(self):
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/image/"):
            parts = path.split("/")
            if len(parts) != 5:
                return self._send_json(400, {"error": "Đường dẫn không hợp lệ"})
            _, _, _, task, fname = parts
            fname = urllib.parse.unquote(fname)
            if (task not in TASKS and task != "xe_bien_so") or not SAFE_NAME_RE.match(fname):
                return self._send_json(404, {"error": "Không tìm thấy"})
            stem = os.path.splitext(fname)[0]
            if task in ("xe_bien_so", "bien_so"):
                for t in ("bien_so", "loai_xe", "nhien_lieu"):
                    ip = os.path.join(DATASETS_DIR, t, "images", fname)
                    lp = os.path.join(DATASETS_DIR, t, "labels", stem + ".txt")
                    if os.path.exists(ip):
                        os.remove(ip)
                    if os.path.exists(lp):
                        os.remove(lp)
                upsert_plate_text(fname, "")
                return self._send_json(200, {"ok": True})
            img_path = os.path.join(DATASETS_DIR, task, "images", fname)
            lbl_path = os.path.join(DATASETS_DIR, task, "labels", stem + ".txt")
            if os.path.exists(img_path):
                os.remove(img_path)
            if os.path.exists(lbl_path):
                os.remove(lbl_path)
            return self._send_json(200, {"ok": True})
        return self._send_json(404, {"error": "Not found"})


def main():
    """Khởi động webcam manager, mở HTTP server localhost và tự mở trình duyệt."""
    ap = argparse.ArgumentParser(description="Web localhost thu thap du lieu train AI (CK-HTTM)")
    ap.add_argument("--cam", type=int, default=None, help="Cong webcam (0, 1, 2...; bo trong = tu do)")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    ensure_dirs()
    cam = CameraManager(cam_index=args.cam, width=args.width, height=args.height)
    CollectorHandler.cam = cam

    server = ThreadingHTTPServer(("127.0.0.1", args.port), CollectorHandler)
    url = f"http://localhost:{args.port}"
    print("=" * 60)
    print(f"  CK-HTTM AI DATA COLLECTOR dang chay tai: {url}")
    print("  Nhan Ctrl+C de dung.")
    print("=" * 60)
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDang tat server...")
    finally:
        cam.stop()
        server.server_close()


if __name__ == "__main__":
    main()
