import React, { useCallback, useEffect, useState } from 'react';
import { Bell, Car, History, Home, SquareParking, User } from 'lucide-react';
import { getUserToken, setUserToken, userApi, userRealtimeUrl } from './api';
import { UserInfo, UserSnapshot } from './types';
import { UserAuth } from './components/UserAuth';
import {
  AccountView,
  HistoryView,
  HomeView,
  LotView,
  MyVehiclesView,
  NotificationsView,
  RegisterVehicleView,
} from './pages/UserPages';

const MAIN_TABS = [
  { id: 'home', label: 'Trang chủ', icon: Home },
  { id: 'lot', label: 'Bãi xe', icon: SquareParking },
  { id: 'vehicles', label: 'Phương tiện', icon: Car },
  { id: 'history', label: 'Lịch sử', icon: History },
  { id: 'account', label: 'Tài khoản', icon: User },
];

export default function App() {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [checking, setChecking] = useState(true);
  const [tab, setTab] = useState('home');
  const [snap, setSnap] = useState<UserSnapshot | null>(null);
  const [offline, setOffline] = useState(false);
  const [toasts, setToasts] = useState<Array<{ id: number; msg: string; type: string }>>([]);

  const notify = useCallback((msg: string, type: 'success' | 'error' | 'info' = 'info') => {
    const id = Date.now() + Math.random();
    setToasts((p) => [...p, { id, msg, type }]);
    setTimeout(() => setToasts((p) => p.filter((x) => x.id !== id)), 3200);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const s = await userApi<UserSnapshot>('/api/user/snapshot');
      setSnap(s);
      setOffline(false);
    } catch {
      setOffline(true);
    }
  }, []);

  useEffect(() => {
    async function init() {
      if (!getUserToken()) {
        setChecking(false);
        return;
      }
      try {
        const res = await userApi<{ ok: boolean; user: UserInfo }>('/api/auth/me');
        setUser(res.user);
      } catch {
        setUserToken('');
      } finally {
        setChecking(false);
      }
    }
    init();
  }, []);

  useEffect(() => {
    if (!user) return;
    refresh();
    const es = new EventSource(userRealtimeUrl());
    es.onmessage = (evt) => {
      try {
        setSnap(JSON.parse(evt.data) as UserSnapshot);
        setOffline(false);
      } catch {
        // ignore
      }
    };
    es.onerror = () => setOffline(true);
    return () => es.close();
  }, [user, refresh]);

  async function markRead(notifId: string) {
    await userApi('/api/user/notifications/read', {
      method: 'POST',
      body: JSON.stringify({ notif_id: notifId }),
    });
    refresh();
  }

  async function markAllRead() {
    await userApi('/api/user/notifications/read-all', { method: 'POST', body: '{}' });
    notify('Đã đánh dấu tất cả thông báo là đã đọc', 'success');
    refresh();
  }

  async function logout() {
    try {
      await userApi('/api/auth/logout', { method: 'POST' });
    } catch {
      // ignore
    }
    setUserToken('');
    setUser(null);
    setSnap(null);
  }

  if (checking) {
    return <div className="min-h-screen bg-white flex items-center justify-center text-xs text-[#64748B]">Đang tải...</div>;
  }

  if (!user) {
    return <UserAuth onSuccess={(u) => setUser(u)} />;
  }

  return (
    <div className="min-h-screen bg-white text-[#172033] flex flex-col pb-16 md:pb-0">
      <header className="h-14 px-4 md:px-8 bg-[#14263D] text-white flex items-center justify-between">
        <div className="flex items-center gap-2.5 font-semibold text-sm">
          <Car className="w-5 h-5" />
          <span>CK-HTTM</span>
        </div>

        <nav className="hidden md:flex items-center gap-1">
          {MAIN_TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`px-3.5 py-1.5 rounded-[8px] text-xs font-medium transition-colors ${
                tab === t.id ? 'bg-[#2563EB] text-white' : 'text-slate-200 hover:bg-[#0F1C30]'
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>

        <button
          onClick={() => setTab('notifications')}
          className="relative p-2 rounded-[8px] hover:bg-[#0F1C30]"
          aria-label="Thông báo"
        >
          <Bell className="w-4 h-4" />
          {(snap?.unread_count || 0) > 0 && (
            <span className="absolute top-1 right-1 w-3.5 h-3.5 rounded-full bg-[#DC2626] text-[9px] flex items-center justify-center tabular">
              {snap?.unread_count}
            </span>
          )}
        </button>
      </header>

      {offline && (
        <div className="px-4 py-2 bg-red-50 border-b border-red-200 text-xs text-[#DC2626] text-center">
          Mất kết nối máy chủ. Đang thử kết nối lại...
        </div>
      )}

      <main className="flex-1 w-full max-w-5xl mx-auto px-4 md:px-8 py-5">
        {!snap ? (
          <div className="space-y-3 animate-pulse">
            <div className="h-24 bg-[#F5F7FA] border border-[#E2E8F0] rounded-[10px]" />
            <div className="h-40 bg-[#F5F7FA] border border-[#E2E8F0] rounded-[10px]" />
          </div>
        ) : tab === 'home' ? (
          <HomeView snap={snap} onGo={setTab} />
        ) : tab === 'lot' ? (
          <LotView snap={snap} />
        ) : tab === 'register' ? (
          <RegisterVehicleView user={user} notify={notify} onCreated={() => { refresh(); setTab('vehicles'); }} />
        ) : tab === 'vehicles' ? (
          <MyVehiclesView snap={snap} notify={notify} onAdd={() => setTab('register')} onRefresh={refresh} />
        ) : tab === 'history' ? (
          <HistoryView snap={snap} />
        ) : tab === 'notifications' ? (
          <NotificationsView items={snap.notifications} onRead={markRead} onReadAll={markAllRead} />
        ) : (
          <AccountView user={user} notify={notify} onUpdated={setUser} onLogout={logout} />
        )}
      </main>

      <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-white border-t border-[#E2E8F0] grid grid-cols-5 pb-safe z-40">
        {MAIN_TABS.map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`flex flex-col items-center justify-center py-2 text-[11px] font-medium ${
                active ? 'text-[#14263D] font-semibold' : 'text-[#64748B]'
              }`}
            >
              <Icon className="w-4 h-4 mb-0.5" />
              <span>{t.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="fixed bottom-16 md:bottom-4 right-4 z-50 space-y-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`px-3.5 py-2 rounded-[8px] border text-xs font-medium bg-white ${
              t.type === 'error' ? 'border-red-300 text-[#DC2626]' : 'border-emerald-300 text-[#059669]'
            }`}
          >
            {t.msg}
          </div>
        ))}
      </div>
    </div>
  );
}
