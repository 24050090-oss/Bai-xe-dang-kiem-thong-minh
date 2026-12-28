# -*- coding: utf-8 -*-
"""
Module chuẩn hóa biển số ô tô Việt Nam & xử lý lỗi nhầm lẫn OCR đa khung hình.
Tuân thủ Mục 4 & Mục 5:
  1. Chuyển chữ thường thành chữ hoa.
  2. Loại bỏ khoảng trắng.
  3. Loại bỏ dấu chấm và dấu gạch ngang.
  4. Kiểm tra cấu trúc biển số theo từng loại biển ô tô hợp lệ (không ép tất cả vào 1 regex).
  5. Tạo mã định danh duy nhất (canonical) & biển số hiển thị (display).
  6. Xử lý nhầm lẫn OCR (O/0, I/1, B/8, S/5, Z/2, G/6, D/0, Q/0, T/7) chỉ khi có bằng chứng cấu trúc + độ tin cậy.
"""

from collections import Counter
from dataclasses import dataclass
import re
from typing import Dict, List, Optional, Tuple

# Bảng ký tự dễ nhầm lẫn hai chiều (Mục 5)
LETTER_TO_DIGIT = {
    "O": "0",
    "D": "0",
    "Q": "0",
    "I": "1",
    "L": "1",
    "Z": "2",
    "S": "5",
    "G": "6",
    "T": "7",
    "B": "8",
}

DIGIT_TO_LETTER = {
    "0": "O",  # hoặc D/Q tùy ngữ cảnh; ưu tiên kiểm tra cấu trúc trước
    "1": "I",
    "2": "Z",
    "5": "S",
    "6": "G",
    "7": "T",
    "8": "B",
}

# Quy tắc từng loại biển ô tô hợp lệ tại Việt Nam
# Không ép tất cả vào 1 mẫu duy nhất; riêng ô tô dân sự 5 số dùng đúng regex: ^[0-9]{2}[A-Z][0-9]{5}$
RE_CIVIL_5 = re.compile(r"^([0-9]{2})([A-Z])([0-9]{3})([0-9]{2})$")
RE_CIVIL_4 = re.compile(r"^([0-9]{2})([A-Z])([0-9]{4})$")
RE_SPECIAL_2L_5 = re.compile(r"^([0-9]{2})(LD|DA|KT|CD|MK|RM|HC|NN|NG|QT|CV|LB)([0-9]{3})([0-9]{2})$")
RE_SPECIAL_2L_4 = re.compile(r"^([0-9]{2})(LD|DA|KT|CD|MK|RM|HC|NN|NG|QT|CV|LB)([0-9]{4})$")
RE_DIPLOMATIC = re.compile(r"^([0-9]{2})(NG|NN|QT|CV)([0-9]{3})([0-9]{2,3})$")
RE_MILITARY = re.compile(r"^([A-Z]{2})([0-9]{4})$")
# Nhận diện riêng biển xe máy 5 số (2 chữ số + 1 chữ + 1 số + 5 số, VD: 60A429969) để TỪ CHỐI tiếp nhận (Mục 2)
RE_MOTORBIKE = re.compile(r"^[0-9]{2}[A-Z][0-9][0-9]{5}$")

VALID_PROVINCE_PREFIXES = {
    "11", "12", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23", "24", "25",
    "26", "27", "28", "29", "30", "31", "32", "33", "34", "35", "36", "37", "38", "39",
    "40", "41", "43", "47", "48", "49", "50", "51", "52", "53", "54", "55", "56", "57",
    "58", "59", "60", "61", "62", "63", "64", "65", "66", "67", "68", "69", "70", "71",
    "72", "73", "74", "75", "76", "77", "78", "79", "80", "81", "82", "83", "84", "85",
    "86", "88", "89", "90", "92", "93", "94", "95", "97", "98", "99",
}


@dataclass
class NormalizedPlate:
    raw: str
    canonical: str
    display: str
    plate_type: str  # CIVIL_5, CIVIL_4, SPECIAL_CAR, DIPLOMATIC, MILITARY, MOTORBIKE_REJECTED, INVALID
    valid: bool
    is_car: bool
    corrected_chars: int = 0
    reason: str = ""

    def to_dict(self) -> Dict:
        return {
            "raw": self.raw,
            "canonical": self.canonical,
            "display": self.display,
            "plate_type": self.plate_type,
            "valid": self.valid,
            "is_car": self.is_car,
            "corrected_chars": self.corrected_chars,
            "reason": self.reason,
        }


