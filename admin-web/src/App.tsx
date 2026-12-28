import React, { useCallback, useEffect, useState } from 'react';
import {
  BarChart3,
  Bell,
  Camera,
  Car,
  ClipboardCheck,
  Cpu,
  FileCheck2,
  Grid,
  History,
  LayoutDashboard,
  ListOrdered,
  LogOut,
  Menu,
  Settings,
  ShieldAlert,
  Sparkles,
  WifiOff,
  Zap,
} from 'lucide-react';
import { apiFetch, getStoredToken, realtimeStreamUrl, setStoredToken } from './api';
import { AdminSnapshot, UserInfo } from './types';
import { AdminLogin } from './components/AdminLogin';
import { SkeletonGrid, ToastContainer, ToastItem } from './components/ui';
import { CamerasPage, OverviewPage } from './pages/OverviewAndCameras';
import { ChargerPage, HistoryPage, QueuePage, SlotsPage } from './pages/OperationsPages';
import { InspectionsPage, RegistrationsPage, VehiclesPage } from './pages/VehiclesAndInspections';
import { Esp32Page, ReportsPage, SafetyPage, SettingsPage } from './pages/SafetyEspReportsSettings';
import { TrainingCenterPage } from './pages/TrainingCenterPage';

const NAV_ITEMS = [
  { id: 'overview', label: 'Tổng quan', icon: LayoutDashboard },
  { id: 'cameras', label: 'Camera AI', icon: Camera },
  { id: 'slots', label: 'Quản lý ô đỗ', icon: Grid },
  { id: 'vehicles', label: 'Quản lý phương tiện', icon: Car },
  { id: 'registrations', label: 'Đăng ký phương tiện', icon: FileCheck2 },
  { id: 'inspections', label: 'Quản lý đăng kiểm', icon: ClipboardCheck },
  { id: 'charger', label: 'Trạm sạc', icon: Zap },
  { id: 'queue', label: 'Hàng chờ', icon: ListOrdered },
  { id: 'history', label: 'Lịch sử ra vào', icon: History },
  { id: 'safety', label: 'Cảnh báo an toàn', icon: ShieldAlert },
  { id: 'esp32', label: 'Thiết bị ESP32-S3', icon: Cpu },
  { id: 'ai_training', label: 'AI Training Center', icon: Sparkles },
  { id: 'reports', label: 'Báo cáo thống kê', icon: BarChart3 },
  { id: 'settings', label: 'Cài đặt', icon: Settings },
];

