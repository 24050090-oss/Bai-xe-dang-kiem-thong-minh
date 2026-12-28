# Smart Parking AI — Training Kit
Bộ công cụ huấn luyện đồ án nhận diện ô tô và biển số Việt Nam. Chưa chứa ảnh thật, weights đã huấn luyện hoặc số liệu đánh giá. Cần người dùng cung cấp ảnh/video được phép sử dụng hoặc tải dataset được cấp phép. Chỉ xử lý dạng biển dân sự phổ biến 2 số + 1 chữ + 5 số; dạng khác cần bổ sung bộ quy tắc và nhãn. Các ảnh fixture trong kiểm thử chỉ nhằm xác minh chuyển đổi file, không phải ảnh training.
 
## 1. Chuẩn bị trên Windows
Cài Python 3.11 hoặc 3.12 (có Tkinter) và giải nén ZIP. Mở CMD trong thư mục SmartParking_AI.
```bat
py -3.11 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```
Nếu có GPU NVIDIA, cài PyTorch CUDA theo hướng dẫn https://pytorch.org/get-started/locally/ tương ứng driver; kiểm tra lại CUDA. Không bắt buộc GPU nhưng CPU train rất chậm. Có thể đưa project và dữ liệu được phép lên Google Colab GPU. Kiểm tra điều kiện sử dụng Ultralytics và dữ liệu trước khi triển khai ngoài mục đích đồ án.

## 2. Nguồn ảnh thật
- VNLP: https://github.com/fict-labs/VNLP (khoảng 37.300 ảnh, nghiên cứu phi thương mại, xin phép phamtheanh@hdu.edu.vn).
- Vietnamese License Plate YOLO: https://github.com/franceto/Dataset-Vietnamese-License-Plate (728 ảnh gốc, cả ô tô lẫn xe máy, kiểm tra giấy phép nguồn ảnh).
- Ảnh tự chụp từ 3 camera với sự đồng ý cần thiết. Không công khai ảnh biển số/chủ xe của người khác khi không có quyền. Dữ liệu public không được tích hợp tự động vì cấu trúc nhãn và quyền sử dụng phụ thuộc nguồn. Sau khi tải hợp lệ, nhập ảnh vào raw và gán lại hoặc chuyển nhãn đúng schema. Chỉ dùng ảnh toàn cảnh có ô tô để huấn luyện detector này, không dùng crop biển số như ảnh toàn cảnh.

Mỗi lần quay: đặt tên phiên riêng, nhưng các xe giống nhau qua nhiều phiên sẽ được nhóm lại khi chia dataset. Camera entry, parking, exit. Quay rõ biển số một dòng/hai dòng, góc lệch, xe tiến/lùi, ban ngày/tối, 1–4 xe cùng khung, ô trống và xe máy làm mẫu âm (không khoanh xe máy). Tránh dùng nhiều ảnh gần như giống hệt nhau. Cần thêm nhiều xe khác nhau để đủ ba nhóm độc lập; nếu bốn xe xuất hiện chung ở mọi video, tất cả có thể vào một nhóm, khi đó công cụ dừng thay vì tạo rò rỉ dữ liệu.
 
```bat
python extract.py video_vao.mp4 --session session01 --camera entry --every 1
python extract.py video_bai.mp4 --session session01 --camera parking --every 1
python extract.py video_ra.mp4 --session session01 --camera exit --every 1
```
Lặp lại với các phiên/xe độc lập; hoặc đặt JPG trực tiếp vào raw/session01/entry/...

## 3. Gán nhãn trên màn hình
```bat
python annotate.py
```
- car: khoanh toàn bộ ô tô 4 bánh, kể cả xe có biển số không nhìn thấy.
- plate1: khoanh sát biển số hàng ngang.
- plate2: khoanh sát biển số hai dòng, nhập hai dòng ngăn bằng dấu /, ví dụ 93A/123.45.
- Không đoán ký tự, để trống OCR nếu mờ/che khuất hoặc ngoài phạm vi định dạng. Vẫn gán bounding box nếu nhìn thấy biển ô tô.
- Tất cả biển số phải có một khung car bao ngoài; nếu có bốn xe phải khoanh đủ bốn xe và từng biển nhìn thấy.
- Save/Next lưu nhãn cho ảnh. Chỉ chuyển ảnh khi đã kiểm tra toàn bộ đối tượng. Ảnh không có ô tô là mẫu âm hợp lệ nếu đã xác nhận. Undo xóa đối tượng cuối.
- Không gán nhãn xe máy hoặc biển số xe máy. Không trộn xe tải/khách nếu phạm vi đồ án chỉ xe con 4 bánh.
- Nhãn từng ảnh lưu ở annotations/ tương ứng đường dẫn raw/. Kiểm tra thủ công tất cả nhãn trước train.