def strip_plate_noise(raw: str) -> str:
    """Bước 1-3: Chuyển chữ hoa, bỏ khoảng trắng, bỏ dấu chấm và dấu gạch ngang."""
    s = (raw or "").upper().strip()
    s = re.sub(r"[\s.\-_/]+", "", s)
    s = re.sub(r"[^A-Z0-9]", "", s)
    return s


def _match_car_rules(canonical: str) -> Tuple[Optional[str], Optional[str], bool, str]:
    """Kiểm tra canonical với các quy tắc biển ô tô hợp lệ (và phát hiện biển xe máy)."""
    m = RE_CIVIL_5.match(canonical)
    if m:
        prov, letter, p1, p2 = m.groups()
        if prov in VALID_PROVINCE_PREFIXES:
            return f"{prov}{letter}-{p1}.{p2}", "CIVIL_5", True, ""
        return None, "INVALID", False, f"Mã tỉnh không hợp lệ: {prov}"

    m = RE_CIVIL_4.match(canonical)
    if m:
        prov, letter, num = m.groups()
        if prov in VALID_PROVINCE_PREFIXES:
            return f"{prov}{letter}-{num}", "CIVIL_4", True, ""
        return None, "INVALID", False, f"Mã tỉnh không hợp lệ: {prov}"

    m = RE_DIPLOMATIC.match(canonical)
    if m:
        prov, code, p1, p2 = m.groups()
        return f"{prov}-{code}-{p1}.{p2}" if len(p2) == 2 else f"{prov}-{code}-{p1}-{p2}", "DIPLOMATIC", True, ""

    m = RE_SPECIAL_2L_5.match(canonical)
    if m:
        prov, code, p1, p2 = m.groups()
        if prov in VALID_PROVINCE_PREFIXES:
            return f"{prov}{code}-{p1}.{p2}", "SPECIAL_CAR", True, ""

    m = RE_SPECIAL_2L_4.match(canonical)
    if m:
        prov, code, num = m.groups()
        if prov in VALID_PROVINCE_PREFIXES:
            return f"{prov}{code}-{num}", "SPECIAL_CAR", True, ""

    m = RE_MILITARY.match(canonical)
    if m:
        code, num = m.groups()
        return f"{code}-{num}", "MILITARY", True, ""

    if RE_MOTORBIKE.match(canonical):
        return None, "MOTORBIKE_REJECTED", False, "Biển số xe máy 2 bánh (không thuộc phạm vi ô tô 4 bánh)"

    return None, "INVALID", False, "Không khớp cấu trúc biển số ô tô Việt Nam"


def _apply_positional_ocr_fix(canonical: str, confidence: float, min_conf_for_fix: float = 0.72) -> Tuple[str, int]:
    """
    Sửa nhầm lẫn ký tự OCR dựa trên vị trí bắt buộc trong cấu trúc biển số dân sự 8 ký tự:
      Vị trí 0,1: bắt buộc chữ số
      Vị trí 2  : bắt buộc chữ cái (A-Z)
      Vị trí 3..7: bắt buộc chữ số
    Chỉ thực hiện tối đa <= 2 vị trí nhầm lẫn rõ ràng và khi độ tin cậy đủ ngưỡng bằng chứng.
    """
    if len(canonical) not in (7, 8) or confidence < min_conf_for_fix:
        return canonical, 0

    chars = list(canonical)
    corrected = 0
    # Vị trí 0, 1: phải là số
    for idx in (0, 1):
        if chars[idx] in LETTER_TO_DIGIT:
            chars[idx] = LETTER_TO_DIGIT[chars[idx]]
            corrected += 1
        elif not chars[idx].isdigit():
            return canonical, 0

    # Vị trí 2: phải là chữ cái (chỉ sửa nếu không phải chữ hoặc là chữ số có ánh xạ rõ ràng)
    if chars[2].isdigit():
        # Với chữ số 0 tại vị trí 2, không tự đoán D/Q/O nếu thiếu bằng chứng -> giữ nguyên trừ khi ánh xạ duy nhất
        if chars[2] in DIGIT_TO_LETTER and chars[2] != "0":
            chars[2] = DIGIT_TO_LETTER[chars[2]]
            corrected += 1
        else:
            return canonical, 0

    # Nếu vị trí 3 là chữ cái trong cặp đặc biệt (LD, NG, NN, QT, CV, KT, CD, DA, HC) thì không ép thành số
    if len(chars) >= 8 and chars[2].isalpha() and (chars[2] + chars[3]) in {"LD", "DA", "KT", "CD", "MK", "RM", "HC", "NN", "NG", "QT", "CV", "LB"}:
        start_digits = 4
    else:
        start_digits = 3

    for idx in range(start_digits, len(chars)):
        if chars[idx] in LETTER_TO_DIGIT:
            chars[idx] = LETTER_TO_DIGIT[chars[idx]]
            corrected += 1
        elif not chars[idx].isdigit():
            return canonical, 0

    if corrected > 2:
        # Không tự động sửa quá nhiều ký tự khi không đủ bằng chứng
        return canonical, 0

    return "".join(chars), corrected


