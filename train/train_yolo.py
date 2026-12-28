# -*- coding: utf-8 -*-
"""
================================================================
  TRAIN YOLOv8 CHUNG CHO 4 BÀI TOÁN AI — CK-HTTM
================================================================
  Kế thừa đầy đủ kỹ thuật train từ bộ của mentor (buổi 6):
    - Hỗ trợ chuẩn hóa nhãn cả Bounding Box lẫn Polygon (Segment -> BBox)
    - Hỗ trợ --only-verified (lọc theo verified.txt), --prepare-only, --chi-xuat-onnx
    - Hỗ trợ --them THU_MUC (kể cả cấu trúc Roboflow .../images/ <-> .../labels/)
    - Data Augmentation riêng: bien_so tắt lật ngang (fliplr=0.0, scale=0.5, patience=25);
      loai_xe / nhien_lieu / o_do bật lật ngang (fliplr=0.5, degrees=10, hsv_v=0.4)
    - Tự sao lưu model cũ thành <task>_cu.pt / <task>_cu.onnx trước khi ghi đè
    - Đánh giá mAP50, mAP50-95, Precision, Recall và xuất ONNX (opset=12, simplify=True)

  Cách chạy:
    python train_yolo.py --chi-kiem-tra
    python train_yolo.py --task bien_so --them ../datasets/bien_so_gia --base ../models/bien_so.pt
    python train_yolo.py --task loai_xe --epochs 80 --base ../models/xe_best_buoi6.pt
    python train_yolo.py --task nhien_lieu --epochs 80
    python train_yolo.py --task o_do --epochs 60
================================================================
"""

import argparse
import glob
import os
import random
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATASETS_DIR = os.path.join(ROOT, "datasets")
MODELS_DIR = os.path.join(ROOT, "models")

TASKS = ("bien_so", "loai_xe", "nhien_lieu", "o_do")
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def doc_lop(task):
    """Đọc danh sách tên lớp từ datasets/<task>/classes.txt."""
    cfile = os.path.join(DATASETS_DIR, task, "classes.txt")
    if os.path.exists(cfile):
        with open(cfile, encoding="utf-8-sig") as f:
            cls = [x.strip() for x in f if x.strip() and not x.strip().startswith("#")]
        if cls:
            return cls
    return [task]


