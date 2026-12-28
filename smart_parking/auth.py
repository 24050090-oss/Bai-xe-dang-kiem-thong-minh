# -*- coding: utf-8 -*-
"""
Module Xác thực & Phân quyền RBAC (Mục 11):
  - Băm mật khẩu bằng PBKDF2-HMAC-SHA256 + salt ngẫu nhiên (không lưu văn bản thuần).
  - Quản lý phiên đăng nhập bằng token ngẫu nhiên trong SQLite (`auth_sessions`).
  - Phân tách tuyệt đối quyền ADMIN và USER ở Backend.
"""

import hashlib
import hmac
import os
import secrets
import time
import uuid
from typing import Any, Dict, Optional

from smart_parking.db import Database, utc_now_iso


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000)
    return f"pbkdf2_sha256$120000${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, iters, salt_hex, expected_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


class AuthService:
    def __init__(self, db: Database, session_ttl_sec: int = 86400 * 7):
        self.db = db
        self.session_ttl_sec = int(session_ttl_sec)
        self._bootstrap_default_accounts()

    def _bootstrap_default_accounts(self):
        admin_pass = os.environ.get("CKHTTM_ADMIN_PASS", "Admin@2026!")
        user_pass = os.environ.get("CKHTTM_USER_PASS", "User@2026!")
        now = utc_now_iso()
        with self.db.transaction() as conn:
            has_admin = conn.execute("SELECT 1 FROM users WHERE role = 'ADMIN' LIMIT 1").fetchone()
            if not has_admin:
                conn.execute(
                    """
                    INSERT INTO users (user_id, username, full_name, phone, email, password_hash, role, notify_enabled, created_at)
                    VALUES (?, 'admin', 'Quản trị viên Hệ thống', '0900000001', 'admin@ckhttm.local', ?, 'ADMIN', 1, ?)
                    """,
                    (f"USR-{uuid.uuid4().hex[:10].upper()}", hash_password(admin_pass), now),
                )
            has_user = conn.execute("SELECT 1 FROM users WHERE username = '0912345678' LIMIT 1").fetchone()
            if not has_user:
                conn.execute(
                    """
                    INSERT INTO users (user_id, username, full_name, phone, email, password_hash, role, notify_enabled, created_at)
                    VALUES (?, '0912345678', 'Nguyễn Văn Minh', '0912345678', 'minh@example.com', ?, 'USER', 1, ?)
                    """,
                    (f"USR-{uuid.uuid4().hex[:10].upper()}", hash_password(user_pass), now),
                )

    def register_user(self, username: str, password: str, full_name: str, phone: str = "", email: str = "") -> Dict[str, Any]:
        uname = (username or "").strip().lower()
        if len(uname) < 3:
            raise ValueError("Tên đăng nhập / SĐT phải từ 3 ký tự trở lên")
        if len(password or "") < 6:
            raise ValueError("Mật khẩu phải từ 6 ký tự trở lên")
        if not (full_name or "").strip():
            raise ValueError("Họ tên không được để trống")

        uid = f"USR-{uuid.uuid4().hex[:10].upper()}"
        now = utc_now_iso()
        with self.db.transaction() as conn:
            exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (uname,)).fetchone()
            if exists:
                raise ValueError("Tài khoản đã tồn tại")
            conn.execute(
                """
                INSERT INTO users (user_id, username, full_name, phone, email, password_hash, role, notify_enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'USER', 1, ?)
                """,
                (uid, uname, full_name.strip(), phone.strip() or uname, email.strip(), hash_password(password), now),
            )
            row = conn.execute(
                "SELECT user_id, username, full_name, phone, email, role, notify_enabled, created_at FROM users WHERE user_id = ?",
                (uid,),
            ).fetchone()
        return dict(row)

    def login(self, username: str, password: str, expected_role: Optional[str] = None) -> Optional[Dict[str, Any]]:
        uname = (username or "").strip().lower()
        with self.db.read_conn() as conn:
            user = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
        if not user or not verify_password(password or "", user["password_hash"]):
            return None
        if expected_role and user["role"] != expected_role:
            return None

        token = secrets.token_urlsafe(32)
        now_ts = time.time()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO auth_sessions (token, user_id, role, issued_at, expires_at) VALUES (?, ?, ?, ?, ?)",
                (token, user["user_id"], user["role"], now_ts, now_ts + self.session_ttl_sec),
            )
        return {
            "token": token,
            "user": {
                "user_id": user["user_id"],
                "username": user["username"],
                "full_name": user["full_name"],
                "phone": user["phone"],
                "email": user["email"],
                "role": user["role"],
                "notify_enabled": bool(user["notify_enabled"]),
            },
        }

    def authenticate_token(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        now_ts = time.time()
        with self.db.read_conn() as conn:
            row = conn.execute(
                """
                SELECT s.token, s.expires_at, u.user_id, u.username, u.full_name, u.phone, u.email, u.role, u.notify_enabled
                FROM auth_sessions s
                JOIN users u ON s.user_id = u.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
        if not row or float(row["expires_at"]) < now_ts:
            return None
        return {
            "user_id": row["user_id"],
            "username": row["username"],
            "full_name": row["full_name"],
            "phone": row["phone"],
            "email": row["email"],
            "role": row["role"],
            "notify_enabled": bool(row["notify_enabled"]),
        }

    def logout(self, token: str):
        if not token:
            return
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM auth_sessions WHERE token = ?", (token,))

    def update_profile(self, user_id: str, full_name: str, phone: str, email: str, notify_enabled: bool) -> Dict[str, Any]:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE users SET full_name = ?, phone = ?, email = ?, notify_enabled = ? WHERE user_id = ?",
                (full_name.strip(), phone.strip(), email.strip(), 1 if notify_enabled else 0, user_id),
            )
            row = conn.execute(
                "SELECT user_id, username, full_name, phone, email, role, notify_enabled FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return dict(row)

    def change_password(self, user_id: str, old_password: str, new_password: str) -> tuple[bool, str]:
        if len(new_password or "") < 6:
            return False, "Mật khẩu mới phải từ 6 ký tự trở lên"
        with self.db.read_conn() as conn:
            user = conn.execute("SELECT password_hash FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not user or not verify_password(old_password or "", user["password_hash"]):
            return False, "Mật khẩu hiện tại không đúng"
        with self.db.transaction() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE user_id = ?", (hash_password(new_password), user_id))
        return True, "Đổi mật khẩu thành công"