def normalize_plate(raw: str, ocr_confidence: float = 1.0, allow_ocr_fix: bool = True) -> NormalizedPlate:
    """Chuẩn hóa biển số thô -> mã định danh duy nhất + biển số hiển thị."""
    canonical = strip_plate_noise(raw)
    if not canonical:
        return NormalizedPlate(raw=raw or "", canonical="", display="", plate_type="INVALID", valid=False, is_car=False, reason="Chuỗi rỗng")

    display, ptype, is_car, reason = _match_car_rules(canonical)
    if is_car:
        return NormalizedPlate(
            raw=raw, canonical=canonical, display=display, plate_type=ptype, valid=True, is_car=True
        )
    if ptype == "MOTORBIKE_REJECTED":
        return NormalizedPlate(
            raw=raw, canonical=canonical, display=canonical, plate_type=ptype, valid=False, is_car=False, reason=reason
        )

    if allow_ocr_fix:
        fixed, n_corr = _apply_positional_ocr_fix(canonical, ocr_confidence)
        if n_corr > 0:
            disp2, ptype2, is_car2, reason2 = _match_car_rules(fixed)
            if is_car2:
                return NormalizedPlate(
                    raw=raw,
                    canonical=fixed,
                    display=disp2,
                    plate_type=ptype2,
                    valid=True,
                    is_car=True,
                    corrected_chars=n_corr,
                    reason=f"Đã chuẩn hóa OCR ({n_corr} ký tự theo vị trí cấu trúc)",
                )

    return NormalizedPlate(
        raw=raw,
        canonical=canonical,
        display=canonical,
        plate_type=ptype,
        valid=False,
        is_car=False,
        reason=reason,
    )


class MultiFramePlateConsensus:
    """
    Cơ chế xác nhận kết quả OCR qua nhiều khung hình (Mục 5, 6, 7).
    Không suy đoán khi thiếu bằng chứng; gom kết quả chuẩn hóa theo từng Track ID.
    """

    def __init__(self, min_frames: int = 3, min_conf: float = 0.78, max_history: int = 12):
        self.min_frames = max(1, int(min_frames))
        self.min_conf = float(min_conf)
        self.max_history = max(self.min_frames, int(max_history))
        self._history: Dict[int, List[Tuple[str, str, float]]] = {}

    def push(self, track_id: int, raw_ocr: str, ocr_conf: float) -> Dict:
        norm = normalize_plate(raw_ocr, ocr_confidence=ocr_conf, allow_ocr_fix=True)
        hist = self._history.setdefault(track_id, [])
        if norm.valid and norm.is_car and ocr_conf >= self.min_conf:
            hist.append((norm.canonical, norm.display, float(ocr_conf)))
            if len(hist) > self.max_history:
                hist.pop(0)
        return self.evaluate(track_id, last_norm=norm, last_conf=ocr_conf)

    def evaluate(self, track_id: int, last_norm: Optional[NormalizedPlate] = None, last_conf: float = 0.0) -> Dict:
        hist = self._history.get(track_id, [])
        if not hist:
            return {
                "confirmed": False,
                "status": "MOTORBIKE_REJECTED" if (last_norm and last_norm.plate_type == "MOTORBIKE_REJECTED") else "UNCERTAIN",
                "canonical": last_norm.canonical if last_norm else "",
                "display": last_norm.display if last_norm else "",
                "votes": 0,
                "avg_conf": round(float(last_conf), 3),
                "reason": last_norm.reason if (last_norm and last_norm.reason) else "Chưa đủ khung hình rõ nét đạt ngưỡng tin cậy",
            }

        counts = Counter(item[0] for item in hist)
        best_canon, votes = counts.most_common(1)[0]
        matching = [item for item in hist if item[0] == best_canon]
        avg_conf = sum(item[2] for item in matching) / len(matching)
        display = matching[-1][1]
        confirmed = votes >= self.min_frames and avg_conf >= self.min_conf
        return {
            "confirmed": confirmed,
            "status": "CONFIRMED" if confirmed else "PENDING_FRAMES",
            "canonical": best_canon,
            "display": display,
            "votes": votes,
            "required_votes": self.min_frames,
            "avg_conf": round(avg_conf, 3),
            "reason": "" if confirmed else f"Đang xác nhận ({votes}/{self.min_frames} khung)",
        }

    def clear(self, track_id: int):
        self._history.pop(track_id, None)
