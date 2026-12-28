# -*- coding: utf-8 -*-
"""
Script khởi chạy chính cho Hệ thống Bãi đỗ xe Đăng kiểm Thông minh (CK-HTTM).
Mặc định chạy trên cổng 8080 (không xung đột với web_thu_thap.py trên cổng 8000).
"""

import argparse
from smart_parking.server import run_server

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run CK-HTTM Smart Inspection Parking System")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    run_server(host=args.host, port=args.port)
