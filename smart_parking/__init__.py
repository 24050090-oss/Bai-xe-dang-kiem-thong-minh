# -*- coding: utf-8 -*-
"""
Cấu hình trung tâm cho Hệ thống Bãi đỗ xe Đăng kiểm Thông minh (CK-HTTM).
"""

import json
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIGS_DIR = os.path.join(BASE_DIR, "configs")
DATA_DIR = os.path.join(BASE_DIR, "data")
MODELS_DIR = os.path.join(BASE_DIR, "models")
DATASETS_DIR = os.path.join(BASE_DIR, "datasets")
CAPTURE_DIR = os.path.join(DATA_DIR, "captures")
WEB_DIR = os.path.join(BASE_DIR, "web")

DB_PATH = os.path.join(DATA_DIR, "smart_parking.db")
PARKING_SLOTS_JSON = os.path.join(CONFIGS_DIR, "parking_slots.json")
SYSTEM_CONFIG_JSON = os.path.join(CONFIGS_DIR, "system_config.json")

# Nhóm loại phương tiện hợp lệ
VEHICLE_TYPES = ("GASOLINE", "DIESEL", "ELECTRIC", "UNKNOWN")
FUEL_GROUP_TYPES = ("GASOLINE", "DIESEL")

# Trạng thái ô đỗ (Section 9)
SLOT_STATUSES = ("AVAILABLE", "RESERVED", "OCCUPIED", "WARNING", "OUT_OF_SERVICE")

# Trạng thái an toàn (Section 14)
SAFETY_STATUSES = (
    "NORMAL",
    "FIRE_WARNING",
    "SMOKE_WARNING",
    "CO_WARNING",
    "ELECTRICAL_FAULT",
    "SENSOR_OFFLINE",
)

# Cấu hình cố định đúng 4 ô đỗ (Section 2 & 8)
SLOTS_DEFINITION = [
    {"slot_id": "P01", "legacy_name": "O_1", "allowed_types": ["GASOLINE", "DIESEL"], "is_ev": False},
    {"slot_id": "P02", "legacy_name": "O_2", "allowed_types": ["GASOLINE", "DIESEL"], "is_ev": False},
    {"slot_id": "P03", "legacy_name": "O_3", "allowed_types": ["GASOLINE", "DIESEL"], "is_ev": False},
    {"slot_id": "P04", "legacy_name": "O_4", "allowed_types": ["ELECTRIC"], "is_ev": True},
]

# Ngưỡng AI & an toàn mặc định
DEFAULT_SETTINGS = {
    "ocr_confidence_threshold": 0.78,
    "plate_det_confidence_threshold": 0.45,
    "car_det_confidence_threshold": 0.45,
    "entry_confirm_frames": 3,
    "exit_confirm_frames": 3,
    "slot_occupy_confirm_frames": 5,
    "slot_vacate_confirm_frames": 8,
    "slot_min_dwell_seconds": 2.0,
    "slot_roi_min_overlap": 0.35,
    "gate_command_ttl_seconds": 15,
    "esp32_heartbeat_timeout_seconds": 10,
    "camera_timeout_seconds": 5,
    "smoke_ppm_threshold": 300.0,
    "co_ppm_threshold": 50.0,
}

# ROI mặc định (normalized 0..1) kế thừa từ configs/parking_slots.json
DEFAULT_SLOT_POLYGONS = {
    "P01": [(0.046, 0.136), (0.161, 0.123), (0.070, 0.457), (0.005, 0.427)],
    "P02": [(0.214, 0.113), (0.423, 0.121), (0.346, 0.501), (0.113, 0.478)],
    "P03": [(0.482, 0.119), (0.759, 0.147), (0.723, 0.585), (0.400, 0.535)],
    "P04": [(0.814, 0.160), (0.995, 0.190), (0.991, 0.641), (0.779, 0.604)],
}


def ensure_runtime_dirs():
    """Đảm bảo các thư mục dữ liệu, ảnh chụp và cấu hình tồn tại."""
    for d in (CONFIGS_DIR, DATA_DIR, CAPTURE_DIR, MODELS_DIR, WEB_DIR):
        os.makedirs(d, exist_ok=True)


def load_slot_polygons():
    """Đọc ROI polygon 4 ô đỗ (P01..P04) từ parking_slots.json nếu có, ngược lại dùng mặc định."""
    polys = {k: list(v) for k, v in DEFAULT_SLOT_POLYGONS.items()}
    if not os.path.isfile(PARKING_SLOTS_JSON):
        return polys
    try:
        with open(PARKING_SLOTS_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
        legacy_map = {s["legacy_name"]: s["slot_id"] for s in SLOTS_DEFINITION}
        for item in data.get("slots", []):
            raw_name = str(item.get("name", "")).strip()
            slot_id = raw_name if raw_name in polys else legacy_map.get(raw_name)
            pts = item.get("points") or []
            if slot_id and len(pts) >= 3:
                polys[slot_id] = [(float(p["x"]), float(p["y"])) for p in pts]
    except Exception:
        pass
    return polys


def load_settings():
    """Tải cấu hình hệ thống (hợp nhất với DEFAULT_SETTINGS)."""
    cfg = dict(DEFAULT_SETTINGS)
    if os.path.isfile(SYSTEM_CONFIG_JSON):
        try:
            with open(SYSTEM_CONFIG_JSON, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            if isinstance(user_cfg, dict):
                cfg.update(user_cfg)
        except Exception:
            pass
    return cfg
