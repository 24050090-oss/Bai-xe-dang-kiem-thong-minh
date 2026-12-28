import React, { useState } from 'react';
import { Car, Eye, EyeOff, Lock } from 'lucide-react';
import { apiFetch, setStoredToken } from '../api';
import { Button, Modal } from './ui';
import { UserInfo } from '../types';

export const AdminLogin: React.FC<{ onSuccess: (user: UserInfo) => void }> = ({ onSuccess }) => {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPass, setShowPass] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [forgotOpen, setForgotOpen] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    if (!username.trim() || !password) {
      setError('Vui lòng nhập đầy đủ tài khoản và mật khẩu.');
      return;
    }
    setLoading(true);
    try {
      const res = await apiFetch<{ ok: boolean; token: string; user: UserInfo }>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username: username.trim(), password, expected_role: 'ADMIN' }),
      });
      setStoredToken(res.token);
      onSuccess(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Đăng nhập thất bại');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-white flex flex-col items-center justify-center p-6">
      <div className="w-full max-w-[380px]">
        <div className="flex items-center gap-3 mb-7">
          <div className="w-10 h-10 rounded-[8px] bg-[#14263D] text-white flex items-center justify-center">
            <Car className="w-5 h-5" />
          </div>
          <div>
            <div className="text-base font-bold text-[#14263D]">CK-HTTM Admin Portal</div>
            <div className="text-xs text-[#64748B]">Hệ thống bãi đỗ xe đăng kiểm</div>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="border border-[#E2E8F0] rounded-[10px] p-6 bg-white space-y-4">
          <div className="flex items-center gap-2 mb-1">
            <Lock className="w-4 h-4 text-[#14263D]" />
            <h1 className="text-base font-semibold text-[#172033]">Đăng nhập quản trị</h1>
          </div>

          {error && (
            <div className="px-3 py-2 rounded-[6px] bg-red-50 border border-red-200 text-xs text-[#DC2626]">
              {error}
            </div>
          )}

          <div>
            <label className="block text-xs font-medium text-[#172033] mb-1.5">Tài khoản quản trị</label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="admin"
              className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0] text-sm focus:outline-none focus:border-[#14263D]"
              autoComplete="username"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-[#172033] mb-1.5">Mật khẩu</label>
            <div className="relative">
              <input
                type={showPass ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Nhập mật khẩu"
                className="w-full h-10 pl-3 pr-10 rounded-[8px] border border-[#E2E8F0] text-sm focus:outline-none focus:border-[#14263D]"
                autoComplete="current-password"
              />
              <button
                type="button"
                onClick={() => setShowPass(!showPass)}
                className="absolute right-2.5 top-2.5 text-[#64748B] hover:text-[#172033]"
                aria-label="Hiện/ẩn mật khẩu"
              >
                {showPass ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          <div className="flex items-center justify-between text-xs">
            <button type="button" onClick={() => setForgotOpen(true)} className="text-[#2563EB] hover:underline">
              Quên mật khẩu?
            </button>
          </div>

          <Button type="submit" variant="primary" className="w-full h-10 text-sm" disabled={loading}>
            {loading ? 'Đang xác thực...' : 'Đăng nhập'}
          </Button>
        </form>
      </div>

      <Modal open={forgotOpen} title="Khôi phục mật khẩu quản trị" onClose={() => setForgotOpen(false)}>
        <p className="text-xs text-[#64748B] leading-relaxed">
          Vì lý do bảo mật, tài khoản quản trị không hỗ trợ đặt lại trực tuyến. Vui lòng liên hệ quản trị viên hệ thống để đặt lại qua biến môi trường <code>CKHTTM_ADMIN_PASS</code> trên máy chủ.
        </p>
      </Modal>
    </div>
  );
};
