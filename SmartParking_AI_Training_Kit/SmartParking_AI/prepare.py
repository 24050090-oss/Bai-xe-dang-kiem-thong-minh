# -*- coding: utf-8 -*-
"""
Validate annotations, group by connected session/plate/SHA256/near-duplicate dHash,
export YOLO + OCR crops + data.yaml + train/val/test manifests + dataset_statistics.json.
Hỗ trợ --augment-train N (CHỈ tăng cường tập Training, KHÔNG tăng cường Val/Test).
Tương thích ngược với tests/test_prepare.py!
"""

import argparse
import csv
import hashlib
import json
import random
import re
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from augment import augment_training_sample
from plates import normalize, normalize_extended

CLASSES = ["car", "plate1", "plate2"]


def clean_row(v: str) -> str:
    return re.sub(r"[\s.\-]+", "", v.upper())


def _dhash64(im: Image.Image) -> Optional[int]:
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


def prepare(
    raw=Path("raw"),
    ann=Path("annotations"),
    out=Path("dataset"),
    augment_train: int = 0,
    seed: int = 42,
):
    raw, ann, out = Path(raw), Path(ann), Path(out)
    if out.exists():
        raise FileExistsError("dataset already exists; rename/archive before rebuilding")

    rows = []
    parents = {}
    dhash_anchors = []

    def find(x):
        parents.setdefault(x, x)
        if parents[x] != x:
            parents[x] = find(parents[x])
        return parents[x]

    def union(a, b):
        parents[find(b)] = find(a)

    for f in sorted(ann.rglob("*.json")):
        if f.name.endswith(".hint.json") or f.name.endswith(".seed.json"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        rel = Path(d["image"])
        if rel.is_absolute() or ".." in rel.parts or len(rel.parts) < 3 or rel.parts[0] != d["group"]:
            raise ValueError(f)
        src = raw / rel
        with Image.open(src) as im:
            w, h = im.size
            im.verify()
        with Image.open(src) as im:
            dh = _dhash64(im)

        g = "group:" + d["group"]
        find(g)
        union(g, "hash:" + hashlib.sha256(src.read_bytes()).hexdigest())
        # Gom các ảnh gần trùng dHash vào cùng một nhóm để chống rò rỉ
        if dh is not None:
            matched_anchor = None
            for prev_dh, prev_g in dhash_anchors:
                if (dh ^ prev_dh).bit_count() <= 4:
                    matched_anchor = prev_g
                    break
            if matched_anchor:
                union(g, matched_anchor)
            else:
                dhash_anchors.append((dh, g))

        for o in d["objects"]:
            x1, y1, x2, y2 = o["box"]
            if o["class"] not in CLASSES or not (0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h):
                raise ValueError(f"Invalid box/class: {f}")
            if o["class"].startswith("plate"):
                if not any(
                    c["class"] == "car"
                    and c["box"][0] <= x1
                    and c["box"][1] <= y1
                    and c["box"][2] >= x2
                    and c["box"][3] >= y2
                    for c in d["objects"]
                ):
                    raise ValueError(f"Plate needs enclosing car box: {f}")
                t = o.get("text", "")
                if t:
                    cleaned_full = clean_row(t.replace("/", ""))
                    ext = normalize_extended(t.replace("/", ""))
                    key = normalize(t.replace("/", "")) or ext.get("plate_key") or (cleaned_full if 4 <= len(cleaned_full) <= 10 and re.fullmatch(r"[A-Z0-9]+", cleaned_full) else None)
                    if (
                        not key
                        or (o["class"] == "plate2" and (t.count("/") != 1 or not all(clean_row(z) and re.fullmatch(r"[A-Z0-9]+", clean_row(z)) for z in t.split("/"))))
                        or (o["class"] == "plate1" and ("/" in t or not re.fullmatch(r"[A-Z0-9]+", cleaned_full)))
                    ):
                        raise ValueError(f"Invalid OCR text: {f}")
                    union(g, "plate:" + key)
        rows.append((g, src, d, w, h))

    if not rows:
        raise ValueError("No real annotated images")

    groups = {}
    for row in rows:
        groups.setdefault(find(row[0]), []).append(row)
    if len(groups) < 3:
        raise ValueError("Need >=3 independent groups (different vehicles/capture sessions). Collect more data.")

    keys = list(groups)
    random.Random(seed).shuffle(keys)

    # Phân bổ theo nhóm tỷ lệ 70/20/10 đồng đều cho CẢ nhóm có nhãn OCR và nhóm không có nhãn OCR
    targets = {"train": 0.70, "val": 0.20, "test": 0.10}
    buckets = {"train": [], "val": [], "test": []}

    def _has_ocr(k):
        return any(o["class"].startswith("plate") and o.get("text") for _, _, d, _, _ in groups[k] for o in d["objects"])

    def _distribute(sub_keys):
        if not sub_keys:
            return
        sub_total = max(1, sum(len(groups[x]) for x in sub_keys))
        sub_buckets = {"train": [], "val": [], "test": []}
        if len(sub_keys) >= 3:
            sub_buckets["val"].append(sub_keys[0])
            sub_buckets["test"].append(sub_keys[1])
            sub_buckets["train"].append(sub_keys[2])
            rest = sub_keys[3:]
        else:
            rest = sub_keys
        for gk in rest:
            best_sp = max(
                ("train", "val", "test"),
                key=lambda s: targets[s] - (sum(len(groups[x]) for x in sub_buckets[s]) / sub_total),
            )
            sub_buckets[best_sp].append(gk)
        for s in ("train", "val", "test"):
            buckets[s].extend(sub_buckets[s])

    _distribute([k for k in keys if _has_ocr(k)])
    _distribute([k for k in keys if not _has_ocr(k)])
    splits = buckets

    for split, ks in splits.items():
        part = [r for k in ks for r in groups[k]]
        if not any(o["class"].startswith("plate") and o.get("text") for _, _, d, _, _ in part for o in d["objects"]):
            raise ValueError(f"No readable plate in {split}; collect/review groups")

    out.mkdir(parents=True)
    stats = {}
    rng_aug = random.Random(seed)

    for split, ks in splits.items():
        for folder in ["images", "labels", "ocr"]:
            (out / folder / split).mkdir(parents=True)
        csvrows = []
        manifest = []
        real_count = 0
        aug_count = 0
        class_counts = {c: 0 for c in CLASSES}

        for k in ks:
            for g, src, d, w, h in groups[k]:
                name = hashlib.sha256(d["image"].encode()).hexdigest()[:20]
                dest = out / "images" / split / (name + ".jpg")
                im = Image.open(src).convert("RGB")
                im.save(dest, quality=95)
                labels = []
                objects = []
                for j, o in enumerate(d["objects"]):
                    x1, y1, x2, y2 = o["box"]
                    class_counts[o["class"]] += 1
                    labels.append(
                        f"{CLASSES.index(o['class'])} {(x1+x2)/2/w:.8f} {(y1+y2)/2/h:.8f} {(x2-x1)/w:.8f} {(y2-y1)/h:.8f}"
                    )
                    objects.append(o)
                    t = o.get("text", "")
                    if o["class"].startswith("plate") and t:
                        crop = im.crop((x1, y1, x2, y2))
                        rs = t.split("/")
                        for i, rt in enumerate(rs):
                            part = (
                                crop
                                if len(rs) == 1
                                else crop.crop((0, round(i * crop.height / 2), crop.width, round((i + 1) * crop.height / 2)))
                            )
                            cropfile = out / "ocr" / split / f"{name}_{j}_{i}.jpg"
                            part.save(cropfile, quality=95)
                            csvrows.append([cropfile.relative_to(out).as_posix(), clean_row(rt)])
                (out / "labels" / split / (name + ".txt")).write_text("\n".join(labels))
                manifest.append(
                    {
                        "image": dest.relative_to(out).as_posix(),
                        "camera": d["camera"],
                        "objects": objects,
                        "group": d["group"],
                        "is_augmented": False,
                    }
                )
                real_count += 1

                # Augmentation CHỈ thực hiện trên tập Training
                if split == "train" and augment_train > 0:
                    bgr = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
                    for a_idx in range(augment_train):
                        aug_bgr, aug_objs, aug_desc = augment_training_sample(bgr, d["objects"], rng_aug)
                        if not aug_objs:
                            continue
                        aug_name = f"{name}_aug{a_idx}"
                        aug_dest = out / "images" / split / f"{aug_name}.jpg"
                        ok_enc, buf = cv2.imencode(".jpg", aug_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
                        if not ok_enc:
                            continue
                        aug_dest.write_bytes(buf.tobytes())
                        ah, aw = aug_bgr.shape[:2]
                        aug_lbls = []
                        for o in aug_objs:
                            ax1, ay1, ax2, ay2 = o["box"]
                            aug_lbls.append(
                                f"{CLASSES.index(o['class'])} {(ax1+ax2)/2/aw:.8f} {(ay1+ay2)/2/ah:.8f} {(ax2-ax1)/aw:.8f} {(ay2-ay1)/ah:.8f}"
                            )
                        (out / "labels" / split / f"{aug_name}.txt").write_text("\n".join(aug_lbls))
                        manifest.append(
                            {
                                "image": aug_dest.relative_to(out).as_posix(),
                                "camera": d["camera"],
                                "objects": aug_objs,
                                "group": d["group"],
                                "is_augmented": True,
                                "augmentation": aug_desc,
                            }
                        )
                        aug_count += 1

        with (out / f"ocr_{split}.csv").open("w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            wr.writerow(["image", "text"])
            wr.writerows(csvrows)

        manifest_json = json.dumps(manifest, ensure_ascii=False, indent=2)
        (out / f"{split}.json").write_text(manifest_json, encoding="utf-8")
        (out / f"{split}_manifest.json").write_text(manifest_json, encoding="utf-8")
        stats[split] = {
            "images": real_count + aug_count,
            "real_images": real_count,
            "augmented_images": aug_count,
            "ocr_rows": len(csvrows),
            "independent_groups": len(ks),
            "class_counts": class_counts,
        }

    (out / "data.yaml").write_text(
        f'path: "{out.resolve().as_posix()}"\n'
        f"train: images/train\n"
        f"val: images/val\n"
        f"test: images/test\n"
        f"names:\n  0: car\n  1: plate1\n  2: plate2\n",
        encoding="utf-8",
    )
    stats_json = json.dumps(stats, ensure_ascii=False, indent=2)
    (out / "stats.json").write_text(stats_json, encoding="utf-8")
    (out / "dataset_statistics.json").write_text(stats_json, encoding="utf-8")
    print(stats_json)
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Prepare leak-free 70/20/10 YOLO + OCR dataset")
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--ann", default="annotations")
    ap.add_argument("--out", default="dataset")
    ap.add_argument("--augment-train", type=int, default=0)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    prepare(Path(args.raw), Path(args.ann), Path(args.out), augment_train=args.augment_train, seed=args.seed)