## 4. Tạo dataset
```bat
python prepare.py
```
Xuất dataset/images, labels (YOLO), ocr (crop từng hàng), ocr_train/val/test.csv, data.yaml, stats.json. Tỷ lệ nhóm gần 70/20/10: số ảnh có thể lệch do nhóm khác kích thước. Nhóm theo phiên quay, biển số nhận diện và SHA256 ảnh trùng; ảnh mờ không đọc được vẫn phụ thuộc nhóm phiên. Nếu các phiên bị nối do chung phương tiện thì thêm phiên/xe độc lập. Tập test dùng duy nhất sau tinh chỉnh; không dùng để chọn ngưỡng. Không tự động xóa dataset cũ; đổi tên trước khi build lại.

## 5. Training detector
```bat
python train_detector.py --epochs 100 --imgsz 960 --batch 8 --device 0
```
CPU: --device cpu --batch 2 --imgsz 640; GPU VRAM thấp giảm batch. YOLO11n được tải lần đầu từ nhà phát hành; cần internet. Nếu lần đầu chỉ kiểm tra pipeline có thể dùng --epochs 2. Kết quả weights ở runs/detector/parking/weights/best.pt (Ultralytics tự đổi tên nếu chạy lại); xem results.csv và đường cong.

## 6. Training OCR CRNN
```bat
python train_ocr.py --epochs 40 --batch 64
```
Mô hình CNN + BiGRU + CTC đọc theo hàng, hai dòng tách giữa ảnh (baseline, có thể lỗi góc nghiêng/biển khác bố cục). Học chữ và số thật từ nhãn crop. Dùng validation chọn checkpoint. Output runs/ocr/best.pt và results.csv. Nếu dữ liệu nhỏ cần tăng thu thập, không tuyên bố đạt ngưỡng chỉ vì đã train.

## 7. Đánh giá
Sau khi chốt checkpoint/ngưỡng bằng validation, chạy tập test riêng:
```bat
python evaluate.py --device 0
```
CPU dùng --device cpu. Kết quả thực tế tại runs/evaluation/report.json:
- Detector precision, recall, mAP50, mAP50-95 (tổng các class).
- OCR exact-match trên crop thật.
- End-to-end exact recall: số biển đọc đúng từ ảnh toàn cảnh / số biển đọc được đã gán nhãn.
- Số dự đoán, số từ chối OCR, thời gian pipeline (bao gồm OCR crop GT).
- Thống kê từng ảnh và camera. Để đánh giá riêng ID switches/cổng mở sai, chạy video và ghi checklist riêng; công cụ không tuyên bố đo hai chỉ số đó tự động.
Ngưỡng detector .35, OCR .80 và match IoU .5 chỉ là giá trị thử nghiệm, không phải chứng nhận an toàn. Chỉnh trên validation, tuyệt đối không chỉnh theo test.

## 8. Xem thử video/webcam
```bat
python preview.py --source video_bai.mp4 --device 0
python preview.py --source 0 --device cpu
```
Hiển thị mọi khung plate được detector tìm thấy, nhãn OCR, Track ID, xác nhận tạm thời khi >=3 kết quả nhất quán trong 5 quan sát. Không thay thế hệ thống kiểm soát cổng, không gửi lệnh relay. Mỗi camera chạy một tiến trình riêng trong bản thử nghiệm. Nếu biển bị che hoặc ra ngoài hình, không khẳng định vẫn quan sát được. Camera cố định không thể lấy nét vật lý vào mọi biển một lúc; lắp camera phù hợp, tăng độ phân giải hoặc bổ sung camera.
 
## 9. Kiểm thử đồ án
- Ảnh 1/2/3/4 ô tô: đếm khung phát hiện, đọc đúng từng biển nhìn rõ, đo trường hợp nhầm biển giữa xe.
- Xe di chuyển: ghi số lần đổi Track ID, số khung mất nhận diện, thời gian xác nhận.
- Biển chưa rõ hoặc không được đăng ký: không có lệnh xe vào.
- Xe máy: không được cấp ô.
- Xe xăng/dầu chỉ P01–P03, xe điện chỉ P04, kiểu xe lấy từ hồ sơ đăng ký.
- Tất cả ô đầy: từ chối xe vào; kiểm tra hàng chờ và giải phóng ô sau khi xe rời.
- Giữ an toàn phần cứng độc lập; không đốt giấy hoặc chập điện thật.
 
## 10. Kiểm thử mã nguồn
```bat
python -m unittest discover -s tests -v
```
Môi trường tạo gói đã kiểm tra cú pháp, chuẩn hóa và xuất dataset từ fixture. Các tác vụ sử dụng YOLO, PyTorch, GUI và video cần cài dependencies và chạy xác nhận trên máy thực tế; chưa chạy train hoặc đánh giá mô hình thật.
