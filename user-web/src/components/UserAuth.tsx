import React, { useState } from 'react';
import { Car, Eye, EyeOff } from 'lucide-react';
import { setUserToken, userApi } from '../api';
import { UserInfo } from '../types';

export const UserAuth: React.FC<{ onSuccess: (u: UserInfo) => void }> = ({ onSuccess }) => {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [showPass, setShowPass] = useState(false);
  const [showForgot, setShowForgot] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    if (!username.trim() || !password) {
      setError('Vui lòng nhập đầy đủ thông tin đăng nhập.');
      return;
    }
    setLoading(true);
    try {
      if (mode === 'register') {
        await userApi('/api/auth/register', {
          method: 'POST',
          body: JSON.stringify({
            username: username.trim(),
            password,
            full_name: fullName.trim(),
            phone: username.trim(),
            email: email.trim(),
          }),
        });
      }
      const res = await userApi<{ ok: boolean; token: string; user: UserInfo }>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username: username.trim(), password, expected_role: 'USER' }),
      });
      setUserToken(res.token);
      onSuccess(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Thao tác thất bại');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-white flex flex-col items-center justify-center p-5">
      <div className="w-full max-w-[380px]">
        <div className="flex items-center gap-3 mb-7">
          <div className="w-10 h-10 rounded-[8px] bg-[#14263D] text-white flex items-center justify-center">
            <Car className="w-5 h-5" />
          </div>
          <div>
            <div className="text-base font-bold text-[#14263D]">CK-HTTM User Portal</div>
            <div className="text-xs text-[#64748B]">Cổng thông tin chủ phương tiện</div>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="border border-[#E2E8F0] rounded-[10px] p-5 bg-white space-y-4">
          <div className="flex items-center justify-between">
            <h1 className="text-base font-semibold text-[#172033]">
              {mode === 'login' ? 'Đăng nhập' : 'Tạo tài khoản chủ xe'}
            </h1>
            <button
              type="button"
              onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); }}
              className="text-xs text-[#2563EB] font-medium hover:underline"
            >
              {mode === 'login' ? 'Đăng ký mới' : 'Đã có tài khoản'}
            </button>
          </div>

          {error && (
            <div className="px-3 py-2 rounded-[6px] bg-red-50 border border-red-200 text-xs text-[#DC2626]">
              {error}
            </div>
          )}

          {mode === 'register' && (
            <>
              <div>
                <label className="block text-xs font-medium mb-1">Họ và tên</label>
                <input
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Nguyễn Văn A"
                  className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0] text-sm focus:outline-none focus:border-[#14263D]"
                />
              </div>
              <div>
                <label className="block text-xs font-medium mb-1">Email</label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="chuxe@example.com"
                  className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0] text-sm focus:outline-none focus:border-[#14263D]"
                />
              </div>
            </>
          )}

          <div>
            <label className="block text-xs font-medium mb-1">Số điện thoại / Tài khoản</label>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="0912345678"
              className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0] text-sm focus:outline-none focus:border-[#14263D]"
              autoComplete="username"
            />
          </div>

          <div>
            <label className="block text-xs font-medium mb-1">Mật khẩu</label>
            <div className="relative">
              <input
                type={showPass ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Tối thiểu 6 ký tự"
                className="w-full h-10 pl-3 pr-10 rounded-[8px] border border-[#E2E8F0] text-sm focus:outline-none focus:border-[#14263D]"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              />
              <button
                type="button"
                onClick={() => setShowPass(!showPass)}
                className="absolute right-2.5 top-2.5 text-[#64748B]"
                aria-label="Hiện/ẩn mật khẩu"
              >
                {showPass ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          {mode === 'login' && (
            <div className="flex justify-end">
              <button type="button" onClick={() => setShowForgot(!showForgot)} className="text-xs text-[#2563EB] hover:underline">
                Quên mật khẩu?
              </button>
            </div>
          )}

          {showForgot && (
            <div className="p-2.5 rounded-[6px] bg-[#F5F7FA] border border-[#E2E8F0] text-xs text-[#64748B]">
              Vui lòng liên hệ quầy đăng kiểm hoặc quản trị viên để cấp lại mật khẩu cho tài khoản của bạn.
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full h-10 rounded-[8px] bg-[#14263D] hover:bg-[#0F1C30] text-white text-sm font-medium transition-colors"
          >
            {loading ? 'Đang xử lý...' : mode === 'login' ? 'Đăng nhập' : 'Tạo tài khoản'}
          </button>
        </form>
      </div>
    </div>
  );
};