def doc_nhan_chuan_hoa(lbl_path, force_class0=False):
    """Đọc tệp nhãn YOLO; chuyển nhãn đa giác (segment) sang khung chữ nhật chuẩn YOLO."""
    out = []
    with open(lbl_path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            v = line.split()
            if len(v) == 5:
                cid = "0" if force_class0 else v[0]
                out.append(cid + " " + " ".join(v[1:]))
            elif len(v) > 5 and len(v) % 2 == 1:
                xs = [float(x) for x in v[1::2]]
                ys = [float(y) for y in v[2::2]]
                x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
                cid = "0" if force_class0 else v[0]
                out.append(f"{cid} {(x1 + x2) / 2:.6f} {(y1 + y2) / 2:.6f} {x2 - x1:.6f} {y2 - y1:.6f}")
    return out


def gom_du_lieu(thu_muc, only_verified=False):
    """Gom các cặp (ảnh, nhãn .txt) từ images/ của task, ảnh dùng chung bien_so/images/, hoặc cây thư mục Roboflow."""
    lbl_dir = os.path.join(thu_muc, "labels")
    img_dir = os.path.join(thu_muc, "images")
    shared_img_dir = os.path.join(DATASETS_DIR, "bien_so", "images")

    verified = set()
    vfile = os.path.join(thu_muc, "verified.txt")
    if only_verified and os.path.exists(vfile):
        with open(vfile, encoding="utf-8-sig") as f:
            verified = {x.strip() for x in f if x.strip()}

    pairs = []
    if os.path.isdir(lbl_dir):
        img_by_stem = {}
        for d in (shared_img_dir, img_dir):
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(IMG_EXT):
                        img_by_stem[os.path.splitext(f)[0]] = os.path.join(d, f)
        for lf in sorted(os.listdir(lbl_dir)):
            if not lf.endswith(".txt"):
                continue
            stem = os.path.splitext(lf)[0]
            if stem in img_by_stem:
                img_path = img_by_stem[stem]
                if only_verified and verified and os.path.basename(img_path) not in verified:
                    continue
                pairs.append((img_path, os.path.join(lbl_dir, lf)))
        return pairs

    # Hỗ trợ thêm bộ dữ liệu kiểu Roboflow/YOLO (tìm đệ quy .../images/x.jpg <-> .../labels/x.txt)
    for img in sorted(glob.glob(os.path.join(thu_muc, "**", "*"), recursive=True)):
        if not img.lower().endswith(IMG_EXT):
            continue
        parts = img.replace("\\", "/").rsplit("/images/", 1)
        if len(parts) != 2:
            continue
        lbl = parts[0] + "/labels/" + os.path.splitext(parts[1])[0] + ".txt"
        if os.path.exists(lbl):
            pairs.append((img, lbl))
    return pairs


def thong_ke_lop(pairs, classes, force_class0=False):
    """Đếm tổng số bounding box theo từng lớp và số ảnh mẫu âm."""
    counts = {i: 0 for i in range(len(classes))}
    n_box = n_empty = 0
    for _, lp in pairs:
        lines = doc_nhan_chuan_hoa(lp, force_class0=force_class0)
        for line in lines:
            cid = int(float(line.split()[0]))
            if cid in counts:
                counts[cid] += 1
        n_box += len(lines)
        if len(lines) == 0:
            n_empty += 1
    return counts, n_box, n_empty


def tim_model_goc(base_arg):
    """Tìm model gốc từ đường dẫn trực tiếp, thư mục models/ hoặc tên chuẩn YOLO."""
    if os.path.isabs(base_arg):
        return base_arg
    for cand in (os.path.join(HERE, base_arg), os.path.join(MODELS_DIR, base_arg), os.path.join(ROOT, base_arg)):
        if os.path.exists(cand):
            return cand
    return base_arg


def main():
    """Kiểm tra dữ liệu, chia train/val, train YOLOv8, đánh giá, sao lưu bản cũ và xuất ONNX."""
    ap = argparse.ArgumentParser(description="Train YOLOv8 cho 4 bai toan AI CK-HTTM")
    ap.add_argument("--task", choices=TASKS, default="loai_xe")
    ap.add_argument("--them", action="append", default=[], help="Thu muc du lieu bo sung (YOLO/Roboflow)")
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--val", type=float, default=0.2)
    ap.add_argument("--base", default="yolov8n.pt")
    ap.add_argument("--onnx-imgsz", type=int, default=416)
    ap.add_argument("--only-verified", action="store_true", help="Chi dung anh da duyet trong verified.txt")
    ap.add_argument("--prepare-only", action="store_true", help="Chi chuan bi train/val va data.yaml, khong train")
    ap.add_argument("--chi-kiem-tra", action="store_true", help="Kiem tra so luong du lieu cua ca 4 task")
    ap.add_argument("--chi-xuat-onnx", action="store_true", help="Chi xuat models/<task>.pt sang .onnx")
    args = ap.parse_args()

    os.makedirs(MODELS_DIR, exist_ok=True)

    if args.chi_kiem_tra:
        print("================ KIEM TRA 4 DATASET ================")
        for t in TASKS:
            classes = doc_lop(t)
            pairs = gom_du_lieu(os.path.join(DATASETS_DIR, t), only_verified=args.only_verified)
            counts, n_box, n_empty = thong_ke_lop(pairs, classes, force_class0=(t == "bien_so"))
            detail = ", ".join(f"{classes[i]}={counts[i]}" for i in range(len(classes)))
            print(f"  {t:<12} | {len(pairs):>4} anh da nhan | {n_box:>4} khung ({detail}) | {n_empty} anh trong")
        syn_dir = os.path.join(DATASETS_DIR, "bien_so_gia")
        if os.path.isdir(syn_dir):
            syn_pairs = gom_du_lieu(syn_dir)
            print(f"  bien_so_gia  | {len(syn_pairs):>4} anh gia lap (dung --them ../datasets/bien_so_gia)")
        print("====================================================")
        return

    out_pt = os.path.join(MODELS_DIR, f"{args.task}.pt")
    out_onnx = os.path.join(MODELS_DIR, f"{args.task}.onnx")

    if args.chi_xuat_onnx:
        if not os.path.exists(out_pt):
            print(f"Chua co {out_pt}")
            return
        from ultralytics import YOLO
        exported = YOLO(out_pt).export(format="onnx", imgsz=args.onnx_imgsz, opset=12, simplify=True)
        shutil.copy(exported, out_onnx)
        print(f"Da xuat ONNX: {out_onnx}")
        return

    classes = doc_lop(args.task)
    ds_dir = os.path.join(DATASETS_DIR, args.task)
    pairs = gom_du_lieu(ds_dir, only_verified=args.only_verified)
    for extra in args.them:
        extra_abs = extra if os.path.isabs(extra) else os.path.join(HERE, extra)
        pairs += gom_du_lieu(extra_abs)

    force_c0 = args.task == "bien_so"
    counts, n_box, n_empty = thong_ke_lop(pairs, classes, force_class0=force_c0)
    print(f"================ TRAIN TASK: {args.task} ================")
    print(f"  Lop ({len(classes)})    : {', '.join(f'{i}:{n}' for i, n in enumerate(classes))}")
    print(f"  Anh co nhan: {len(pairs)} | Tong khung: {n_box} | Anh trong: {n_empty}")
    for i, name in enumerate(classes):
        print(f"    - {name:<12}: {counts[i]} khung")
    print("==========================================================")

    if len(pairs) < 20 or n_box == 0:
        print("Chua du du lieu (can >= 20 anh da gan nhan). Hay dung web localhost de chup & gan nhan them.")
        return

    work_dir = os.path.join(HERE, f"_work_{args.task}")
    if os.path.isdir(work_dir):
        shutil.rmtree(work_dir)
    random.seed(42)
    random.shuffle(pairs)
    n_val = max(2, int(len(pairs) * args.val))

    for split, subset in (("val", pairs[:n_val]), ("train", pairs[n_val:])):
        os.makedirs(os.path.join(work_dir, split, "images"), exist_ok=True)
        os.makedirs(os.path.join(work_dir, split, "labels"), exist_ok=True)
        for idx, (img_p, lbl_p) in enumerate(subset):
            ext = os.path.splitext(img_p)[1].lower()
            shutil.copy(img_p, os.path.join(work_dir, split, "images", f"{idx:05d}{ext}"))
            with open(os.path.join(work_dir, split, "labels", f"{idx:05d}.txt"), "w", encoding="utf-8") as lf:
                lf.write("\n".join(doc_nhan_chuan_hoa(lbl_p, force_class0=force_c0)))

    yaml_path = os.path.join(work_dir, "data.yaml")
    with open(yaml_path, "w", encoding="utf-8") as f:
        f.write(f"path: '{work_dir}'\ntrain: train/images\nval: val/images\nnames:\n")
        for i, name in enumerate(classes):
            f.write(f"  {i}: {name}\n")

    print(f"  Train: {len(pairs) - n_val} anh | Kiem tra: {n_val} anh")
    print(f"  Da tao {yaml_path}")
    if args.prepare_only:
        return

    try:
        from ultralytics import YOLO
    except ImportError:
        print("Chua cai ultralytics. Chay: pip install -r requirements_train.txt")
        return

    base = tim_model_goc(args.base)
    is_plate = args.task == "bien_so"
    model = YOLO(base)
    try:
        model.train(
            data=yaml_path,
            epochs=args.epochs,
            imgsz=args.imgsz,
            batch=args.batch,
            project=os.path.join(work_dir, "runs"),
            name=args.task,
            exist_ok=True,
            patience=25 if is_plate else 20,
            fliplr=0.0 if is_plate else 0.5,
            degrees=5 if is_plate else 10,
            hsv_v=0.4,
            scale=0.5 if is_plate else 0.5,
            plots=True,
            verbose=True,
        )
    except KeyboardInterrupt:
        print("\nDa dung train som.")

    best = os.path.join(work_dir, "runs", args.task, "weights", "best.pt")
    if not os.path.exists(best):
        print("Khong thay best.pt - train chua hoan tat.")
        return

    for p in (out_pt, out_onnx):
        if os.path.exists(p):
            shutil.copy(p, p.replace(args.task, f"{args.task}_cu"))
    shutil.copy(best, out_pt)

    if args.onnx_imgsz > 0:
        try:
            exported = YOLO(out_pt).export(format="onnx", imgsz=args.onnx_imgsz, opset=12, simplify=True)
            shutil.copy(exported, out_onnx)
            print(f"Da xuat ONNX ({args.onnx_imgsz}x{args.onnx_imgsz}): {out_onnx}")
        except Exception as e:
            print(f"LOI xuat ONNX: {e} -> thu lai voi --chi-xuat-onnx")

    try:
        m = YOLO(out_pt).val(data=yaml_path, imgsz=args.imgsz, verbose=False)
        print("\n================ KET QUA ================")
        print(f"  mAP50     : {m.box.map50:.3f}")
        print(f"  mAP50-95  : {m.box.map:.3f}")
        print(f"  Precision : {m.box.mp:.3f}")
        print(f"  Recall    : {m.box.mr:.3f}")
        print("=========================================")
    except Exception:
        pass
    print(f"Da luu PT: {out_pt}")


if __name__ == "__main__":
    main()
