# Tài liệu Cài đặt & Triển khai Hệ thống Bãi đỗ xe Đăng kiểm Thông minh (CK-HTTM)

## 1. Kiến trúc tổng thể

Hệ thống gồm 4 ô đỗ cố định (**P01, P02, P03** cho xe xăng/dầu; **P04** cho xe điện) và các module độc lập:

- `smart_parking/config.py`: Cấu hình 4 ô đỗ, ROI polygon, ngưỡng OCR/tracking/an toàn.
- `smart_parking/plate_normalizer.py`: Chuẩn hóa biển số ô tô Việt Nam (`^[0-9]{2}[A-Z][0-9]{5}$` và các quy tắc biển 4 số/ngoại giao/quân đội/chuyên dùng; từ chối xe máy 2 bánh) & đồng thuận đa khung hình.
- `smart_parking/db.py`: Cơ sở dữ liệu SQLite (`data/smart_parking.db`) với transaction `BEGIN IMMEDIATE` chống cấp trùng ô đỗ.
- `smart_parking/slot_manager.py` & `smart_parking/queue_manager.py`: Phân bổ ô (`P01→P02→P03` cho xăng/dầu, `P04` cho điện), quản lý hàng chờ FIFO theo nhóm và giữ chỗ `RESERVED` trước khi mở cổng.
- `smart_parking/tracker.py`: ByteTrack-style multi-object tracking + đánh giá 4 vùng ROI Polygon (ground-contact, overlap, dwell time, hysteresis).
- `smart_parking/vision.py`: Nhận diện YOLO ONNX (`models/bien_so.onnx`) + deskew/CLAHE + RapidOCR (PaddleOCR ONNX) cho 3 camera (`GATE_IN`, `GATE_OUT`, `PARKING_LOT`).
- `smart_parking/safety_esp32.py`: Giám sát cảm biến lửa, khói, CO, lỗi điện trạm sạc P04 và giao tiếp lệnh ESP32-S3 (`command_id`, TTL, ACK, chống thực thi trùng).
- `smart_parking/server.py` & `run_system.py`: Máy chủ REST API, xác thực RBAC (`smart_parking/auth.py`), Realtime SSE (`/api/realtime/stream`), MJPEG và phục vụ 2 ứng dụng frontend độc lập.
- `admin-web/`: **Smart Parking Admin Portal** (React + TypeScript + Tailwind CSS + Lucide Icons + Recharts), build tại `admin-web/dist`, phục vụ tại `/admin`.
- `user-web/`: **Smart Parking User Portal** (React + TypeScript + Tailwind CSS + Lucide Icons, Mobile-First), build tại `user-web/dist`, phục vụ tại `/user` và `/`.
- `docs/DESIGN_SYSTEM.md`: Đặc tả Design System & Component Library.
- `firmware/esp32_s3_parking/esp32_s3_parking.ino`: Firmware C++ cho ESP32-S3.

## 2. Yêu cầu phần mềm & Cài đặt

### Build Frontend (Admin Portal & User Portal)
```bash
cd admin-web && npm install && npm run build
cd ../user-web && npm install && npm run build
```

### Chạy hệ thống vận hành (Inference + Backend + 2 Web Portals)
```bash
pip install opencv-python numpy scipy shapely onnxruntime rapidocr-onnxruntime pyserial requests PyYAML
python run_system.py --host 127.0.0.1 --port 8080
```
Truy cập trình duyệt:
- **Smart Parking Admin Portal**: `http://localhost:8080/admin` (Tài khoản mặc định: `admin`, mật khẩu cấu hình qua biến môi trường `CKHTTM_ADMIN_PASS`, mặc định khởi tạo cục bộ `Admin@2026!`)
- **Smart Parking User Portal**: `http://localhost:8080/user` (Tài khoản mẫu: `0912345678`, mật khẩu qua `CKHTTM_USER_PASS`, mặc định `User@2026!`; hỗ trợ tự đăng ký tài khoản chủ xe mới)

*(Chế độ dev song song: chạy `npm run dev` trong `admin-web` cổng `5173` và `user-web` cổng `5174` với proxy `/api` tới `127.0.0.1:8080`. Công cụ thu thập dữ liệu vẫn chạy độc lập tại `http://localhost:8000` qua `python web_thu_thap.py`.)*

### Huấn luyện mô hình AI (YOLO & OCR)
```bash
cd train
pip install -r requirements_train.txt

# 1. Chia tập Train 70% / Val 20% / Test 10% không rò rỉ dữ liệu
python prepare_dataset_split.py --augment-train 2

# 2. Huấn luyện YOLO phát hiện phương tiện, biển số, trạng thái ô đỗ
python train_yolo.py --task bien_so --them ../datasets/bien_so_gia --base ../models/bien_so.pt --epochs 60
python train_yolo.py --task loai_xe --epochs 80
python train_yolo.py --task o_do --epochs 60

# 3. Chuẩn bị bộ tinh chỉnh PaddleOCR cho biển số Việt Nam
python train_ocr_finetune.py

# 4. Đánh giá thực nghiệm trên tập dữ liệu thật
python evaluate_models.py
```

## 3. Nạp Firmware ESP32-S3

1. Mở `firmware/esp32_s3_parking/platformio.ini` bằng PlatformIO (hoặc mở `.ino` bằng Arduino IDE với thư viện `ArduinoJson` và `LiquidCrystal_I2C`).
2. Cập nhật `WIFI_SSID`, `WIFI_PASS`, và `SERVER_BASE` (IP LAN của máy chủ Python, ví dụ `http://192.168.1.100:8080`).
3. Đấu nối phần cứng theo sơ đồ chân định nghĩa trong `esp32_s3_parking.ino` (Relay cổng vào GPIO4, cổng ra GPIO5, ngắt sạc P04 GPIO6, còi GPIO7, cảm biến lửa GPIO8, khói MQ-2 GPIO9, CO MQ-7 GPIO10, lỗi điện P04 GPIO11, nút thoát hiểm GPIO12, LCD I2C SDA=17 / SCL=18).
4. Luôn lắp cầu chì và mạch bảo vệ quá dòng phần cứng độc lập trên đường nguồn mô phỏng trạm sạc P04.

## 4. Chạy bộ kiểm thử tự động (30 tình huống)

```bash
python -m unittest tests/test_system.py -v
```
