# -*- coding: utf-8 -*-
"""
Module Thu thập Dataset Thực tế & Kiểm tra Giấy phép (Mục 3):
  - Kiểm tra giấy phép / quyền truy cập trước khi tải.
  - Không vượt qua tường đăng nhập hoặc tải dữ liệu riêng tư khi chưa có API Key / sự đồng ý.
  - Nhập dữ liệu camera thật hiện có trong dự án (`datasets/bien_so`, `datasets/o_do`).
  - Tải bộ dữ liệu công khai có giấy phép mở `CC BY 4.0` (`keremberke/license-plate-object-detection`,
    8.823 ảnh từ Roboflow/HuggingFace) phục vụ huấn luyện phát hiện ô tô & khung biển số.
  - Ghi rõ các nguồn cần người dùng cung cấp quyền/API Key (VNLP, Kaggle, Roboflow).
"""

import argparse
from collections import defaultdict
import csv
import io
import json
import os
from pathlib import Path
import re
import shutil
import urllib.request
import zipfile

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

SOURCES_AUDIT = [
    {
        "name": "Local Project Real Camera Datasets (datasets/bien_so, datasets/o_do)",
        "license": "Project-owned real captures",
        "requires_auth": False,
        "status": "AVAILABLE",
    },
    {
        "name": "keremberke/license-plate-object-detection (HuggingFace / Roboflow Public)",
        "url": "https://huggingface.co/datasets/keremberke/license-plate-object-detection",
        "license": "CC BY 4.0",
        "requires_auth": False,
        "status": "AVAILABLE",
    },
    {
        "name": "VNLP Dataset (fict-labs/VNLP)",
        "url": "https://github.com/fict-labs/VNLP",
        "license": "Non-commercial research (requires author email permission)",
        "requires_auth": True,
        "required_action": "Xin phép tác giả qua email phamtheanh@hdu.edu.vn để nhận bộ VNLP (~37.300 ảnh).",
        "status": "PERMISSION_REQUIRED",
    },
    {
        "name": "Vietnamese License Plate YOLO (Kaggle tanhphp/vietnamese-license-plates)",
        "url": "https://www.kaggle.com/datasets/tanhphp/vietnamese-license-plates",
        "license": "Unspecified on GitHub mirror; requires Kaggle account & KAGGLE_KEY",
        "requires_auth": True,
        "required_action": "Cung cấp KAGGLE_USERNAME / KAGGLE_KEY để tải từ Kaggle.",
        "status": "API_KEY_REQUIRED" if not os.environ.get("KAGGLE_KEY") else "AVAILABLE",
    },
    {
        "name": "Roboflow Universe Private/API Workspaces",
        "url": "https://universe.roboflow.com/",
        "license": "Per-project CC BY 4.0 / Private",
        "requires_auth": True,
        "required_action": "Cung cấp ROBOFLOW_API_KEY nếu muốn tải thêm workspace Roboflow.",
        "status": "API_KEY_REQUIRED" if not os.environ.get("ROBOFLOW_API_KEY") else "AVAILABLE",
    },
]


