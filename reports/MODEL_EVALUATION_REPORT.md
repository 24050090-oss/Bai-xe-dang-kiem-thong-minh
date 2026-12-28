# Báo cáo Đánh giá Mô hình AI — Hệ thống Bãi đỗ xe Đăng kiểm Thông minh (CK-HTTM)

> Báo cáo này chỉ ghi nhận các số liệu đo đạc thực nghiệm từ `python train/evaluate_models.py` trên dữ liệu hiện có trong `datasets/` và `models/`. Mục tiêu chất lượng ở Mục 18 được ghi tách biệt rõ ràng với kết quả đo được hiện tại.

## 1. Mục tiêu chất lượng (Target — Mục 18)

| Chỉ số | Mục tiêu kiểm thử |
|---|---|
| Precision phát hiện biển số | ≥ 95.0% |
| Recall phát hiện biển số | ≥ 95.0% |
| OCR đúng toàn bộ biển số (tiêu chuẩn) | ≥ 98.0% |
| Độ chính xác trạng thái ô đỗ | ≥ 98.0% |
| Thời gian phản hồi nhận diện + CSDL | < 2000 ms |

## 2. Kết quả đo đạc thực nghiệm hiện tại (`train/evaluate_models.py`)

### 2.1. Phát hiện khung biển số (`models/bien_so.onnx`)
Chạy đánh giá trên **80 ảnh thật** trong `datasets/bien_so/images` so với nhãn ground-truth `datasets/bien_so/labels` (ngưỡng `IoU >= 0.50`, `conf >= 0.35`, CPU `onnxruntime 1.31.1`):

- **True Positives (TP)**: `80`
- **False Positives (FP)**: `26`
- **False Negatives (FN)**: `25`
- **Precision đo được**: **75.47%** (`0.7547`)
- **Recall đo được**: **76.19%** (`0.7619`)
- **Độ trễ trung bình mỗi khung hình**: **144.83 ms**

### 2.2. Pipeline End-to-End YOLO + Deskew/CLAHE + RapidOCR (`datasets/bien_so/plate_texts.csv`)
Chạy trên **14 mẫu** có nhãn text trong `datasets/bien_so/plate_texts.csv`:

- **Số mẫu khớp chính xác toàn chuỗi (sau loại bỏ dấu/khoảng trắng)**: `8 / 14` (**57.14%**)
- **Độ trễ toàn pipeline (YOLO + OCR + chuẩn hóa)**: **1050.91 ms** (đạt ngưỡng `< 2000 ms`)
- **Phân tích nguyên nhân sai lệch trên 6 mẫu chưa khớp**:
  - 4/6 mẫu (`103206`, `103226`, `103248`, `103302`) có ground-truth trong CSV chỉ ghi một phần `"60A4"`, trong khi AI đọc được đầy đủ `"60A429969"` trên 3 mẫu trong số đó.
  - 1/6 mẫu (`103211`) gặp lỗi nhầm ký tự `"A"` thành `"4"` (`604429969`).
  - 1/6 mẫu (`103023`) không trích xuất được chuỗi OCR.

### 2.3. Trạng thái các mô hình bổ sung (`loai_xe`, `nhien_lieu`, `o_do`)
- Trong `models/` hiện mới có `bien_so.onnx`, `bien_so.pt`, và `xe_best_buoi6.pt`.
- Dữ liệu hiện có: `loai_xe` (14 ảnh), `nhien_lieu` (14 ảnh), `o_do` (3 ảnh). Vì chưa đủ dữ liệu huấn luyện (tối thiểu >= 20 ảnh/task trong `train_yolo.py`) và chưa xuất `.onnx` cho `car`/`o_do`, hệ thống hiện sử dụng kết hợp `bien_so.onnx` + `SlotOccupancyEvaluator` trên 4 Polygon ROI (`configs/parking_slots.json`) và xác minh loại nhiên liệu từ hồ sơ đăng ký đã xác minh trong SQLite (đúng theo nguyên tắc Mục 8).

## 3. Khoảng cách so với mục tiêu & Kế hoạch cải thiện

1. **Tăng dữ liệu ảnh ô tô 4 bánh thực tế (1 dòng & 2 dòng)**: Thu thập thêm ảnh qua `web_thu_thap.py` (cổng `8000`) cho đủ tập ô tô 4 bánh, ô đỗ P01–P04 dưới nhiều góc nghiêng, ánh sáng yếu/chói, và gán nhãn đầy đủ `plate_texts.csv`.
2. **Huấn luyện lại theo phân tách không rò rỉ 70/20/10**: Chạy `train/prepare_dataset_split.py` và `train/train_yolo.py` trên máy có PyTorch/Ultralytics (GPU RTX 3050 hiện có trên máy sau khi cài `requirements_train.txt`).
3. **Tinh chỉnh mô hình OCR chuyên biệt**: Chạy `train/train_ocr_finetune.py` để tạo từ điển biển số Việt Nam (`0-9`, `A-Z`, `-`, `.`) và fine-tune PaddleOCR recognition nhằm giảm nhầm lẫn `A/4`, `O/0`, `B/8`, `S/5` hướng tới mục tiêu `>= 98%`.
