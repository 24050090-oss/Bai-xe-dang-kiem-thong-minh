# -*- coding: utf-8 -*-
"""
Sinh bộ ảnh biển số giả theo đúng thuật toán của mentor (buổi 6):
  - Lấy 100 ảnh biển mẫu (bien_so_mau/) dán lên nền camera thật hoặc nền vân gỗ/mảng màu
  - Co giãn, nghiêng phối cảnh, xoay ±12°, thêm "thân xe" màu ngẫu nhiên quanh biển (60%)
  - Đổi độ sáng, làm mờ, nhiễu Gaussian, nén JPEG giống webcam, kèm ~12% mẫu âm không có biển
  - Xuất vào ../datasets/bien_so_gia/
"""

import argparse
import glob
import os
import random

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAU = os.path.join(HERE, "bien_so_mau")
OUT = os.path.join(ROOT, "datasets", "bien_so_gia")
IMG_EXT = (".jpg", ".jpeg", ".png", ".bmp")


def doc_nen(them):
    """Gom ảnh nền thật từ dữ liệu đã chụp và thư mục --nen (tối đa 400 ảnh)."""
    files = []
    for sub in ("o_do", "loai_xe", "bien_so"):
        for ext in ("*.jpg", "*.jpeg", "*.png"):
            files += glob.glob(os.path.join(ROOT, "datasets", sub, "images", ext))
    for d in them:
        files += [f for f in glob.glob(os.path.join(d, "**", "*"), recursive=True) if f.lower().endswith(IMG_EXT)]
    nen = []
    for f in files[:400]:
        im = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
        if im is not None and min(im.shape[:2]) >= 100:
            nen.append(im)
    return nen


def nen_ngau_nhien(w, h):
    """Nền tự vẽ của mentor: vân gỗ / mảng màu / nhiễu khi chưa đủ ảnh nền."""
    if random.random() < 0.4:
        base = np.array([random.randint(60, 140), random.randint(110, 180), random.randint(160, 230)], np.float32)
        y = np.arange(h, dtype=np.float32)[:, None]
        x = np.arange(w, dtype=np.float32)[None, :]
        v = np.sin((x * random.uniform(0.01, 0.05) + np.sin(y * 0.02) * 6)) * 18
        return np.clip(base[None, None, :] + v[..., None] + np.random.randn(h, w, 1) * 6, 0, 255).astype(np.uint8)
    img = np.full((h, w, 3), [random.randint(0, 255) for _ in range(3)], np.uint8)
    for _ in range(random.randint(5, 25)):
        c = tuple(random.randint(0, 255) for _ in range(3))
        x, y = random.randint(-50, w), random.randint(-50, h)
        if random.random() < 0.5:
            cv2.rectangle(img, (x, y), (x + random.randint(10, 300), y + random.randint(10, 200)), c, -1)
        else:
            cv2.circle(img, (x, y), random.randint(5, 80), c, -1)
    return cv2.GaussianBlur(img, (0, 0), random.uniform(0.5, 3))


def cat_nen(nen, w, h):
    """Lấy 1 ảnh nền w x h từ ảnh thật (80%) hoặc tự vẽ."""
    if nen and random.random() < 0.8:
        im = random.choice(nen)
        H, W = im.shape[:2]
        k = random.uniform(max(w / W, h / H), max(w / W, h / H) * 2.5)
        im = cv2.resize(im, (max(w, int(W * k)), max(h, int(H * k))))
        H, W = im.shape[:2]
        x, y = random.randint(0, W - w), random.randint(0, H - h)
        im = im[y:y + h, x:x + w].copy()
        if random.random() < 0.5:
            im = cv2.flip(im, 1)
        return im
    return nen_ngau_nhien(w, h)


def bien_bien_dang(bien, rong):
    """Biến dạng phối cảnh và xoay biển mẫu thành ảnh BGRA."""
    h0, w0 = bien.shape[:2]
    cao = int(rong * h0 / w0 * random.uniform(0.85, 1.15))
    b = cv2.resize(bien, (rong, cao), interpolation=cv2.INTER_AREA)
    b = cv2.cvtColor(b, cv2.COLOR_BGR2BGRA)
    j = 0.12
    src = np.float32([[0, 0], [rong, 0], [rong, cao], [0, cao]])
    dst = src + np.float32([[random.uniform(-j, j) * rong, random.uniform(-j, j) * cao] for _ in range(4)])
    M = cv2.getRotationMatrix2D((rong / 2, cao / 2), random.uniform(-12, 12), 1.0)
    dst = cv2.transform(dst[None], M)[0]
    dst -= dst.min(0)
    W, H = int(dst[:, 0].max()) + 2, int(dst[:, 1].max()) + 2
    P = cv2.getPerspectiveTransform(src, dst.astype(np.float32))
    return cv2.warpPerspective(b, P, (W, H), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0, 0))


