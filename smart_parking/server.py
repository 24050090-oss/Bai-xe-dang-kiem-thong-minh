# -*- coding: utf-8 -*-
"""
Backend HTTP REST API, RBAC Auth, Realtime SSE & Static SPA Server cho CK-HTTM.
Phục vụ 2 ứng dụng độc lập:
  - /admin (hoặc /admin/*) : Smart Parking Admin Portal (React/TS build hoặc legacy fallback)
  - /user  (hoặc /)       : Smart Parking User Portal (React/TS build hoặc legacy fallback)
"""

import argparse
import base64
import csv
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
import os
import time
import urllib.parse

import cv2
import numpy as np

from smart_parking.config import BASE_DIR, WEB_DIR
from smart_parking.orchestrator import SmartParkingOrchestrator
from smart_parking.plate_normalizer import normalize_plate

ADMIN_DIST = os.path.join(BASE_DIR, "admin-web", "dist")
USER_DIST = os.path.join(BASE_DIR, "user-web", "dist")


def make_handler(orch: SmartParkingOrchestrator):
    class SmartParkingHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            return

        def _cors_headers(self):
            origin = self.headers.get("Origin")
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Credentials", "true")
            else:
                self.send_header("Access-Control-Allow-Origin", "*")

        def _send_json(self, code: int, data: dict, extra_headers: dict = None):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._cors_headers()
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, code: int, data: bytes, ctype: str, extra_headers: dict = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self._cors_headers()
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _serve_spa(self, dist_dir: str, rel_path: str, fallback_html: str) -> bool:
            if os.path.isdir(dist_dir):
                clean_rel = rel_path.lstrip("/")
                target = os.path.normpath(os.path.join(dist_dir, clean_rel)) if clean_rel else os.path.join(dist_dir, "index.html")
                if target.startswith(os.path.abspath(dist_dir)) and os.path.isfile(target):
                    ctype, _ = mimetypes.guess_type(target)
                    with open(target, "rb") as f:
                        self._send_bytes(200, f.read(), ctype or "application/octet-stream")
                    return True
                index_p = os.path.join(dist_dir, "index.html")
                if os.path.isfile(index_p):
                    with open(index_p, "rb") as f:
                        self._send_bytes(200, f.read(), "text/html; charset=utf-8")
                    return True
            fpath = os.path.join(WEB_DIR, fallback_html)
            if os.path.isfile(fpath):
                with open(fpath, "rb") as f:
                    self._send_bytes(200, f.read(), "text/html; charset=utf-8")
                return True
            return False

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _extract_token(self, qs=None) -> str:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                return auth[7:].strip()
            if qs and qs.get("token"):
                return qs["token"][0].strip()
            cookie_hdr = self.headers.get("Cookie") or ""
            if cookie_hdr:
                c = SimpleCookie()
                try:
                    c.load(cookie_hdr)
                    if "ck_token" in c:
                        return c["ck_token"].value
                except Exception:
                    pass
            return ""

        def _require_user(self, qs=None, required_role: str = None):
            tok = self._extract_token(qs)
            user = orch.auth.authenticate_token(tok)
            if not user:
                self._send_json(401, {"ok": False, "error": "Chưa đăng nhập hoặc phiên đã hết hạn"})
                return None
            if required_role and user["role"] != required_role:
                self._send_json(403, {"ok": False, "error": "Không có quyền truy cập chức năng này"})
                return None
            return user

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors_headers()
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Device-Key")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            # ---- Static SPAs: Admin Portal & User Portal ----
            if path == "/admin" or path.startswith("/admin/"):
                sub = path[len("/admin"):]
                if self._serve_spa(ADMIN_DIST, sub, "admin.html"):
                    return
                return self._send_json(404, {"error": "Admin Portal chưa được build"})

            if path == "/user" or path.startswith("/user/"):
                sub = path[len("/user"):]
                if self._serve_spa(USER_DIST, sub, "owner.html"):
                    return
                return self._send_json(404, {"error": "User Portal chưa được build"})

            if path in ("/", "/owner", "/owner.html"):
                if self._serve_spa(USER_DIST, "", "owner.html"):
                    return
            if path in ("/dashboard", "/dashboard.html"):
                if self._serve_spa(ADMIN_DIST, "", "dashboard.html"):
                    return

            # Fallback phục vụ assets của React build khi trình duyệt request tương đối
            if path.startswith("/assets/"):
                ref = (self.headers.get("Referer") or "")
                dist = ADMIN_DIST if "/admin" in ref else USER_DIST
                if self._serve_spa(dist, path, "owner.html"):
                    return

            # ---- Public Health & Auth ----
            if path == "/api/health":
                return self._send_json(200, {"ok": True, "db_healthy": orch.db.health_check()})

            if path == "/api/auth/me":
                user = self._require_user(qs)
                if not user:
                    return
                return self._send_json(200, {"ok": True, "user": user})

            # ---- User Portal API (USER or ADMIN, scoped strictly to user_id) ----
            if path == "/api/user/snapshot":
                user = self._require_user(qs)
                if not user:
                    return
                return self._send_json(200, orch.get_user_snapshot(user["user_id"]))

            if path == "/api/vehicles/lookup":
                user = self._require_user(qs)
                if not user:
                    return
                plate = (qs.get("plate", [""])[0] or "").strip()
                norm = normalize_plate(plate, ocr_confidence=1.0, allow_ocr_fix=False)
                veh = orch.db.get_vehicle_by_plate(plate)
                if veh and user["role"] != "ADMIN" and veh.get("owner_user_id") != user["user_id"]:
                    return self._send_json(403, {"ok": False, "error": "Không có quyền xem hồ sơ phương tiện của chủ xe khác"})
                sess = orch.db.get_active_session_for_plate(norm.canonical) if (veh and norm.canonical) else None
                queue_items = [q for q in orch.queue_mgr.list_queue(active_only=True) if veh and q["plate_canonical"] == norm.canonical]
                return self._send_json(200, {
                    "normalized": norm.to_dict(),
                    "vehicle": veh,
                    "active_session": sess,
                    "queue_entry": queue_items[0] if queue_items else None,
                })

            # ---- Admin API (ADMIN ONLY) ----
            if path in ("/api/snapshot", "/api/admin/snapshot"):
                user = self._require_user(qs, required_role="ADMIN")
                if not user:
                    return
                return self._send_json(200, orch.get_system_snapshot())

            if path == "/api/admin/settings":
                user = self._require_user(qs, required_role="ADMIN")
                if not user:
                    return
                return self._send_json(200, {"ok": True, "settings": orch.settings | orch.db.get_settings_dict()})

            if path == "/api/admin/training/status":
                user = self._require_user(qs, required_role="ADMIN")
                if not user:
                    return
                return self._send_json(200, {"ok": True, "shadow_mode": orch.shadow_mode} | orch.training_mgr.get_status())

            if path == "/api/admin/export-vehicles.csv":
                user = self._require_user(qs, required_role="ADMIN")
                if not user:
                    return
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow(["Biển số", "Mã định danh", "Chủ xe", "SĐT", "Hãng", "Mẫu", "Nhiên liệu", "Màu", "Số chỗ", "Ngày ĐK", "Hạn ĐK", "Trạng thái"])
                for v in orch.db.list_vehicles():
                    w.writerow([
                        v["plate_display"], v["plate_canonical"], v["owner_name"], v.get("owner_phone", ""),
                        v.get("brand", ""), v.get("model", ""), v["vehicle_type"], v.get("color", ""),
                        v.get("seats", 4), v["inspection_date"], v["inspection_expiry"], v["registration_status"],
                    ])
                csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
                orch.db.log_audit(user["username"], user["role"], "EXPORT_VEHICLES_CSV", "vehicles", f"{len(orch.db.list_vehicles())} rows")
                return self._send_bytes(
                    200,
                    csv_bytes,
                    "text/csv; charset=utf-8",
                    {"Content-Disposition": 'attachment; filename="danh_sach_phuong_tien.csv"'},
                )

            # ---- Realtime SSE Stream (role-scoped) ----
            if path == "/api/realtime/stream":
                user = self._require_user(qs)
                if not user:
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self._cors_headers()
                self.end_headers()
                last_v = -1
                last_push = 0.0
                try:
                    while True:
                        now_t = time.time()
                        if orch.state_version != last_v or (now_t - last_push) >= 2.5:
                            last_v = orch.state_version
                            last_push = now_t
                            payload = orch.get_system_snapshot() if user["role"] == "ADMIN" else orch.get_user_snapshot(user["user_id"])
                            msg = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
                            self.wfile.write(msg)
                            self.wfile.flush()
                        time.sleep(0.4)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return

            # ---- ESP32 Hardware Command Poll (Device or Admin) ----
            if path == "/api/esp32/commands":
                user_tok = self._extract_token(qs)
                if user_tok:
                    u = orch.auth.authenticate_token(user_tok)
                    if not u or u["role"] != "ADMIN":
                        return self._send_json(403, {"ok": False, "error": "Không có quyền truy cập thiết bị"})
                return self._send_json(200, {"commands": orch.esp32.fetch_pending_commands()})

            # ---- Camera Feeds (ADMIN ONLY) ----
            if path.startswith("/api/camera/") and path.endswith("/frame.jpg"):
                user = self._require_user(qs, required_role="ADMIN")
                if not user:
                    return
                cam_id = path.split("/")[3]
                cam = orch.cameras.get(cam_id)
                if not cam:
                    return self._send_json(404, {"error": "Camera không tồn tại"})
                return self._send_bytes(200, cam.latest_annotated_jpeg, "image/jpeg")

            if path.startswith("/api/camera/") and path.endswith("/mjpeg"):
                user = self._require_user(qs, required_role="ADMIN")
                if not user:
                    return
                cam_id = path.split("/")[3]
                cam = orch.cameras.get(cam_id)
                if not cam:
                    return self._send_json(404, {"error": "Camera không tồn tại"})
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self._cors_headers()
                self.end_headers()
                try:
                    while True:
                        jpg = cam.latest_annotated_jpeg
                        hdr = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                        self.wfile.write(hdr + jpg + b"\r\n")
                        self.wfile.flush()
                        time.sleep(0.08)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return

            return self._send_json(404, {"error": "Endpoint not found"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json()
            except Exception as e:
                return self._send_json(400, {"ok": False, "error": f"JSON không hợp lệ: {e}"})

            # ---- Auth Routes ----
            if path == "/api/auth/login":
                res = orch.auth.login(
                    username=body.get("username", ""),
                    password=body.get("password", ""),
                    expected_role=body.get("expected_role"),
                )
                if not res:
                    return self._send_json(401, {"ok": False, "error": "Sai tài khoản, mật khẩu hoặc vai trò truy cập"})
                cookie_val = f"ck_token={res['token']}; Path=/; HttpOnly; SameSite=Lax"
                return self._send_json(200, {"ok": True} | res, extra_headers={"Set-Cookie": cookie_val})

            if path == "/api/auth/register":
                try:
                    u = orch.auth.register_user(
                        username=body.get("username", ""),
                        password=body.get("password", ""),
                        full_name=body.get("full_name", ""),
                        phone=body.get("phone", ""),
                        email=body.get("email", ""),
                    )
                    return self._send_json(200, {"ok": True, "user": u})
                except ValueError as e:
                    return self._send_json(400, {"ok": False, "error": str(e)})

            if path == "/api/auth/logout":
                tok = self._extract_token()
                orch.auth.logout(tok)
                return self._send_json(200, {"ok": True}, extra_headers={"Set-Cookie": "ck_token=; Path=/; Max-Age=0"})

            if path == "/api/auth/profile":
                user = self._require_user()
                if not user:
                    return
                updated = orch.auth.update_profile(
                    user_id=user["user_id"],
                    full_name=body.get("full_name", user["full_name"]),
                    phone=body.get("phone", user["phone"]),
                    email=body.get("email", user["email"]),
                    notify_enabled=bool(body.get("notify_enabled", user["notify_enabled"])),
                )
                return self._send_json(200, {"ok": True, "user": updated})

            if path == "/api/auth/change-password":
                user = self._require_user()
                if not user:
                    return
                ok, msg = orch.auth.change_password(
                    user_id=user["user_id"],
                    old_password=body.get("old_password", ""),
                    new_password=body.get("new_password", ""),
                )
                return self._send_json(200 if ok else 400, {"ok": ok, "message": msg, "error": "" if ok else msg})

            if path == "/api/plate/normalize":
                raw = body.get("plate", "")
                conf = float(body.get("confidence", 1.0))
                res = normalize_plate(raw, ocr_confidence=conf, allow_ocr_fix=bool(body.get("allow_ocr_fix", True)))
                return self._send_json(200, res.to_dict())

            # ---- User Portal Routes (scoped to own user_id) ----
            if path == "/api/user/vehicles/register":
                user = self._require_user()
                if not user:
                    return
                try:
                    veh = orch.db.register_vehicle(
                        raw_plate=body.get("plate", ""),
                        owner_name=body.get("owner_name") or user["full_name"],
                        vehicle_type=body.get("vehicle_type", ""),
                        inspection_date=body.get("inspection_date", ""),
                        inspection_expiry=body.get("inspection_expiry", ""),
                        registration_status="PENDING",
                        owner_user_id=user["user_id"],
                        owner_phone=body.get("owner_phone") or user["phone"],
                        brand=body.get("brand", ""),
                        model=body.get("model", ""),
                        color=body.get("color", ""),
                        seats=int(body.get("seats") or 4),
                        document_note=body.get("document_note", ""),
                        allow_duplicate_reject=True,
                    )
                    orch.db.create_notification(
                        title="Đã tiếp nhận hồ sơ đăng ký",
                        message=f"Phương tiện {veh['plate_display']} đang ở trạng thái Chờ duyệt.",
                        user_id=user["user_id"],
                        plate_canonical=veh["plate_canonical"],
                    )
                    orch.bump_version()
                    return self._send_json(200, {"ok": True, "vehicle": veh})
                except ValueError as e:
                    return self._send_json(400, {"ok": False, "error": str(e)})

            if path == "/api/user/vehicles/update":
                user = self._require_user()
                if not user:
                    return
                vid = body.get("vehicle_id", "")
                own_list = {v["vehicle_id"]: v for v in orch.db.list_vehicles_for_user(user["user_id"])}
                if vid not in own_list:
                    return self._send_json(403, {"ok": False, "error": "Không có quyền chỉnh sửa phương tiện này"})
                cur = own_list[vid]
                # Nếu thay đổi loại nhiên liệu -> yêu cầu xác minh lại (PENDING)
                new_vt = (body.get("vehicle_type") or cur["vehicle_type"]).upper()
                new_status = "PENDING" if new_vt != cur["vehicle_type"] else cur["registration_status"]
                try:
                    updated = orch.db.update_vehicle_details(
                        vehicle_id=vid,
                        owner_name=body.get("owner_name"),
                        owner_phone=body.get("owner_phone"),
                        brand=body.get("brand"),
                        model=body.get("model"),
                        color=body.get("color"),
                        seats=body.get("seats"),
                        inspection_date=body.get("inspection_date"),
                        inspection_expiry=body.get("inspection_expiry"),
                        vehicle_type=new_vt,
                        registration_status=new_status,
                    )
                    orch.bump_version()
                    return self._send_json(200, {"ok": True, "vehicle": updated})
                except ValueError as e:
                    return self._send_json(400, {"ok": False, "error": str(e)})

            if path == "/api/user/notifications/read":
                user = self._require_user()
                if not user:
                    return
                ok = orch.db.mark_notification_read(body.get("notif_id", ""), user["user_id"])
                orch.bump_version()
                return self._send_json(200, {"ok": ok})

            if path == "/api/user/notifications/read-all":
                user = self._require_user()
                if not user:
                    return
                count = orch.db.mark_all_notifications_read(user["user_id"])
                orch.bump_version()
                return self._send_json(200, {"ok": True, "count": count})

            # ---- Admin Portal Routes (ADMIN ONLY) ----
            if path == "/api/vehicles/register":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                try:
                    veh = orch.db.register_vehicle(
                        raw_plate=body.get("plate", ""),
                        owner_name=body.get("owner_name", ""),
                        vehicle_type=body.get("vehicle_type", ""),
                        inspection_date=body.get("inspection_date", ""),
                        inspection_expiry=body.get("inspection_expiry", ""),
                        registration_status=body.get("registration_status", "ACTIVE"),
                        owner_phone=body.get("owner_phone", ""),
                        brand=body.get("brand", ""),
                        model=body.get("model", ""),
                        color=body.get("color", ""),
                        seats=int(body.get("seats") or 4),
                        inspection_fee=float(body.get("inspection_fee") or 0.0),
                    )
                    orch.db.log_audit(user["username"], user["role"], "REGISTER_VEHICLE", veh["plate_canonical"], veh["registration_status"])
                    orch.bump_version()
                    return self._send_json(200, {"ok": True, "vehicle": veh})
                except ValueError as e:
                    return self._send_json(400, {"ok": False, "error": str(e)})

            if path == "/api/admin/vehicles/update":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                try:
                    updated = orch.db.update_vehicle_details(
                        vehicle_id=body.get("vehicle_id", ""),
                        owner_name=body.get("owner_name"),
                        owner_phone=body.get("owner_phone"),
                        brand=body.get("brand"),
                        model=body.get("model"),
                        color=body.get("color"),
                        seats=body.get("seats"),
                        inspection_date=body.get("inspection_date"),
                        inspection_expiry=body.get("inspection_expiry"),
                        inspection_fee=body.get("inspection_fee"),
                        vehicle_type=body.get("vehicle_type"),
                        registration_status=body.get("registration_status"),
                    )
                    if not updated:
                        return self._send_json(404, {"ok": False, "error": "Không tìm thấy phương tiện"})
                    orch.db.log_audit(user["username"], user["role"], "UPDATE_VEHICLE", updated["plate_canonical"], "Updated details")
                    orch.bump_version()
                    return self._send_json(200, {"ok": True, "vehicle": updated})
                except ValueError as e:
                    return self._send_json(400, {"ok": False, "error": str(e)})

            if path == "/api/admin/vehicles/delete":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.db.delete_vehicle(body.get("vehicle_id", ""))
                if res.get("ok"):
                    orch.db.log_audit(user["username"], user["role"], "DELETE_VEHICLE", res["plate_canonical"], "Deleted")
                    orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/inspections/renew":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                updated = orch.db.renew_inspection(
                    vehicle_id=body.get("vehicle_id", ""),
                    inspection_date=body.get("inspection_date", ""),
                    inspection_expiry=body.get("inspection_expiry", ""),
                    fee=float(body.get("fee") or 0.0),
                    note=body.get("note", "Gia hạn đăng kiểm"),
                )
                if not updated:
                    return self._send_json(404, {"ok": False, "error": "Không tìm thấy phương tiện"})
                orch.db.create_notification(
                    title="Đã cập nhật kỳ đăng kiểm mới",
                    message=f"Xe {updated['plate_display']} có hạn đăng kiểm mới đến {updated['inspection_expiry']}.",
                    user_id=updated.get("owner_user_id", ""),
                    plate_canonical=updated["plate_canonical"],
                    category="INSPECTION",
                )
                orch.db.log_audit(user["username"], user["role"], "RENEW_INSPECTION", updated["plate_canonical"], updated["inspection_expiry"])
                orch.bump_version()
                return self._send_json(200, {"ok": True, "vehicle": updated})

            if path == "/api/admin/queue/enqueue":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                canon = normalize_plate(body.get("plate", ""), allow_ocr_fix=False).canonical
                veh = orch.db.get_vehicle_by_plate(canon)
                if not veh:
                    return self._send_json(404, {"ok": False, "error": "Phương tiện chưa được đăng ký"})
                entry = orch.queue_mgr.enqueue(veh["plate_canonical"], veh["vehicle_type"])
                orch.db.create_notification(
                    title="Đã ghi nhận vào hàng chờ",
                    message=f"Xe {veh['plate_display']} đã được xếp vào hàng chờ.",
                    user_id=veh.get("owner_user_id", ""),
                    plate_canonical=veh["plate_canonical"],
                )
                orch.db.log_audit(user["username"], user["role"], "QUEUE_ENQUEUE", veh["plate_canonical"], entry["vehicle_group"])
                orch.bump_version()
                return self._send_json(200, {"ok": True, "queue_entry": entry})

            if path == "/api/admin/queue/cancel":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                ok = orch.db.cancel_queue_entry(body.get("queue_id", ""))
                if ok:
                    orch.db.log_audit(user["username"], user["role"], "QUEUE_CANCEL", body.get("queue_id", ""), "Cancelled")
                    orch.bump_version()
                return self._send_json(200 if ok else 400, {"ok": ok, "error": "" if ok else "Không thể hủy lượt chờ"})

            if path == "/api/admin/vehicles/status":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                try:
                    updated = orch.db.update_vehicle_registration_status(
                        vehicle_id=body.get("vehicle_id", ""),
                        new_status=body.get("status", ""),
                        note=body.get("note", ""),
                    )
                    if not updated:
                        return self._send_json(404, {"ok": False, "error": "Không tìm thấy phương tiện"})
                    status_label = {
                        "ACTIVE": "đã được phê duyệt",
                        "REJECTED": "đã bị từ chối",
                        "NEEDS_INFO": "cần bổ sung thông tin",
                        "LOCKED": "đã bị khóa",
                    }.get(updated["registration_status"], updated["registration_status"])
                    orch.db.create_notification(
                        title=f"Cập nhật hồ sơ {updated['plate_display']}",
                        message=f"Hồ sơ xe {updated['plate_display']} {status_label}. {updated.get('verification_note', '')}".strip(),
                        user_id=updated.get("owner_user_id", ""),
                        plate_canonical=updated["plate_canonical"],
                    )
                    orch.db.log_audit(user["username"], user["role"], "VEHICLE_STATUS", updated["plate_canonical"], updated["registration_status"])
                    orch.bump_version()
                    return self._send_json(200, {"ok": True, "vehicle": updated})
                except ValueError as e:
                    return self._send_json(400, {"ok": False, "error": str(e)})

            if path == "/api/admin/inspections/remind":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                plate = body.get("plate_canonical", "")
                veh = orch.db.get_vehicle_by_plate(plate)
                if not veh:
                    return self._send_json(404, {"ok": False, "error": "Không tìm thấy phương tiện"})
                orch.db.create_notification(
                    title="Nhắc hạn đăng kiểm",
                    message=f"Phương tiện {veh['plate_display']} có hạn đăng kiểm đến ngày {veh['inspection_expiry']}. Vui lòng kiểm tra gia hạn.",
                    user_id=veh.get("owner_user_id", ""),
                    plate_canonical=veh["plate_canonical"],
                    category="INSPECTION",
                )
                orch.db.log_audit(user["username"], user["role"], "SEND_INSPECTION_REMINDER", veh["plate_canonical"], veh["inspection_expiry"])
                orch.bump_version()
                return self._send_json(200, {"ok": True})

            if path == "/api/admin/slots/maintenance":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.db.set_slot_maintenance(body.get("slot_id", ""), bool(body.get("maintenance", True)))
                if res.get("ok"):
                    orch.db.log_audit(user["username"], user["role"], "SLOT_MAINTENANCE", res["slot_id"], res["status"])
                    orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/manual-entry":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.admin_manual_verify_entry(body.get("plate", ""))
                if res.get("ok"):
                    orch.db.create_notification(
                        title=f"Được cấp ô {res['slot_id']}",
                        message=f"Xe {res['vehicle']['plate_display']} đã được mở cổng vào ô {res['slot_id']}.",
                        user_id=res["vehicle"].get("owner_user_id", ""),
                        plate_canonical=res["vehicle"]["plate_canonical"],
                    )
                    orch.db.log_audit(user["username"], user["role"], "MANUAL_ENTRY", res["vehicle"]["plate_canonical"], res["slot_id"])
                    orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/override-slot":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.slot_mgr.admin_confirm_wrong_slot_override(
                    plate_canonical=normalize_plate(body.get("plate", ""), allow_ocr_fix=False).canonical,
                    new_slot_id=body.get("slot_id"),
                )
                if res.get("ok"):
                    orch.db.log_audit(user["username"], user["role"], "OVERRIDE_SLOT", res["plate_canonical"], res["slot_id"])
                    orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/manual-exit":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                canon = normalize_plate(body.get("plate", ""), allow_ocr_fix=False).canonical
                res = orch.slot_mgr.complete_exit(
                    canon,
                    vehicle_left_slot_confirmed=bool(body.get("vehicle_left_slot_confirmed", True)),
                )
                if res.get("ok"):
                    orch.db.create_notification(
                        title="Hoàn tất lượt gửi xe",
                        message=f"Xe {canon} đã rời khỏi ô {res['slot_id']}.",
                        plate_canonical=canon,
                    )
                    if res.get("promoted_queue"):
                        pq = res["promoted_queue"]
                        orch.db.create_notification(
                            title="Đến lượt vào bãi đỗ",
                            message=f"Ô phù hợp đã trống. Mời xe {pq['plate_canonical']} tiến vào cổng.",
                            plate_canonical=pq["plate_canonical"],
                        )
                    orch.db.log_audit(user["username"], user["role"], "MANUAL_EXIT", canon, res["slot_id"])
                    orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/resolve-safety":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.safety_mon.resolve_event(
                    event_id=body.get("event_id", ""),
                    action=body.get("action", "RESOLVED"),
                    restore_slot=bool(body.get("restore_slot", True)),
                    resolution_note=body.get("resolution_note", ""),
                )
                if res.get("ok"):
                    if body.get("action", "RESOLVED").upper() == "RESOLVED":
                        orch.esp32.issue_command("ALARM_BUZZER", "OFF")
                        orch.esp32.issue_command("CHARGER_P04", "RESTORE_POWER", slot_id="P04")
                    orch.db.log_audit(user["username"], user["role"], "RESOLVE_SAFETY", res["event_id"], res["resolution_status"])
                    orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/esp32/command":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                gate = body.get("gate", "")
                action = body.get("action", "")
                if gate not in ("GATE_IN", "GATE_OUT", "CHARGER_P04", "ALARM_BUZZER"):
                    return self._send_json(400, {"ok": False, "error": "Thiết bị điều khiển không hợp lệ"})
                if gate in ("GATE_IN", "GATE_OUT"):
                    ok, reason = orch.esp32.can_operate_gate(gate)
                    if not ok:
                        return self._send_json(400, {"ok": False, "error": reason})
                cmd = orch.esp32.issue_command(gate, action, plate_canonical=body.get("plate", ""), slot_id=body.get("slot_id", ""))
                orch.db.log_audit(user["username"], user["role"], "ESP32_COMMAND", gate, action)
                orch.bump_version()
                return self._send_json(200, {"ok": True, "command": cmd})

            if path == "/api/admin/esp32/simulate-heartbeat":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                orch.esp32.record_heartbeat(
                    gate_healthy=bool(body.get("gate_healthy", True)),
                    relay_health=body.get("relay_health") or {"GATE_IN": True, "GATE_OUT": True, "CHARGER_P04": True},
                    ip_address=body.get("ip_address", "192.168.1.150"),
                    wifi_connected=True,
                    mqtt_connected=bool(body.get("mqtt_connected", True)),
                )
                orch.db.log_audit(user["username"], user["role"], "ESP32_SYNC_HEARTBEAT", "ESP32-S3", "Connected")
                orch.bump_version()
                return self._send_json(200, {"ok": True, "esp32": orch.esp32.get_status()})

            if path == "/api/admin/esp32/simulate-telemetry":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.ingest_safety_telemetry(
                    slot_id=body.get("slot_id", "P01"),
                    fire_detected=bool(body.get("fire_detected", False)),
                    smoke_ppm=float(body.get("smoke_ppm", 0.0)),
                    co_ppm=float(body.get("co_ppm", 0.0)),
                    ev_electrical_fault=bool(body.get("ev_electrical_fault", False)),
                    sensor_online=bool(body.get("sensor_online", True)),
                )
                orch.db.log_audit(user["username"], user["role"], "SENSOR_TEST_SIGNAL", body.get("slot_id", "P01"), res.get("incident_type", "NORMAL"))
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/settings":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                orch.db.save_settings_dict(body)
                orch.settings.update(body)
                for tr in orch.trackers.values():
                    if "ocr_confidence_threshold" in body:
                        tr.plate_consensus.min_conf = float(body["ocr_confidence_threshold"])
                    if "entry_confirm_frames" in body:
                        tr.plate_consensus.min_frames = max(1, int(body["entry_confirm_frames"]))
                orch.db.log_audit(user["username"], user["role"], "UPDATE_SETTINGS", "system", json.dumps(body, ensure_ascii=False))
                orch.bump_version()
                return self._send_json(200, {"ok": True, "settings": orch.settings})

            if path == "/api/admin/training/shadow-mode":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                orch.shadow_mode = bool(body.get("enabled", True))
                orch.db.save_settings_dict({"shadow_mode": orch.shadow_mode})
                orch.db.log_audit(user["username"], user["role"], "SHADOW_MODE", "ai_engine", str(orch.shadow_mode))
                orch.bump_version()
                return self._send_json(200, {"ok": True, "shadow_mode": orch.shadow_mode})

            if path == "/api/admin/training/run":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.training_mgr.start_job(body.get("job", ""), body.get("params"))
                if res.get("ok"):
                    orch.db.log_audit(user["username"], user["role"], "TRAINING_RUN", body.get("job", ""), f"pid={res.get('pid')}")
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/training/stop":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.training_mgr.stop_job()
                if res.get("ok"):
                    orch.db.log_audit(user["username"], user["role"], "TRAINING_STOP", res.get("stopped_job", ""), "Stopped")
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/admin/training/deploy":
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                res = orch.training_mgr.deploy_approved_detector(vision_engine=orch.vision)
                if res.get("ok"):
                    orch.db.log_audit(user["username"], user["role"], "TRAINING_DEPLOY", "models/bien_so.onnx", ",".join(res["deployed"]))
                    orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            # ---- ESP32 Hardware Endpoints (Device/Admin only; block USER tokens) ----
            if path in ("/api/esp32/heartbeat", "/api/esp32/telemetry", "/api/esp32/ack"):
                tok = self._extract_token()
                if tok:
                    u = orch.auth.authenticate_token(tok)
                    if not u or u["role"] != "ADMIN":
                        return self._send_json(403, {"ok": False, "error": "User không được phép gọi API phần cứng"})

            if path == "/api/esp32/heartbeat":
                orch.esp32.record_heartbeat(
                    gate_healthy=bool(body.get("gate_healthy", True)),
                    relay_health=body.get("relay_health"),
                    ip_address=body.get("ip_address"),
                    wifi_connected=body.get("wifi_connected"),
                    mqtt_connected=body.get("mqtt_connected"),
                    firmware_version=body.get("firmware_version"),
                )
                orch.bump_version()
                return self._send_json(200, {"ok": True, "esp32": orch.esp32.get_status()})

            if path == "/api/esp32/telemetry":
                res = orch.ingest_safety_telemetry(
                    slot_id=body.get("slot_id", "P01"),
                    fire_detected=bool(body.get("fire_detected", False)),
                    smoke_ppm=float(body.get("smoke_ppm", 0.0)),
                    co_ppm=float(body.get("co_ppm", 0.0)),
                    ev_electrical_fault=bool(body.get("ev_electrical_fault", False)),
                    sensor_online=bool(body.get("sensor_online", True)),
                )
                return self._send_json(200 if res.get("ok") else 400, res)

            if path == "/api/esp32/ack":
                res = orch.esp32.ack_command(
                    command_id=body.get("command_id", ""),
                    success=bool(body.get("success", True)),
                    detail=body.get("detail", ""),
                )
                orch.bump_version()
                return self._send_json(200 if res.get("ok") else 400, res)

            # ---- Camera Controls (ADMIN ONLY) ----
            if path.startswith("/api/camera/") and path.endswith("/start"):
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                cam_id = path.split("/")[3]
                cam = orch.cameras.get(cam_id)
                if not cam:
                    return self._send_json(404, {"error": "Camera không tồn tại"})
                src = body.get("source", 0)
                if isinstance(src, str) and src.isdigit():
                    src = int(src)
                cam.start_capture(src)
                orch.db.log_audit(user["username"], user["role"], "START_CAMERA", cam_id, str(src))
                orch.bump_version()
                return self._send_json(200, {"ok": True, "camera_id": cam_id, "source": src})

            if path.startswith("/api/camera/") and path.endswith("/process-image"):
                user = self._require_user(required_role="ADMIN")
                if not user:
                    return
                cam_id = path.split("/")[3]
                if cam_id not in orch.cameras:
                    return self._send_json(404, {"error": "Camera không tồn tại"})
                b64 = body.get("image_base64", "")
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                try:
                    raw_bytes = base64.b64decode(b64)
                    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
                    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                    if frame is None:
                        raise ValueError("Không giải mã được ảnh")
                except Exception as e:
                    return self._send_json(400, {"ok": False, "error": f"Ảnh không hợp lệ: {e}"})

                repeat = max(1, min(5, int(body.get("confirm_frames", 1))))
                res = {}
                for _ in range(repeat):
                    if cam_id == "GATE_IN":
                        res = orch.process_gate_in_frame(frame)
                    elif cam_id == "GATE_OUT":
                        res = orch.process_gate_out_frame(frame, vehicle_left_slot_confirmed=bool(body.get("vehicle_left_slot_confirmed", True)))
                    else:
                        res = orch.process_parking_lot_frame(frame)
                orch.bump_version()
                return self._send_json(200, res)

            return self._send_json(404, {"error": "Endpoint not found"})

    return SmartParkingHandler


def run_server(host: str = "127.0.0.1", port: int = 8080, db_path: str = None):
    orch = SmartParkingOrchestrator(db_path=db_path)
    handler = make_handler(orch)
    server = ThreadingHTTPServer((host, port), handler)
    print(f"Smart Parking Server dang chay tai http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for cam in orch.cameras.values():
            cam.stop_capture()
        server.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="CK-HTTM Smart Inspection Parking Server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    run_server(host=args.host, port=args.port)
