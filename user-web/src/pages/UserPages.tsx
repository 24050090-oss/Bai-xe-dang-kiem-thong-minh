import React, { useEffect, useState } from 'react';
import { userApi } from '../api';
import { AnonSlot, UserInfo, UserNotification, UserSession, UserSnapshot, UserVehicle } from '../types';

const FUEL_VI: Record<string, string> = {
  GASOLINE: 'Xe xăng',
  DIESEL: 'Xe dầu',
  ELECTRIC: 'Xe điện',
  UNKNOWN: 'Chưa xác định',
};

const REG_STATUS_VI: Record<string, { label: string; color: string }> = {
  PENDING: { label: 'Chờ duyệt', color: 'text-[#D97706]' },
  ACTIVE: { label: 'Đã xác minh', color: 'text-[#059669]' },
  REJECTED: { label: 'Bị từ chối', color: 'text-[#DC2626]' },
  NEEDS_INFO: { label: 'Cần bổ sung', color: 'text-[#2563EB]' },
  LOCKED: { label: 'Đã khóa', color: 'text-[#64748B]' },
};

function calcDuration(entry: string, exit: string): string {
  try {
    const t1 = new Date(entry.replace(' ', 'T')).getTime();
    const t2 = exit ? new Date(exit.replace(' ', 'T')).getTime() : Date.now();
    const mins = Math.max(0, Math.round((t2 - t1) / 60000));
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    return h > 0 ? `${h} giờ ${m} phút` : `${m} phút`;
  } catch {
    return '—';
  }
}