def import_local_real_datasets(raw_dir: Path, ann_dir: Path) -> dict:
    """Nhập ảnh camera thật từ datasets/bien_so và datasets/o_do vào raw/ theo từng phiên ghi hình."""
    plate_csv = ROOT / "datasets" / "bien_so" / "plate_texts.csv"
    plate_texts = {}
    if plate_csv.is_file():
        with plate_csv.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.reader(f):
                if len(r) >= 2 and r[0] != "image":
                    plate_texts[r[0]] = r[1].strip().upper()

    imported = 0
    sessions = set()
    for src_task, cam_role in [("bien_so", "entry"), ("o_do", "parking")]:
        img_dir = ROOT / "datasets" / src_task / "images"
        lbl_dir = ROOT / "datasets" / src_task / "labels"
        if not img_dir.is_dir():
            continue
        for img_p in sorted(img_dir.iterdir()):
            if img_p.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                continue
            m = re.search(r"(\d{8}_\d{4})", img_p.name)
            sess = f"local_{src_task}_{m.group(1)}" if m else f"local_{src_task}_misc"
            sessions.add(sess)
            dest = raw_dir / sess / cam_role / img_p.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.copy2(img_p, dest)
            imported += 1

            # Lưu hint OCR nếu có trong plate_texts.csv (vẫn cần auto_label/review xác nhận car+plate)
            lbl_p = lbl_dir / f"{img_p.stem}.txt"
            if lbl_p.is_file() and src_task == "bien_so":
                ann_p = ann_dir / sess / cam_role / f"{img_p.stem}.hint.json"
                ann_p.parent.mkdir(parents=True, exist_ok=True)
                if not ann_p.exists():
                    ann_p.write_text(
                        json.dumps({"plate_hint": plate_texts.get(img_p.name, ""), "yolo_label": str(lbl_p)}, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )

    return {"imported_images": imported, "sessions": len(sessions)}


def download_keremberke_cc_by_4(raw_dir: Path, ann_dir: Path, splits=("valid", "test", "train"), max_per_split: int = 0) -> dict:
    """
    Tải dataset công khai `keremberke/license-plate-object-detection` (License: CC BY 4.0).
    Chuyển COCO license_plate -> nhãn `plate1`/`plate2` kèm `car` bao ngoài sơ bộ (được auto_label tinh chỉnh thêm).
    """
    base_url = "https://huggingface.co/datasets/keremberke/license-plate-object-detection/resolve/main/data"
    cache_dir = HERE / "external_cc_by_4"
    cache_dir.mkdir(parents=True, exist_ok=True)

    stats = {}
    for sp in splits:
        zip_path = cache_dir / f"{sp}.zip"
        if not zip_path.is_file():
            url = f"{base_url}/{sp}.zip"
            print(f"Dang tai {url} (CC BY 4.0)...")
            urllib.request.urlretrieve(url, zip_path)

        extract_dir = cache_dir / sp
        coco_json = extract_dir / "_annotations.coco.json"
        if not coco_json.is_file():
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

        data = json.loads(coco_json.read_text(encoding="utf-8"))
        anns_by_img = defaultdict(list)
        for a in data.get("annotations", []):
            anns_by_img[a["image_id"]].append(a)

        count = 0
        for img_info in data.get("images", []):
            if max_per_split > 0 and count >= max_per_split:
                break
            fname = img_info["file_name"]
            src_img = extract_dir / fname
            if not src_img.is_file():
                continue

            # Gom theo prefix gốc (Cars224 / CarLongPlateGen...) để tránh rò rỉ frame cùng nguồn
            prefix = re.split(r"[_\.]", fname)[0][:24] or "ext"
            sess = f"ccby4_{sp}_{prefix}"
            dest_img = raw_dir / sess / "entry" / fname
            dest_img.parent.mkdir(parents=True, exist_ok=True)
            if not dest_img.exists():
                shutil.copy2(src_img, dest_img)

            w, h = int(img_info["width"]), int(img_info["height"])
            is_motorbike_file = "xemay" in fname.lower()
            objs = []
            if not is_motorbike_file:
                for a in anns_by_img.get(img_info["id"], []):
                    bx, by, bw, bh = a["bbox"]
                    x1, y1 = max(0, int(round(bx))), max(0, int(round(by)))
                    x2, y2 = min(w, int(round(bx + bw))), min(h, int(round(by + bh)))
                    if x2 - x1 < 6 or y2 - y1 < 4:
                        continue
                    layout = "plate2" if (x2 - x1) / max(1, y2 - y1) < 2.25 else "plate1"
                    # Ghi nhận hộp biển số ô tô thật từ CC BY 4.0; lớp car sẽ được YOLO detector bổ sung ở auto_label
                    objs.append({"class": layout, "box": [x1, y1, x2, y2], "text": "", "source_license": "CC BY 4.0"})

            # Lưu tệp seed COCO (ảnh xe máy xemay* chỉ dùng làm mẫu âm objects=[])
            seed_p = ann_dir / sess / "entry" / f"{Path(fname).stem}.seed.json"
            seed_p.parent.mkdir(parents=True, exist_ok=True)
            if not seed_p.exists():
                seed_p.write_text(
                    json.dumps({"image": f"{sess}/entry/{fname}", "is_negative_motorbike": is_motorbike_file, "objects": objs}, indent=2),
                    encoding="utf-8",
                )
            count += 1
        stats[sp] = count

    return {"license": "CC BY 4.0", "downloaded_splits": stats}


def main():
    ap = argparse.ArgumentParser(description="Thu thập dataset hợp lệ & kiểm tra giấy phép (Mục 3)")
    ap.add_argument("--raw", default=str(HERE / "raw"))
    ap.add_argument("--ann", default=str(HERE / "annotations"))
    ap.add_argument("--download-ccby4", action="store_true", help="Tải keremberke/license-plate-object-detection (CC BY 4.0)")
    ap.add_argument("--splits", default="valid,test,train")
    ap.add_argument("--max-per-split", type=int, default=0, help="Giới hạn ảnh mỗi split (0 = toàn bộ)")
    ap.add_argument("--report", default=str(ROOT / "reports" / "dataset_collection_report.json"))
    args = ap.parse_args()

    raw_dir, ann_dir = Path(args.raw), Path(args.ann)
    local_res = import_local_real_datasets(raw_dir, ann_dir)
    ext_res = {}
    if args.download_ccby4:
        splits = tuple(s.strip() for s in args.splits.split(",") if s.strip())
        ext_res = download_keremberke_cc_by_4(raw_dir, ann_dir, splits=splits, max_per_split=args.max_per_split)

    report = {
        "sources_audit": SOURCES_AUDIT,
        "local_real_datasets": local_res,
        "external_cc_by_4": ext_res,
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
