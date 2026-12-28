# -*- coding: utf-8 -*-
"""
Module Data Augmentation chuyên biệt cho tập Training (Mục 8):
  - Chỉ áp dụng trên tập Training (tuyệt đối KHÔNG dùng trên Validation / Testing).
  - Hỗ trợ: Brightness, Contrast, Exposure, Gaussian Noise, Motion Blur, Gaussian Blur,
    Perspective nhẹ, Rotation nhẹ (±7°), Scale, Translation, Shadow, Light Reflection,
    Partial Occlusion (lệch vùng chữ), JPEG Compression, Low-res Simulation.
  - Không lật ngang / lật dọc biển số (fliplr=0, flipud=0).
  - Cập nhật lại bounding box chính xác cho phép biến đổi hình học (scale/translate/rotate/perspective).
"""

import random
from typing import List, Tuple

import cv2
import numpy as np


def _clip_boxes(boxes: List[dict], w: int, h: int) -> List[dict]:
    out = []
    for b in boxes:
        x1, y1, x2, y2 = b["box"]
        nx1 = max(0, min(w - 1, int(round(x1))))
        ny1 = max(0, min(h - 1, int(round(y1))))
        nx2 = max(0, min(w, int(round(x2))))
        ny2 = max(0, min(h, int(round(y2))))
        if nx2 - nx1 >= 6 and ny2 - ny1 >= 6:
            out.append({**b, "box": [nx1, ny1, nx2, ny2]})
    return out


def _transform_boxes(boxes: List[dict], M: np.ndarray, w: int, h: int) -> List[dict]:
    out = []
    for b in boxes:
        x1, y1, x2, y2 = b["box"]
        pts = np.float32([[x1, y1], [x2, y1], [x2, y2], [x1, y2]])
        if M.shape == (2, 3):
            tpts = cv2.transform(pts[None], M)[0]
        else:
            tpts = cv2.perspectiveTransform(pts[None], M)[0]
        nx1, ny1 = float(tpts[:, 0].min()), float(tpts[:, 1].min())
        nx2, ny2 = float(tpts[:, 0].max()), float(tpts[:, 1].max())
        nx1c, ny1c = max(0.0, min(float(w - 1), nx1)), max(0.0, min(float(h - 1), ny1))
        nx2c, ny2c = max(0.0, min(float(w), nx2)), max(0.0, min(float(h), ny2))
        if nx2c - nx1c >= 6 and ny2c - ny1c >= 6:
            out.append({**b, "box": [int(round(nx1c)), int(round(ny1c)), int(round(nx2c)), int(round(ny2c))]})
    return out


def augment_training_sample(
    img: np.ndarray,
    objects: List[dict],
    rng: random.Random,
    preset: int = -1,
) -> Tuple[np.ndarray, List[dict], str]:
    """Tạo một biến thể tăng cường hợp lệ (không lật, không biến dạng hỏng ký tự)."""
    h, w = img.shape[:2]
    out = img.copy()
    objs = [dict(o, box=list(o["box"])) for o in objects]
    mode = preset if preset >= 0 else rng.randint(0, 5)
    applied = []

    if mode in (0, 5):
        # Brightness / Contrast / Exposure + Shadow giả lập ban đêm/râm
        alpha = rng.uniform(0.65, 1.35)
        beta = rng.uniform(-35, 30)
        out = cv2.convertScaleAbs(out, alpha=alpha, beta=beta)
        if rng.random() < 0.5:
            sx1 = rng.randint(0, w // 2)
            sx2 = rng.randint(sx1 + w // 6, w)
            overlay = out.copy()
            cv2.rectangle(overlay, (sx1, 0), (sx2, h), (15, 18, 25), -1)
            out = cv2.addWeighted(overlay, 0.25, out, 0.75, 0)
        applied.append("brightness_contrast_shadow")

    if mode in (1, 5):
        # Light Reflection + Gaussian Noise
        cx, cy = rng.randint(w // 5, 4 * w // 5), rng.randint(h // 5, 4 * h // 5)
        overlay = out.copy()
        cv2.circle(overlay, (cx, cy), max(18, min(w, h) // 7), (255, 255, 255), -1)
        out = cv2.addWeighted(overlay, 0.25, out, 0.75, 0)
        noise = np.random.default_rng(rng.randint(0, 99999)).normal(0, rng.uniform(2.0, 7.5), out.shape)
        out = np.clip(out.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        applied.append("reflection_gaussian_noise")

    if mode == 2:
        # Motion Blur + Gaussian Blur nhẹ
        k = rng.choice([3, 5])
        kernel = np.zeros((k, k), dtype=np.float32)
        kernel[k // 2, :] = 1.0 / k
        out = cv2.filter2D(out, -1, kernel)
        out = cv2.GaussianBlur(out, (3, 3), 0.7)
        applied.append("motion_gaussian_blur")

    if mode == 3:
        # Rotation nhẹ (±6°), Scale & Translation (bảo toàn box)
        ang = rng.uniform(-6.0, 6.0)
        sc = rng.uniform(0.90, 1.08)
        M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), ang, sc)
        M[0, 2] += rng.uniform(-0.04 * w, 0.04 * w)
        M[1, 2] += rng.uniform(-0.04 * h, 0.04 * h)
        out = cv2.warpAffine(out, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
        objs = _transform_boxes(objs, M, w, h)
        applied.append("rotate_scale_translate")

    if mode == 4:
        # Perspective nhẹ + Partial Occlusion ngoài vùng chữ + Low-res + JPEG compression
        dx, dy = 0.03 * w, 0.03 * h
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = np.float32([
            [rng.uniform(0, dx), rng.uniform(0, dy)],
            [w - rng.uniform(0, dx), rng.uniform(0, dy)],
            [w - rng.uniform(0, dx), h - rng.uniform(0, dy)],
            [rng.uniform(0, dx), h - rng.uniform(0, dy)],
        ])
        P = cv2.getPerspectiveTransform(src, dst)
        out = cv2.warpPerspective(out, P, (w, h), borderMode=cv2.BORDER_REPLICATE)
        objs = _transform_boxes(objs, P, w, h)
        # Low-res simulation
        small = cv2.resize(out, (max(160, w // 2), max(120, h // 2)), interpolation=cv2.INTER_AREA)
        out = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
        # Partial occlusion nhẹ ở mép ảnh (không đè hỏng ký tự biển số)
        cv2.rectangle(out, (0, 0), (max(20, w // 14), max(20, h // 10)), (30, 32, 36), -1)
        applied.append("perspective_lowres_occlusion")

    # JPEG compression
    ok, buf = cv2.imencode(".jpg", out, [int(cv2.IMWRITE_JPEG_QUALITY), rng.randint(58, 92)])
    if ok:
        out = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    objs = _clip_boxes(objs, w, h)
    return out, objs, "+".join(applied) or "jpeg"
