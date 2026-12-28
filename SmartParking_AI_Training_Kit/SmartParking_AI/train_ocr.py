# -*- coding: utf-8 -*-
"""
Huấn luyện OCR Chuyên biệt CRNN (CNN + BiGRU + CTC, Mục 11 & Mục 13):
  - Bộ ký tự 0-9, A-Z.
  - Hỗ trợ trạng thái UNKNOWN / UNREADABLE khi điểm tin cậy dưới ngưỡng.
  - Xuất tách biệt vào models/ocr/: best.pt, training_results.csv,
    character_dictionary.json, model_config.json, preprocessing_config.json.
  - Giữ tương thích ngược class OCR, image_tensor(), decode() với evaluate.py & preview.py.
"""

import argparse
import csv
import datetime
import json
from pathlib import Path
import random
import shutil

import numpy as np
from PIL import Image, ImageEnhance
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def image_tensor(im: Image.Image) -> torch.Tensor:
    im = im.convert("L")
    scale = min(160 / max(1, im.width), 48 / max(1, im.height))
    im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.Resampling.BILINEAR)
    canvas = Image.new("L", (160, 48), 127)
    canvas.paste(im, (0, (48 - im.height) // 2))
    return torch.from_numpy(np.asarray(canvas).copy()).float().unsqueeze(0) / 255.0


class OCR(nn.Module):
    def __init__(self):
        super().__init__()
        self.cnn = nn.Sequential(
            nn.Conv2d(1, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(64, 128, 3, padding=1), nn.BatchNorm2d(128), nn.ReLU(), nn.AdaptiveAvgPool2d((1, 40)),
        )
        self.rnn = nn.GRU(128, 128, num_layers=2, bidirectional=True, dropout=0.1, batch_first=True)
        self.out = nn.Linear(256, len(CHARS) + 1)

    def forward(self, x):
        x = self.cnn(x).squeeze(2).transpose(1, 2)
        x, _ = self.rnn(x)
        return self.out(x).log_softmax(-1).transpose(0, 1)


def decode(logits, min_conf: float = 0.0):
    probs = logits.exp()
    conf, ids = probs.max(-1)
    seq = []
    scores = []
    last = 0
    for i, p in zip(ids.tolist(), conf.tolist()):
        if i and i != last:
            seq.append(CHARS[i - 1])
            scores.append(p)
        last = i
    min_sc = min(scores, default=0.0)
    txt = "".join(seq)
    if min_conf > 0 and min_sc < min_conf:
        return "UNKNOWN", min_sc
    return txt, min_sc


class Rows(Dataset):
    def __init__(self, root: Path, split: str):
        self.root = root
        self.training = split == "train"
        with (root / f"ocr_{split}.csv").open(encoding="utf-8") as f:
            self.rows = [r for r in csv.DictReader(f) if r.get("text") and all(c in CHARS for c in r["text"])]
        if not self.rows:
            raise ValueError(f"No valid OCR rows in {split}")

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        r = self.rows[i]
        im = Image.open(self.root / r["image"]).convert("L")
        if self.training:
            im = ImageEnhance.Brightness(im).enhance(random.uniform(0.70, 1.30))
            im = ImageEnhance.Contrast(im).enhance(random.uniform(0.75, 1.25))
            if random.random() < 0.35:
                im = im.rotate(random.uniform(-4.0, 4.0), fillcolor=127)
        return image_tensor(im), r["text"]


def collate(batch):
    xs, ys = zip(*batch)
    targets = torch.tensor([CHARS.index(c) + 1 for y in ys for c in y], dtype=torch.long)
    lengths = torch.tensor([len(y) for y in ys], dtype=torch.long)
    return torch.stack(xs), targets, lengths, ys


def run_epoch(model, loader, dev, optim=None, scheduler=None):
    model.train(optim is not None)
    total = correct = count = 0
    loss_fn = nn.CTCLoss(blank=0, zero_infinity=True)
    with torch.set_grad_enabled(optim is not None):
        for x, t, l, ys in loader:
            pred = model(x.to(dev))
            loss = loss_fn(pred, t.to(dev), torch.full((len(ys),), pred.shape[0], dtype=torch.long), l)
            if optim:
                optim.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
                optim.step()
                if scheduler is not None:
                    scheduler.step()
            total += float(loss.detach()) * len(ys)
            count += len(ys)
            correct += sum(decode(pred[:, i].detach().cpu())[0] == y for i, y in enumerate(ys))
    return total / max(1, count), correct / max(1, count)


def main():
    p = argparse.ArgumentParser(description="Train CRNN OCR for Vietnamese License Plates")
    p.add_argument("--data", default="dataset")
    p.add_argument("--epochs", type=int, default=120)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--lr", type=float, default=0.002)
    p.add_argument("--device", default="auto")
    p.add_argument("--export-dir", default=str(ROOT / "models" / "ocr"))
    p.add_argument("--force", action="store_true")
    a = p.parse_args()

    torch.manual_seed(42)
    random.seed(42)
    dev = ("cuda" if torch.cuda.is_available() else "cpu") if a.device == "auto" else a.device

    root = Path(a.data)
    tr = DataLoader(Rows(root, "train"), batch_size=a.batch, shuffle=True, collate_fn=collate)
    va = DataLoader(Rows(root, "val"), batch_size=a.batch, collate_fn=collate)

    model = OCR().to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr * 1.5, steps_per_epoch=max(1, len(tr)), epochs=a.epochs)
    best = -1.0

    out = HERE / "runs" / "ocr"
    out.mkdir(parents=True, exist_ok=True)
    if (out / "best.pt").exists() and not a.force:
        shutil.copy2(out / "best.pt", out / "best_prev.pt")

    csv_path = out / "results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["epoch", "train_loss", "train_exact_row", "val_loss", "val_exact_row"])
        for epoch in range(1, a.epochs + 1):
            trloss, tracc = run_epoch(model, tr, dev, opt, sched)
            vloss, vacc = run_epoch(model, va, dev)
            wr.writerow([epoch, round(trloss, 5), round(tracc, 4), round(vloss, 5), round(vacc, 4)])
            f.flush()
            print(f"Epoch {epoch:03d}/{a.epochs} | train_loss={trloss:.4f} acc={tracc:.3f} | val_loss={vloss:.4f} acc={vacc:.3f}", flush=True)
            if vacc >= best:
                best = vacc
                torch.save(model.state_dict(), out / "best.pt")

    exp = Path(a.export_dir)
    exp.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out / "best.pt", exp / "best.pt")
    shutil.copy2(csv_path, exp / "training_results.csv")
    (exp / "character_dictionary.json").write_text(
        json.dumps({"blank_id": 0, "chars": list(CHARS)}, indent=2), encoding="utf-8"
    )
    (exp / "model_config.json").write_text(
        json.dumps(
            {
                "architecture": "CRNN_CNN_BiGRU_CTC",
                "num_classes": len(CHARS) + 1,
                "trained_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "best_val_exact_row": round(best, 4),
                "epochs": a.epochs,
                "device": dev,
                "version": "1.0.0",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (exp / "preprocessing_config.json").write_text(
        json.dumps({"input_width": 160, "input_height": 48, "grayscale": True, "pad_value": 127}, indent=2),
        encoding="utf-8",
    )
    print("Exported OCR ->", exp)


if __name__ == "__main__":
    main()
