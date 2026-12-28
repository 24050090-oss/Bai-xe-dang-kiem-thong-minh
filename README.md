# CK-HTTM — Hệ thống Thu thập Dữ liệu & Train AI

Thư mục được tinh gọn tối đa (chỉ giữ phần thu thập dữ liệu localhost và bộ train AI cho 4 mô hình):

1. `o_do` — Nhận diện khung ô đỗ (`o_trong`, `co_xe`)
2. `bien_so` — Nhận diện khung biển số + OCR đọc chữ hiển thị trực tiếp lên khung
3. `loai_xe` — Phân loại xe (`xe_4_cho`, `xe_7_cho`, `xe_tai`)
4. `nhien_lieu` — Phân loại nhiên liệu (`xe_xang`, `xe_dau`, `xe_dien`)

## 1. Chạy Web Localhost thu thập dữ liệu (Webcam rời)

Bấm đúp **`start_thu_thap.bat`** hoặc chạy:

```bash
python web_thu_thap.py
# Hoặc chỉ định cổng camera / port:
python web_thu_thap.py --cam 1 --port 8000
```

Mở trình duyệt tại `http://localhost:8000`:
- **Tab 1 (Bãi xe & Khung ô đỗ)**: Bật *Chấm 4 điểm vẽ ô* để click 4 góc tạo thành 1 ô đỗ (điểm thứ 5 tự bắt đầu ô mới, `Ctrl+Z` lùi lại 1 điểm). Tắt chế độ vẽ để click vào ô đổi `Ô trống` ↔ `Có xe` rồi nhấn `Space` chụp và lưu nhãn toàn bộ ô.
- **Tab 2 (Biển số & Loại xe)**: Kéo khoanh khung hoặc bật *Tự nhận diện biển (Live OCR)* — số biển đọc được hiển thị trực tiếp trên khung nhận diện và lưu kèm vào `plate_texts.csv`, đồng thời chọn Loại xe (`xe_4_cho` / `xe_7_cho` / `xe_tai`) và Nhiên liệu (`xe_xang` / `xe_dau` / `xe_dien`) trên cùng 1 ảnh.
- **Tab 3 (Kho ảnh & Gán nhãn nhanh)**: Duyệt lại ảnh, lọc ảnh chưa nhãn, kéo sửa khung YOLO (`Enter` lưu, `←/→` chuyển ảnh, `Del` xóa, phím `1-9` đổi lớp).

## 2. Train AI sau khi thu thập dữ liệu

```bash
cd train
pip install -r requirements_train.txt

# Kiểm tra số lượng ảnh & khung hiện có ở cả 4 dataset
python train_yolo.py --chi-kiem-tra

# Train từng mô hình -> tự xuất ra models/<task>.pt và models/<task>.onnx
python train_yolo.py --task o_do --epochs 60
python train_yolo.py --task loai_xe --epochs 80
python train_yolo.py --task nhien_lieu --epochs 80
python train_yolo.py --task bien_so --epochs 60
```