def dan(img, rgba, x, y):
    """Dán ảnh biển BGRA lên nền theo alpha channel."""
    h, w = rgba.shape[:2]
    a = rgba[:, :, 3:4].astype(np.float32) / 255.0
    roi = img[y:y + h, x:x + w].astype(np.float32)
    img[y:y + h, x:x + w] = (rgba[:, :, :3] * a + roi * (1 - a)).astype(np.uint8)


def tao_1_anh(mau, nen, w, h):
    """Sinh 1 ảnh giả (0-3 biển, thân xe màu quanh biển, 12% mẫu âm, nhiễu + mờ + JPEG)."""
    img = cat_nen(nen, w, h)
    nhan, da_dat = [], []
    so_bien = 0 if random.random() < 0.12 else random.choice([1, 1, 1, 2, 2, 3])
    for _ in range(so_bien):
        rong = max(28, min(int(random.uniform(0.05, 0.32) * w), 260))
        b = bien_bien_dang(random.choice(mau), rong)
        bh, bw = b.shape[:2]
        if bw >= w - 4 or bh >= h - 4:
            continue
        for _ in range(20):
            x, y = random.randint(2, w - bw - 2), random.randint(2, h - bh - 2)
            if all(x + bw < a or a + c < x or y + bh < bb or bb + d < y for a, bb, c, d in da_dat):
                break
        else:
            continue
        if random.random() < 0.6:
            mx, my = int(bw * random.uniform(0.2, 0.8)), int(bh * random.uniform(0.3, 1.5))
            mau_xe = tuple(int(v) for v in random.choice([
                (0, 200, 255), (0, 0, 220), (220, 60, 0), (30, 30, 30),
                (240, 240, 240), (0, 160, 0), (180, 180, 180)
            ]))
            r1 = (max(0, x - mx), max(0, y - my), min(w - 1, x + bw + mx), min(h - 1, y + bh + my))
            if all(r1[2] < a or a + c < r1[0] or r1[3] < bb or bb + d < r1[1] for a, bb, c, d in da_dat):
                cv2.rectangle(img, r1[:2], r1[2:], mau_xe, -1)
        dan(img, b, x, y)
        da_dat.append((x, y, bw, bh))
        ys, xs = np.where(b[:, :, 3] > 40)
        x1, y1, x2, y2 = x + xs.min(), y + ys.min(), x + xs.max(), y + ys.max()
        nhan.append(f"0 {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}")

    img = cv2.convertScaleAbs(img, alpha=random.uniform(0.6, 1.3), beta=random.uniform(-40, 40))
    if random.random() < 0.6:
        img = cv2.GaussianBlur(img, (0, 0), random.uniform(0.3, 1.4))
    if random.random() < 0.5:
        img = np.clip(img + np.random.randn(*img.shape) * random.uniform(2, 10), 0, 255).astype(np.uint8)
    _, j = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, random.randint(45, 95)])
    return cv2.imdecode(j, cv2.IMREAD_COLOR), nhan


def main():
    """Tạo bộ ảnh biển giả vào ../datasets/bien_so_gia."""
    ap = argparse.ArgumentParser(description="Tao anh bien so gia cho CK-HTTM")
    ap.add_argument("--so-anh", type=int, default=800)
    ap.add_argument("--nen", action="append", default=[])
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    mau = [cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
           for f in sorted(glob.glob(os.path.join(MAU, "*.png")) + glob.glob(os.path.join(MAU, "*.jpg")))]
    mau = [m for m in mau if m is not None]
    if not mau:
        print("Khong co anh mau trong", MAU)
        return

    nen = doc_nen(args.nen)
    print(f"Bien mau: {len(mau)} | anh nen camera: {len(nen)}")
    for d in ("images", "labels"):
        os.makedirs(os.path.join(OUT, d), exist_ok=True)
    co_ban = [(640, 480), (832, 480), (1024, 320), (960, 360), (640, 640)]
    tong = 0
    for k in range(args.so_anh):
        w, h = random.choice(co_ban)
        img, nhan = tao_1_anh(mau, nen, w, h)
        ok, buf = cv2.imencode(".jpg", img)
        if ok:
            buf.tofile(os.path.join(OUT, "images", f"gia_{k:05d}.jpg"))
        with open(os.path.join(OUT, "labels", f"gia_{k:05d}.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(nhan))
        tong += len(nhan)
    print(f"XONG: {args.so_anh} anh, {tong} khung bien -> {OUT}")
    print("Tiep: python train_yolo.py --task bien_so --them ../datasets/bien_so_gia --base ../models/bien_so.pt")


if __name__ == "__main__":
    main()
