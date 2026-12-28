# -*- coding: utf-8 -*-
"""
Module chuẩn hóa biển số Việt Nam độc lập (kế thừa & mở rộng, tương thích ngược với tests/test_plates.py).
  - Không suy đoán biển số từ DB khi thiếu bằng chứng.
  - Chuẩn hóa biến thể chữ thường, thiếu dấu chấm/gạch, khoảng trắng -> Plate Key & Display Plate.
"""

import re
from typing import Dict, Optional

RE_CIVIL_5 = re.compile(r"^([0-9]{2})([A-Z])([0-9]{3})([0-9]{2})$")
RE_CIVIL_4 = re.compile(r"^([0-9]{2})([A-Z])([0-9]{4})$")
RE_SPECIAL_2L_5 = re.compile(r"^([0-9]{2})(LD|DA|KT|CD|MK|RM|HC|NN|NG|QT|CV|LB)([0-9]{3})([0-9]{2})$")
RE_MILITARY = re.compile(r"^([A-Z]{2})([0-9]{4})$")
RE_MOTORBIKE = re.compile(r"^[0-9]{2}[A-Z][0-9][0-9]{5}$")


def normalize(text) -> Optional[str]:
    """Chuẩn hóa nghiêm ngặt biển dân sự 5 số (tương thích tests/test_plates.py)."""
    if not isinstance(text, str):
        return None
    key = re.sub(r"[\s.\-]+", "", text.upper())
    return key if re.fullmatch(r"[0-9]{2}[A-Z][0-9]{5}", key) else None


def display(text) -> Optional[str]:
    """Định dạng biển hiển thị chuẩn: 93A12345 -> 93A-123.45."""
    s = normalize(text)
    return f"{s[:3]}-{s[3:6]}.{s[6:]}" if s else None


def normalize_extended(text: str) -> Dict[str, Optional[str]]:
    """Chuẩn hóa mở rộng cho các định dạng biển ô tô Việt Nam khác nhau, tách rõ xe máy."""
    if not isinstance(text, str):
        return {"plate_key": None, "display_plate": None, "plate_type": "INVALID", "is_car": False}
    key = re.sub(r"[\s.\-]+", "", text.upper())
    key = re.sub(r"[^A-Z0-9]", "", key)
    if not key:
        return {"plate_key": None, "display_plate": None, "plate_type": "INVALID", "is_car": False}

    m = RE_CIVIL_5.match(key)
    if m:
        return {"plate_key": key, "display_plate": f"{m[1]}{m[2]}-{m[3]}.{m[4]}", "plate_type": "CIVIL_5", "is_car": True}
    m = RE_CIVIL_4.match(key)
    if m:
        return {"plate_key": key, "display_plate": f"{m[1]}{m[2]}-{m[3]}", "plate_type": "CIVIL_4", "is_car": True}
    m = RE_SPECIAL_2L_5.match(key)
    if m:
        return {"plate_key": key, "display_plate": f"{m[1]}{m[2]}-{m[3]}.{m[4]}", "plate_type": "SPECIAL_CAR", "is_car": True}
    m = RE_MILITARY.match(key)
    if m:
        return {"plate_key": key, "display_plate": f"{m[1]}-{m[2]}", "plate_type": "MILITARY", "is_car": True}
    if RE_MOTORBIKE.match(key):
        return {"plate_key": None, "display_plate": None, "plate_type": "MOTORBIKE_REJECTED", "is_car": False}
    return {"plate_key": None, "display_plate": None, "plate_type": "UNSUPPORTED", "is_car": False}