export const HomeView: React.FC<{
  snap: UserSnapshot;
  onGo: (tab: string) => void;
}> = ({ snap, onGo }) => {
  const mainVeh = snap.vehicles[0];
  const activeSess = snap.sessions.find((s) => ['RESERVED', 'ACTIVE', 'WRONG_SLOT'].includes(s.session_status));

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="border border-[#E2E8F0] rounded-[10px] p-4 bg-white">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-xs text-[#64748B]">Phương tiện đã đăng ký ({snap.vehicles.length})</span>
            {mainVeh && (
              <span className={`text-xs font-semibold ${REG_STATUS_VI[mainVeh.registration_status]?.color || ''}`}>
                {REG_STATUS_VI[mainVeh.registration_status]?.label || mainVeh.registration_status}
              </span>
            )}
          </div>
          {mainVeh ? (
            <>
              <div className="text-xl font-bold text-[#14263D] tabular">{mainVeh.plate_display}</div>
              <div className="text-xs text-[#64748B] mt-1">
                {FUEL_VI[mainVeh.vehicle_type]} · Hạn đăng kiểm: <strong className="text-[#172033] tabular">{mainVeh.inspection_expiry}</strong>
              </div>
            </>
          ) : (
            <div className="text-xs text-[#64748B] py-2">Chưa có phương tiện nào được đăng ký.</div>
          )}
        </div>

        <div className="border border-[#E2E8F0] rounded-[10px] p-4 bg-white">
          <div className="text-xs text-[#64748B] mb-1.5">Trạng thái gửi xe hiện tại</div>
          {activeSess ? (
            <>
              <div className="flex items-baseline justify-between">
                <span className="text-xl font-bold text-[#14263D]">Ô {activeSess.slot_id}</span>
                <span className="text-xs font-medium text-[#2563EB] tabular">{calcDuration(activeSess.entry_time, '')}</span>
              </div>
              <div className="text-xs text-[#64748B] mt-1">
                Biển số {activeSess.plate_display} · Vào lúc {activeSess.entry_time.slice(11, 16)}
              </div>
            </>
          ) : snap.queue_positions.length > 0 ? (
            <>
              <div className="text-xl font-bold text-[#D97706]">Hàng chờ #{snap.queue_positions[0].position}</div>
              <div className="text-xs text-[#64748B] mt-1">
                Xe {snap.queue_positions[0].plate_canonical} ({snap.queue_positions[0].queue_status === 'NOTIFIED' ? 'Đã đến lượt vào cổng' : 'Đang chờ ô trống'})
              </div>
            </>
          ) : (
            <div className="text-sm font-medium text-[#64748B] py-2">Hiện không có xe trong bãi</div>
          )}
        </div>
      </div>

      <div className="border-t border-[#E2E8F0] pt-4 grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        <button onClick={() => onGo('register')} className="h-10 px-3 rounded-[8px] bg-[#14263D] hover:bg-[#0F1C30] text-white text-xs font-medium">
          Đăng ký xe
        </button>
        <button onClick={() => onGo('lot')} className="h-10 px-3 rounded-[8px] border border-[#E2E8F0] bg-white hover:bg-[#F5F7FA] text-xs font-medium">
          Xem bãi đỗ
        </button>
        <button onClick={() => onGo('vehicles')} className="h-10 px-3 rounded-[8px] border border-[#E2E8F0] bg-white hover:bg-[#F5F7FA] text-xs font-medium">
          Xem đăng kiểm
        </button>
        <button onClick={() => onGo('notifications')} className="h-10 px-3 rounded-[8px] border border-[#E2E8F0] bg-white hover:bg-[#F5F7FA] text-xs font-medium">
          Xem thông báo ({snap.unread_count})
        </button>
      </div>

      <div className="border-t border-[#E2E8F0] pt-4">
        <h2 className="text-xs font-semibold text-[#172033] mb-2">Thông báo quan trọng</h2>
        {snap.notifications.length === 0 ? (
          <div className="text-xs text-[#64748B]">Không có thông báo mới.</div>
        ) : (
          <div className="border border-[#E2E8F0] rounded-[8px] divide-y divide-[#E2E8F0] bg-white">
            {snap.notifications.slice(0, 4).map((n) => (
              <div key={n.notif_id} className="px-3.5 py-2.5 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <div className={`font-medium truncate ${n.is_read ? 'text-[#64748B]' : 'text-[#172033]'}`}>{n.title}</div>
                  <div className="text-[11px] text-[#64748B] truncate">{n.message}</div>
                </div>
                <span className="text-[11px] text-[#64748B] tabular shrink-0">{n.created_at.slice(11, 16)}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export const LotView: React.FC<{ snap: UserSnapshot }> = ({ snap }) => {
  const avail = snap.slots.filter((s) => s.status === 'AVAILABLE').length;
  const used = snap.slots.filter((s) => s.status === 'OCCUPIED' || s.status === 'RESERVED').length;
  const fuelSlots = snap.slots.filter((s) => s.slot_id !== 'P04');
  const evSlot = snap.slots.find((s) => s.slot_id === 'P04');

  const slotCard = (s: AnonSlot) => {
    const color =
      s.is_mine ? '#14263D' : s.status === 'AVAILABLE' ? '#059669' : s.status === 'WARNING' || s.status === 'OUT_OF_SERVICE' ? '#DC2626' : '#64748B';
    const label = s.is_mine
      ? `Ô của bạn (${s.my_plate})`
      : s.status === 'AVAILABLE'
      ? 'Còn trống'
      : s.status === 'RESERVED'
      ? 'Đã giữ chỗ'
      : s.status === 'OCCUPIED'
      ? 'Đã có xe (ẩn danh)'
      : 'Tạm ngưng';

    return (
      <div key={s.slot_id} className="border-2 rounded-[10px] p-3.5 bg-white" style={{ borderColor: color }}>
        <div className="flex items-center justify-between">
          <span className="text-sm font-bold text-[#14263D]">{s.slot_id}</span>
          <span className="text-[11px] font-semibold" style={{ color }}>{label}</span>
        </div>
        <div className="text-[11px] text-[#64748B] mt-1">
          {s.slot_id === 'P04' ? 'Khu vực xe điện' : 'Khu vực xe xăng / dầu'}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#E2E8F0] text-xs">
        <span>Còn trống: <strong className="text-[#059669] tabular">{avail} / 4 ô</strong></span>
        <span>Đang sử dụng: <strong className="text-[#14263D] tabular">{used} / 4 ô</strong></span>
        {snap.queue_positions.length > 0 && (
          <span>
            Vị trí hàng chờ: <strong className="text-[#D97706] tabular">#{snap.queue_positions[0].position}</strong>
          </span>
        )}
      </div>

      <div>
        <h2 className="text-xs font-semibold text-[#64748B] mb-2">Khu vực xe xăng / dầu (P01, P02, P03)</h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">{fuelSlots.map(slotCard)}</div>
      </div>

      {evSlot && (
        <div className="border-t border-[#E2E8F0] pt-4">
          <h2 className="text-xs font-semibold text-[#64748B] mb-2">Khu vực xe điện (P04)</h2>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">{slotCard(evSlot)}</div>
        </div>
      )}
    </div>
  );
};

export const RegisterVehicleView: React.FC<{
  user: UserInfo;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onCreated: () => void;
}> = ({ user, notify, onCreated }) => {
  const [form, setForm] = useState({
    plate: '',
    owner_name: user.full_name,
    owner_phone: user.phone,
    brand: '',
    model: '',
    vehicle_type: 'GASOLINE',
    color: '',
    seats: 5,
    inspection_date: new Date().toISOString().slice(0, 10),
    inspection_expiry: new Date(Date.now() + 365 * 86400000).toISOString().slice(0, 10),
    document_note: '',
  });
  const [plateState, setPlateState] = useState<{ valid: boolean; display: string; canonical: string; reason: string } | null>(null);
  const [submitError, setSubmitError] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const raw = form.plate.trim();
    if (!raw) {
      setPlateState(null);
      return;
    }
    const t = setTimeout(async () => {
      try {
        const res = await userApi<{ valid: boolean; is_car: boolean; display: string; canonical: string; reason: string }>(
          '/api/plate/normalize',
          { method: 'POST', body: JSON.stringify({ plate: raw, allow_ocr_fix: false }) }
        );
        setPlateState({ valid: res.valid && res.is_car, display: res.display, canonical: res.canonical, reason: res.reason });
      } catch {
        // ignore
      }
    }, 200);
    return () => clearTimeout(t);
  }, [form.plate]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitError('');
    setSaving(true);
    try {
      await userApi('/api/user/vehicles/register', {
        method: 'POST',
        body: JSON.stringify(form),
      });
      notify('Đã gửi yêu cầu đăng ký phương tiện (Chờ duyệt)', 'success');
      onCreated();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Lỗi đăng ký';
      setSubmitError(msg);
      notify(msg, 'error');
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4 max-w-2xl">
      <h2 className="text-sm font-semibold text-[#172033]">Đăng ký phương tiện ô tô 4 bánh</h2>

      {submitError && (
        <div className="px-3 py-2 rounded-[6px] bg-red-50 border border-red-200 text-xs text-[#DC2626]">{submitError}</div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <div>
          <label className="block font-medium mb-1">Biển số xe</label>
          <input
            required
            value={form.plate}
            onChange={(e) => setForm({ ...form, plate: e.target.value })}
            placeholder="VD: 93A-123.45"
            className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]"
          />
          {plateState && (
            <div className={`mt-1 text-[11px] ${plateState.valid ? 'text-[#059669]' : 'text-[#DC2626]'}`}>
              {plateState.valid ? `Chuẩn hóa: ${plateState.display} (ID: ${plateState.canonical})` : plateState.reason}
            </div>
          )}
        </div>
        <div>
          <label className="block font-medium mb-1">Loại nhiên liệu</label>
          <select value={form.vehicle_type} onChange={(e) => setForm({ ...form, vehicle_type: e.target.value })} className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0] bg-white">
            <option value="GASOLINE">Xe xăng</option>
            <option value="DIESEL">Xe dầu</option>
            <option value="ELECTRIC">Xe điện</option>
          </select>
        </div>
        <div>
          <label className="block font-medium mb-1">Tên chủ xe</label>
          <input required value={form.owner_name} onChange={(e) => setForm({ ...form, owner_name: e.target.value })} className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Số điện thoại</label>
          <input required value={form.owner_phone} onChange={(e) => setForm({ ...form, owner_phone: e.target.value })} className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Hãng xe</label>
          <input value={form.brand} onChange={(e) => setForm({ ...form, brand: e.target.value })} placeholder="Toyota, Hyundai, VinFast..." className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Mẫu xe</label>
          <input value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} placeholder="Vios, VF8..." className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Màu xe</label>
          <input value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value })} placeholder="Trắng, Đen..." className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Số chỗ ngồi</label>
          <input type="number" min={2} max={45} value={form.seats} onChange={(e) => setForm({ ...form, seats: Number(e.target.value) })} className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Ngày đăng kiểm</label>
          <input type="date" required value={form.inspection_date} onChange={(e) => setForm({ ...form, inspection_date: e.target.value })} className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Ngày hết hạn đăng kiểm</label>
          <input type="date" required value={form.inspection_expiry} onChange={(e) => setForm({ ...form, inspection_expiry: e.target.value })} className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div className="sm:col-span-2">
          <label className="block font-medium mb-1">Số tem / Tài liệu xác minh (nếu có)</label>
          <input value={form.document_note} onChange={(e) => setForm({ ...form, document_note: e.target.value })} placeholder="Số sổ đăng kiểm hoặc ghi chú xác minh" className="w-full h-10 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
      </div>

      <button type="submit" disabled={saving || (plateState !== null && !plateState.valid)} className="h-10 px-5 rounded-[8px] bg-[#14263D] hover:bg-[#0F1C30] text-white text-xs font-medium disabled:opacity-50">
        {saving ? 'Đang gửi...' : 'Gửi hồ sơ đăng ký'}
      </button>
    </form>
  );
};

export const MyVehiclesView: React.FC<{
  snap: UserSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onAdd: () => void;
  onRefresh: () => void;
}> = ({ snap, notify, onAdd, onRefresh }) => {
  const [editing, setEditing] = useState<UserVehicle | null>(null);
  const [editForm, setEditForm] = useState({
    owner_phone: '',
    brand: '',
    model: '',
    color: '',
    seats: 5,
    vehicle_type: 'GASOLINE',
    inspection_date: '',
    inspection_expiry: '',
  });

  function openEdit(v: UserVehicle) {
    setEditing(v);
    setEditForm({
      owner_phone: v.owner_phone || '',
      brand: v.brand || '',
      model: v.model || '',
      color: v.color || '',
      seats: v.seats || 5,
      vehicle_type: v.vehicle_type,
      inspection_date: v.inspection_date,
      inspection_expiry: v.inspection_expiry,
    });
  }

  async function saveUpdate(e: React.FormEvent) {
    e.preventDefault();
    if (!editing) return;
    try {
      await userApi('/api/user/vehicles/update', {
        method: 'POST',
        body: JSON.stringify({ vehicle_id: editing.vehicle_id, ...editForm }),
      });
      notify('Đã lưu cập nhật thông tin phương tiện', 'success');
      setEditing(null);
      onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Lỗi cập nhật', 'error');
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-[#172033]">Phương tiện của tôi ({snap.vehicles.length})</h2>
        <button onClick={onAdd} className="h-9 px-3.5 rounded-[8px] bg-[#14263D] text-white text-xs font-medium">
          Thêm phương tiện
        </button>
      </div>

      {snap.vehicles.length === 0 ? (
        <div className="py-10 text-center text-xs text-[#64748B] border border-dashed border-[#E2E8F0] rounded-[8px]">
          Chưa có phương tiện nào. Nhấn "Thêm phương tiện" để đăng ký.
        </div>
      ) : (
        <div className="divide-y divide-[#E2E8F0] border border-[#E2E8F0] rounded-[8px] bg-white">
          {snap.vehicles.map((v) => {
            const st = REG_STATUS_VI[v.registration_status] || { label: v.registration_status, color: '' };
            return (
              <div key={v.vehicle_id} className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                <div>
                  <div className="flex items-center gap-2.5">
                    <span className="text-sm font-bold text-[#14263D] tabular">{v.plate_display}</span>
                    <span className={`font-semibold ${st.color}`}>{st.label}</span>
                  </div>
                  <div className="text-[#64748B] mt-1">
                    {[v.brand, v.model].filter(Boolean).join(' ') || 'Ô tô'} · {FUEL_VI[v.vehicle_type]} · {v.color || '—'} · {v.seats || 4} chỗ
                  </div>
                  <div className="text-[#64748B] mt-0.5 tabular">
                    Đăng kiểm: {v.inspection_date} → {v.inspection_expiry}
                  </div>
                  {v.verification_note && (
                    <div className="text-[#2563EB] mt-0.5">Phản hồi Admin: {v.verification_note}</div>
                  )}
                </div>
                <button
                  onClick={() => openEdit(v)}
                  className="h-8 px-3 rounded-[6px] border border-[#E2E8F0] hover:bg-[#F5F7FA] font-medium self-start sm:self-center"
                >
                  Cập nhật thông tin
                </button>
              </div>
            );
          })}
        </div>
      )}

      {editing && (
        <form onSubmit={saveUpdate} className="border border-[#E2E8F0] rounded-[8px] p-4 bg-[#F5F7FA] space-y-3 text-xs max-w-2xl">
          <div className="font-semibold text-[#14263D]">Cập nhật {editing.plate_display}</div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><label className="block mb-1">Số điện thoại</label><input value={editForm.owner_phone} onChange={(e) => setEditForm({ ...editForm, owner_phone: e.target.value })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white" /></div>
            <div>
              <label className="block mb-1">Loại nhiên liệu (đổi sẽ cần duyệt lại)</label>
              <select value={editForm.vehicle_type} onChange={(e) => setEditForm({ ...editForm, vehicle_type: e.target.value })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white">
                <option value="GASOLINE">Xe xăng</option><option value="DIESEL">Xe dầu</option><option value="ELECTRIC">Xe điện</option>
              </select>
            </div>
            <div><label className="block mb-1">Hãng xe</label><input value={editForm.brand} onChange={(e) => setEditForm({ ...editForm, brand: e.target.value })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white" /></div>
            <div><label className="block mb-1">Mẫu xe</label><input value={editForm.model} onChange={(e) => setEditForm({ ...editForm, model: e.target.value })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white" /></div>
            <div><label className="block mb-1">Màu xe</label><input value={editForm.color} onChange={(e) => setEditForm({ ...editForm, color: e.target.value })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white" /></div>
            <div><label className="block mb-1">Số chỗ</label><input type="number" min={2} max={45} value={editForm.seats} onChange={(e) => setEditForm({ ...editForm, seats: Number(e.target.value) })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white" /></div>
            <div><label className="block mb-1">Ngày đăng kiểm</label><input type="date" value={editForm.inspection_date} onChange={(e) => setEditForm({ ...editForm, inspection_date: e.target.value })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white" /></div>
            <div><label className="block mb-1">Hạn đăng kiểm mới</label><input type="date" value={editForm.inspection_expiry} onChange={(e) => setEditForm({ ...editForm, inspection_expiry: e.target.value })} className="w-full h-9 px-3 rounded-[6px] border border-[#E2E8F0] bg-white" /></div>
          </div>
          <div className="flex gap-2">
            <button type="button" onClick={() => setEditing(null)} className="h-8 px-3 rounded-[6px] border border-[#E2E8F0] bg-white">Hủy</button>
            <button type="submit" className="h-8 px-3 rounded-[6px] bg-[#14263D] text-white font-medium">Lưu thay đổi</button>
          </div>
        </form>
      )}
    </div>
  );
};

export const HistoryView: React.FC<{ snap: UserSnapshot }> = ({ snap }) => {
  const [plateFilter, setPlateFilter] = useState('ALL');
  const [dateFilter, setDateFilter] = useState('');

  const rows = snap.sessions.filter((s) => {
    if (plateFilter !== 'ALL' && s.plate_canonical !== plateFilter) return false;
    if (dateFilter && !s.entry_time.startsWith(dateFilter)) return false;
    return true;
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2 text-xs">
        <select value={plateFilter} onChange={(e) => setPlateFilter(e.target.value)} className="h-9 px-3 rounded-[8px] border border-[#E2E8F0] bg-white">
          <option value="ALL">Tất cả phương tiện</option>
          {snap.vehicles.map((v) => (
            <option key={v.vehicle_id} value={v.plate_canonical}>{v.plate_display}</option>
          ))}
        </select>
        <input type="date" value={dateFilter} onChange={(e) => setDateFilter(e.target.value)} className="h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
      </div>

      {rows.length === 0 ? (
        <div className="py-10 text-center text-xs text-[#64748B] border border-dashed border-[#E2E8F0] rounded-[8px]">
          Chưa có lịch sử gửi xe phù hợp.
        </div>
      ) : (
        <>
          <div className="hidden md:block border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
            <table className="w-full text-left text-xs">
              <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
                <tr><th className="py-2.5 px-3">Biển số</th><th className="py-2.5 px-3">Ô đỗ</th><th className="py-2.5 px-3">Giờ vào</th><th className="py-2.5 px-3">Giờ ra</th><th className="py-2.5 px-3">Thời lượng</th><th className="py-2.5 px-3">Trạng thái</th></tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {rows.map((s) => (
                  <tr key={s.session_id}>
                    <td className="py-2.5 px-3 font-semibold tabular">{s.plate_display}</td>
                    <td className="py-2.5 px-3">{s.slot_id}</td>
                    <td className="py-2.5 px-3 tabular">{s.entry_time}</td>
                    <td className="py-2.5 px-3 tabular">{s.exit_time || '—'}</td>
                    <td className="py-2.5 px-3 tabular">{calcDuration(s.entry_time, s.exit_time)}</td>
                    <td className="py-2.5 px-3">{s.session_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="md:hidden divide-y divide-[#E2E8F0] border border-[#E2E8F0] rounded-[8px] bg-white">
            {rows.map((s) => (
              <div key={s.session_id} className="p-3.5 text-xs space-y-1">
                <div className="flex justify-between font-semibold">
                  <span className="tabular">{s.plate_display} · Ô {s.slot_id}</span>
                  <span>{s.session_status}</span>
                </div>
                <div className="text-[#64748B] tabular">Vào: {s.entry_time}</div>
                <div className="text-[#64748B] tabular">Ra: {s.exit_time || 'Đang đỗ'} ({calcDuration(s.entry_time, s.exit_time)})</div>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
};

export const NotificationsView: React.FC<{
  items: UserNotification[];
  onRead: (id: string) => void;
  onReadAll?: () => void;
}> = ({ items, onRead, onReadAll }) => (
  <div className="space-y-3">
    <div className="flex items-center justify-between">
      <h2 className="text-sm font-semibold text-[#172033]">Thông báo của tôi ({items.length})</h2>
      {items.some((n) => !n.is_read) && onReadAll && (
        <button onClick={onReadAll} className="text-xs text-[#2563EB] hover:underline font-medium">
          Đánh dấu tất cả đã đọc
        </button>
      )}
    </div>
    {items.length === 0 ? (
      <div className="py-10 text-center text-xs text-[#64748B] border border-dashed border-[#E2E8F0] rounded-[8px]">Không có thông báo.</div>
    ) : (
      <div className="border border-[#E2E8F0] rounded-[8px] divide-y divide-[#E2E8F0] bg-white">
        {items.map((n) => (
          <div key={n.notif_id} className="p-3.5 flex items-start justify-between gap-3 text-xs">
            <div>
              <div className={n.is_read ? 'font-medium text-[#64748B]' : 'font-semibold text-[#172033]'}>{n.title}</div>
              <div className="text-[#64748B] mt-0.5">{n.message}</div>
              <div className="text-[11px] text-[#64748B] tabular mt-1">{n.created_at}</div>
            </div>
            {!n.is_read && (
              <button onClick={() => onRead(n.notif_id)} className="text-[#2563EB] hover:underline shrink-0">
                Đã đọc
              </button>
            )}
          </div>
        ))}
      </div>
    )}
  </div>
);

export const AccountView: React.FC<{
  user: UserInfo;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onUpdated: (u: UserInfo) => void;
  onLogout: () => void;
}> = ({ user, notify, onUpdated, onLogout }) => {
  const [fullName, setFullName] = useState(user.full_name);
  const [phone, setPhone] = useState(user.phone);
  const [email, setEmail] = useState(user.email);
  const [notifyEnabled, setNotifyEnabled] = useState(user.notify_enabled);
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');

  async function saveProfile(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await userApi<{ ok: boolean; user: UserInfo }>('/api/auth/profile', {
        method: 'POST',
        body: JSON.stringify({ full_name: fullName, phone, email, notify_enabled: notifyEnabled }),
      });
      onUpdated(res.user);
      notify('Đã cập nhật thông tin tài khoản', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Lỗi cập nhật', 'error');
    }
  }

  async function changePass(e: React.FormEvent) {
    e.preventDefault();
    try {
      await userApi('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
      });
      setOldPassword('');
      setNewPassword('');
      notify('Đã đổi mật khẩu thành công', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Đổi mật khẩu thất bại', 'error');
    }
  }

  return (
    <div className="space-y-6 max-w-xl text-xs">
      <form onSubmit={saveProfile} className="space-y-3 border-b border-[#E2E8F0] pb-5">
        <h2 className="text-sm font-semibold text-[#172033]">Thông tin cá nhân</h2>
        <div><label className="block font-medium mb-1">Họ và tên</label><input value={fullName} onChange={(e) => setFullName(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
        <div><label className="block font-medium mb-1">Số điện thoại</label><input value={phone} onChange={(e) => setPhone(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
        <div><label className="block font-medium mb-1">Email</label><input value={email} onChange={(e) => setEmail(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
        <label className="flex items-center gap-2 pt-1">
          <input type="checkbox" checked={notifyEnabled} onChange={(e) => setNotifyEnabled(e.target.checked)} />
          <span>Nhận thông báo về lượt xe & hạn đăng kiểm</span>
        </label>
        <button type="submit" className="h-9 px-4 rounded-[8px] bg-[#14263D] text-white font-medium">Lưu thông tin</button>
      </form>

      <form onSubmit={changePass} className="space-y-3 border-b border-[#E2E8F0] pb-5">
        <h2 className="text-sm font-semibold text-[#172033]">Đổi mật khẩu</h2>
        <div><label className="block font-medium mb-1">Mật khẩu hiện tại</label><input type="password" value={oldPassword} onChange={(e) => setOldPassword(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
        <div><label className="block font-medium mb-1">Mật khẩu mới</label><input type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
        <button type="submit" className="h-9 px-4 rounded-[8px] border border-[#E2E8F0] bg-white hover:bg-[#F5F7FA] font-medium">Cập nhật mật khẩu</button>
      </form>

      <button onClick={onLogout} className="h-10 px-4 rounded-[8px] bg-[#DC2626] text-white font-medium">
        Đăng xuất
      </button>
    </div>
  );
};
