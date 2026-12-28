# -*- coding: utf-8 -*-
"""
Module cấu hình (re-export từ smart_parking.__init__).
"""

from smart_parking import (  # noqa: F401
    BASE_DIR,
    CAPTURE_DIR,
    CONFIGS_DIR,
    DATA_DIR,
    DATASETS_DIR,
    DB_PATH,
    DEFAULT_SETTINGS,
    DEFAULT_SLOT_POLYGONS,
    FUEL_GROUP_TYPES,
    MODELS_DIR,
    PARKING_SLOTS_JSON,
    SAFETY_STATUSES,
    SLOTS_DEFINITION,
    SLOT_STATUSES,
    SYSTEM_CONFIG_JSON,
    VEHICLE_TYPES,
    WEB_DIR,
    ensure_runtime_dirs,
    load_settings,
    load_slot_polygons,
)
