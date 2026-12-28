# Design System & Component Library — CK-HTTM Smart Parking

## 1. Nhận diện & Bảng màu doanh nghiệp

| Token | Hex | Vai trò |
|---|---|---|
| `navy.DEFAULT` | `#14263D` | Sidebar Admin, Header User, nút chính, tiêu đề quan trọng |
| `navy.dark` | `#0F1C30` | Hover trạng thái Navy, khung camera |
| `surface.main` | `#FFFFFF` | Nền chính toàn bộ giao diện |
| `surface.sub` | `#F5F7FA` | Nền bảng đầu cột, nền phụ nhẹ |
| `brand.blue` | `#2563EB` | Mục đang chọn, liên kết tương tác |
| `brand.green` | `#059669` | An toàn, còn trống, thành công |
| `brand.red` | `#DC2626` | Sự cố cháy/khói/CO, từ chối, lỗi |
| `brand.amber` | `#D97706` | Chờ duyệt, giữ chỗ, sắp hết hạn |
| `brand.purple` | `#7C3AED` | Bổ trợ biểu đồ phân tích |
| `ink.main` | `#172033` | Chữ chính |
| `ink.muted` | `#64748B` | Nhãn phụ, thời gian, mô tả ngắn |
| `line` | `#E2E8F0` | Đường phân cách hairline 1px |

## 2. Typography & Spacing

- **Font**: `Inter`, `Be Vietnam Pro`, `system-ui`, `sans-serif`.
- **Số liệu & Biển số**: `tabular-nums` (`.tabular`) đảm bảo cột bảng và đồng hồ không nhảy khung.
- **Bo góc**: `6px` cho badge/tag/nút nhỏ; `8px` cho input, button, bảng; `10px` cho modal, ô đỗ và khung chính.
- **Hiệu ứng**: Chuyển màu `150ms–200ms`, không phóng to card khi hover, không parallax, không gradient/neon, không emoji.

## 3. Component Library

### Admin Portal (`admin-web/src/components/ui.tsx`)
- `Button` (`primary`, `secondary`, `danger`, `ghost`; kích thước `sm`, `md`)
- `StatusTag` (`green`, `navy`, `amber`, `red`, `gray`, `blue`)
- `ConfirmDialog` (xác nhận trước thao tác mở cổng, ngắt sạc P04, bảo trì ô, khóa xe)
- `Modal` (xem chi tiết, biểu mẫu thêm/sửa, toàn màn hình camera)
- `ToastContainer` (thông báo thành công / lỗi)
- `SkeletonGrid` & `EmptyState`

### User Portal (`user-web/src/`)
- Mobile-First bottom 5-tab navigation (`pb-safe` hỗ trợ iPhone safe-area) + Desktop top navigation bar.
- Responsive Table (`md:block`) tự động chuyển sang List gọn (`md:hidden`) trên màn hình điện thoại.
- Biểu mẫu chuẩn hóa biển số thời gian thực qua `/api/plate/normalize`.