export default function App() {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [tab, setTab] = useState('overview');
  const [collapsed, setCollapsed] = useState(false);
  const [snapshot, setSnapshot] = useState<AdminSnapshot | null>(null);
  const [offline, setOffline] = useState(false);
  const [clock, setClock] = useState('');
  const [bust, setBust] = useState(Date.now());
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [espKeepalive, setEspKeepalive] = useState(false);

  const notify = useCallback((message: string, type: 'success' | 'error' | 'info' = 'info') => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => setToasts((prev) => prev.filter((x) => x.id !== id)), 3500);
  }, []);

  const loadSnapshot = useCallback(async () => {
    try {
      const data = await apiFetch<AdminSnapshot>('/api/snapshot');
      setSnapshot(data);
      setOffline(false);
      setBust(Date.now());
    } catch {
      setOffline(true);
    }
  }, []);

  useEffect(() => {
    const t = setInterval(() => {
      setClock(new Date().toLocaleString('vi-VN', { hour12: false }));
    }, 1000);
    setClock(new Date().toLocaleString('vi-VN', { hour12: false }));
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    async function initAuth() {
      if (!getStoredToken()) {
        setCheckingAuth(false);
        return;
      }
      try {
        const res = await apiFetch<{ ok: boolean; user: UserInfo }>('/api/auth/me');
        if (res.user.role === 'ADMIN') {
          setUser(res.user);
        } else {
          setStoredToken('');
        }
      } catch {
        setStoredToken('');
      } finally {
        setCheckingAuth(false);
      }
    }
    initAuth();
  }, []);

  useEffect(() => {
    if (!user) return;
    loadSnapshot();
    const es = new EventSource(realtimeStreamUrl());
    es.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data) as AdminSnapshot;
        setSnapshot(data);
        setOffline(false);
        setBust(Date.now());
      } catch {
        // ignore parse errors
      }
    };
    es.onerror = () => setOffline(true);
    return () => es.close();
  }, [user, loadSnapshot]);

  useEffect(() => {
    if (!user || !espKeepalive) return;
    const send = () =>
      apiFetch('/api/admin/esp32/simulate-heartbeat', {
        method: 'POST',
        body: JSON.stringify({ gate_healthy: true, mqtt_connected: true }),
      }).catch(() => undefined);
    send();
    const id = setInterval(send, 4000);
    return () => clearInterval(id);
  }, [user, espKeepalive]);

  async function handleLogout() {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' });
    } catch {
      // ignore
    }
    setStoredToken('');
    setUser(null);
    setSnapshot(null);
  }

  if (checkingAuth) {
    return <div className="min-h-screen bg-white flex items-center justify-center text-xs text-[#64748B]">Đang kiểm tra phiên đăng nhập...</div>;
  }

  if (!user) {
    return <AdminLogin onSuccess={(u) => setUser(u)} />;
  }

  const currentNav = NAV_ITEMS.find((n) => n.id === tab) || NAV_ITEMS[0];

  return (
    <div className="min-h-screen flex bg-white text-[#172033]">
      <aside className={`${collapsed ? 'w-16' : 'w-60'} bg-[#14263D] text-white flex flex-col shrink-0 transition-all duration-200`}>
        <div className="h-14 px-4 flex items-center justify-between border-b border-white/10">
          {!collapsed && <span className="text-sm font-bold tracking-tight">CK-HTTM ADMIN</span>}
          <button onClick={() => setCollapsed(!collapsed)} className="p-1.5 rounded-[6px] hover:bg-[#0F1C30]" aria-label="Thu gọn thanh điều hướng">
            <Menu className="w-4 h-4" />
          </button>
        </div>

        <nav className="flex-1 py-3 px-2 space-y-1 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setTab(item.id)}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-[8px] text-xs font-medium ${
                  active ? 'bg-[#2563EB] text-white' : 'text-slate-300 hover:bg-[#0F1C30] hover:text-white'
                }`}
                title={collapsed ? item.label : undefined}
              >
                <Icon className="w-4 h-4 shrink-0" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </button>
            );
          })}
        </nav>

        <div className="p-3 border-t border-white/10 space-y-1">
          {!collapsed && <div className="px-2 py-1 text-xs text-slate-300 truncate">{user.full_name}</div>}
          <button
            onClick={handleLogout}
            className="w-full flex items-center gap-3 px-3 py-2 rounded-[8px] text-xs text-slate-300 hover:bg-[#0F1C30] hover:text-white"
          >
            <LogOut className="w-4 h-4 shrink-0" />
            {!collapsed && <span>Đăng xuất</span>}
          </button>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0 bg-white">
        <header className="h-14 px-4 sm:px-6 border-b border-[#E2E8F0] flex items-center justify-between gap-3 bg-white">
          <h1 className="text-base font-semibold text-[#172033] truncate">{currentNav.label}</h1>
          <div className="flex items-center gap-3 sm:gap-4 text-xs shrink-0">
            <span className="hidden md:inline text-[#64748B] tabular">{clock}</span>
            <span className={`flex items-center gap-1.5 font-medium ${offline ? 'text-[#DC2626]' : 'text-[#059669]'}`}>
              <span className={`w-2 h-2 rounded-full ${offline ? 'bg-[#DC2626]' : 'bg-[#059669]'}`} />
              {offline ? 'Mất kết nối' : 'Kết nối ổn định'}
            </span>
            <button
              onClick={() => setTab('safety')}
              className="relative p-1.5 rounded-[6px] border border-[#E2E8F0] hover:bg-[#F5F7FA]"
              aria-label="Thông báo cảnh báo"
            >
              <Bell className="w-4 h-4 text-[#172033]" />
              {(snapshot?.open_safety_count || 0) > 0 && (
                <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-[#DC2626] text-white text-[10px] flex items-center justify-center tabular">
                  {snapshot?.open_safety_count}
                </span>
              )}
            </button>
            <span className="hidden sm:inline px-2.5 py-1 rounded-[6px] bg-[#F5F7FA] border border-[#E2E8F0] font-medium text-[#14263D]">
              {user.username}
            </span>
          </div>
        </header>

        {offline && (
          <div className="px-6 py-2 bg-red-50 border-b border-red-200 text-xs text-[#DC2626] flex items-center gap-2">
            <WifiOff className="w-4 h-4" />
            <span>Mất kết nối tới Backend API. Hệ thống đang thử kết nối lại tự động.</span>
          </div>
        )}

        <main className="flex-1 p-4 sm:p-6 bg-white overflow-x-hidden">
          {!snapshot ? (
            <SkeletonGrid />
          ) : tab === 'overview' ? (
            <OverviewPage snapshot={snapshot} onNavigate={setTab} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'cameras' ? (
            <CamerasPage snapshot={snapshot} bust={bust} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'slots' ? (
            <SlotsPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'vehicles' ? (
            <VehiclesPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'registrations' ? (
            <RegistrationsPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'inspections' ? (
            <InspectionsPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'charger' ? (
            <ChargerPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'queue' ? (
            <QueuePage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'history' ? (
            <HistoryPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'safety' ? (
            <SafetyPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'esp32' ? (
            <Esp32Page
              snapshot={snapshot}
              notify={notify}
              onRefresh={loadSnapshot}
              keepalive={espKeepalive}
              onToggleKeepalive={() => setEspKeepalive((v) => !v)}
            />
          ) : tab === 'ai_training' ? (
            <TrainingCenterPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          ) : tab === 'reports' ? (
            <ReportsPage snapshot={snapshot} />
          ) : (
            <SettingsPage snapshot={snapshot} notify={notify} onRefresh={loadSnapshot} />
          )}
        </main>
      </div>

      <ToastContainer toasts={toasts} onRemove={(id) => setToasts((prev) => prev.filter((x) => x.id !== id))} />
    </div>
  );
}
