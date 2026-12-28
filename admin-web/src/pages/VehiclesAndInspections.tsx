import React, { useMemo, useState } from 'react';
import { Bell, Download, Lock, Plus, Trash2 } from 'lucide-react';
import { AdminSnapshot, VehicleInfo } from '../types';
import { apiFetch, getStoredToken } from '../api';
import { Button, ConfirmDialog, EmptyState, Modal, StatusTag } from '../components/ui';

function daysRemaining(expiry: string): number {
  if (!expiry) return -999;
  const diff = new Date(expiry).getTime() - new Date().setHours(0, 0, 0, 0);
  return Math.ceil(diff / 86400000);
}

const FUEL_VI: Record<string, string> = {
  GASOLINE: 'Xe xăng',
  DIESEL: 'Xe dầu',
  ELECTRIC: 'Xe điện',
  UNKNOWN: 'Chưa xác định',
};

export const VehiclesPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [search, setSearch] = useState('');
  const [fuelFilter, setFuelFilter] = useState('ALL');
  const [inspFilter, setInspFilter] = useState('ALL');
  const [page, setPage] = useState(1);
  const pageSize = 8;

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<VehicleInfo | null>(null);
  const [detail, setDetail] = useState<VehicleInfo | null>(null);
  const [lockTarget, setLockTarget] = useState<VehicleInfo | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<VehicleInfo | null>(null);

  const [form, setForm] = useState({
    plate: '',
    owner_name: '',
    owner_phone: '',
    brand: '',
    model: '',
    color: '',
    seats: 5,
    vehicle_type: 'GASOLINE',
    inspection_date: new Date().toISOString().slice(0, 10),
    inspection_expiry: new Date(Date.now() + 365 * 86400000).toISOString().slice(0, 10),
    inspection_fee: 340000,
  });

  const filtered = useMemo(() => {
    const q = search.trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
    return snapshot.vehicles.filter((v) => {
      if (q && !v.plate_canonical.includes(q) && !v.owner_name.toUpperCase().includes(search.trim().toUpperCase())) {
        return false;
      }
      if (fuelFilter !== 'ALL' && v.vehicle_type !== fuelFilter) return false;
      const days = daysRemaining(v.inspection_expiry);
      if (inspFilter === 'VALID' && days <= 30) return false;
      if (inspFilter === 'SOON' && (days < 0 || days > 30)) return false;
      if (inspFilter === 'EXPIRED' && days >= 0) return false;
      return true;
    });
  }, [snapshot.vehicles, search, fuelFilter, inspFilter]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const paged = filtered.slice((page - 1) * pageSize, page * pageSize);

  function openAdd() {
    setEditing(null);
    setForm({
      plate: '',
      owner_name: '',
      owner_phone: '',
      brand: '',
      model: '',
      color: '',
      seats: 5,
      vehicle_type: 'GASOLINE',
      inspection_date: new Date().toISOString().slice(0, 10),
      inspection_expiry: new Date(Date.now() + 365 * 86400000).toISOString().slice(0, 10),
      inspection_fee: 340000,
    });
    setFormOpen(true);
  }

  function openEdit(v: VehicleInfo) {
    setEditing(v);
    setForm({
      plate: v.plate_display,
      owner_name: v.owner_name,
      owner_phone: v.owner_phone || '',
      brand: v.brand || '',
      model: v.model || '',
      color: v.color || '',
      seats: v.seats || 5,
      vehicle_type: v.vehicle_type,
      inspection_date: v.inspection_date,
      inspection_expiry: v.inspection_expiry,
      inspection_fee: v.inspection_fee || 0,
    });
    setFormOpen(true);
  }

  async function saveForm(e: React.FormEvent) {
    e.preventDefault();
    try {
      if (editing) {
        await apiFetch('/api/admin/vehicles/update', {
          method: 'POST',
          body: JSON.stringify({ vehicle_id: editing.vehicle_id, ...form }),
        });
        notify(`Đã cập nhật ${editing.plate_display}`, 'success');
      } else {
        await apiFetch('/api/vehicles/register', {
          method: 'POST',
          body: JSON.stringify({ ...form, registration_status: 'ACTIVE' }),
        });
        notify('Đã thêm phương tiện mới vào cơ sở dữ liệu', 'success');
      }
      setFormOpen(false);
      onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Lỗi lưu phương tiện', 'error');
    }
  }

  async function confirmLock() {
    if (!lockTarget) return;
    const v = lockTarget;
    setLockTarget(null);
    const nextStatus = v.registration_status === 'LOCKED' ? 'ACTIVE' : 'LOCKED';
    try {
      await apiFetch('/api/admin/vehicles/status', {
        method: 'POST',
        body: JSON.stringify({ vehicle_id: v.vehicle_id, status: nextStatus, note: nextStatus === 'LOCKED' ? 'Admin khóa hồ sơ' : 'Admin mở khóa' }),
      });
      notify(`Đã chuyển trạng thái ${v.plate_display} sang ${nextStatus}`, 'success');
      onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Lỗi khóa hồ sơ', 'error');
    }
  }

  async function confirmDelete() {
    if (!deleteTarget) return;
    const v = deleteTarget;
    setDeleteTarget(null);
    try {
      await apiFetch('/api/admin/vehicles/delete', {
        method: 'POST',
        body: JSON.stringify({ vehicle_id: v.vehicle_id }),
      });
      notify(`Đã xóa hồ sơ ${v.plate_display}`, 'success');
      onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Không thể xóa hồ sơ', 'error');
    }
  }

  async function quickAdmit(plate: string) {
    try {
      const res = await apiFetch<{ ok: boolean; slot_id?: string }>('/api/admin/manual-entry', {
        method: 'POST',
        body: JSON.stringify({ plate }),
      });
      notify(`Đã cấp ô ${res.slot_id} và mở cổng vào cho ${plate}`, 'success');
      onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Không thể cho xe vào bãi', 'error');
    }
  }

  function exportExcel() {
    const tok = encodeURIComponent(getStoredToken());
    window.open(`/api/admin/export-vehicles.csv?token=${tok}`, '_blank');
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <input
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1); }}
            placeholder="Tìm biển số (VD: 93a12345, 93A-123.45)"
            className="h-9 px-3 rounded-[8px] border border-[#E2E8F0] text-xs w-64"
          />
          <select value={fuelFilter} onChange={(e) => { setFuelFilter(e.target.value); setPage(1); }} className="h-9 px-3 py-0 leading-normal rounded-[8px] border border-[#E2E8F0] text-xs bg-white">
            <option value="ALL">Tất cả nhiên liệu</option>
            <option value="GASOLINE">Xe xăng</option>
            <option value="DIESEL">Xe dầu</option>
            <option value="ELECTRIC">Xe điện</option>
          </select>
          <select value={inspFilter} onChange={(e) => { setInspFilter(e.target.value); setPage(1); }} className="h-9 px-3 py-0 leading-normal rounded-[8px] border border-[#E2E8F0] text-xs bg-white">
            <option value="ALL">Tất cả hạn đăng kiểm</option>
            <option value="VALID">Còn hạn (&gt; 30 ngày)</option>
            <option value="SOON">Sắp hết hạn (≤ 30 ngày)</option>
            <option value="EXPIRED">Đã hết hạn</option>
          </select>
        </div>
        <div className="flex gap-2">
          <Button onClick={exportExcel}><Download className="w-3.5 h-3.5" /> Xuất Excel (CSV)</Button>
          <Button variant="primary" onClick={openAdd}><Plus className="w-3.5 h-3.5" /> Thêm phương tiện</Button>
        </div>
      </div>

      {paged.length === 0 ? (
        <EmptyState message="Không tìm thấy phương tiện phù hợp." />
      ) : (
        <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr>
                <th className="py-2.5 px-3">Biển số</th>
                <th className="py-2.5 px-3">Chủ phương tiện</th>
                <th className="py-2.5 px-3">Hãng / Mẫu xe</th>
                <th className="py-2.5 px-3">Nhiên liệu</th>
                <th className="py-2.5 px-3">Màu / Chỗ</th>
                <th className="py-2.5 px-3">Ngày ĐK</th>
                <th className="py-2.5 px-3">Hạn ĐK</th>
                <th className="py-2.5 px-3">Trạng thái</th>
                <th className="py-2.5 px-3">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {paged.map((v) => (
                <tr key={v.vehicle_id}>
                  <td className="py-2.5 px-3 font-semibold tabular">{v.plate_display}</td>
                  <td className="py-2.5 px-3">{v.owner_name}</td>
                  <td className="py-2.5 px-3">{[v.brand, v.model].filter(Boolean).join(' ') || '—'}</td>
                  <td className="py-2.5 px-3">{FUEL_VI[v.vehicle_type] || v.vehicle_type}</td>
                  <td className="py-2.5 px-3">{v.color || '—'} · {v.seats || 4} chỗ</td>
                  <td className="py-2.5 px-3 tabular">{v.inspection_date}</td>
                  <td className="py-2.5 px-3 tabular">{v.inspection_expiry}</td>
                  <td className="py-2.5 px-3">
                    <StatusTag tone={v.registration_status === 'ACTIVE' ? 'green' : v.registration_status === 'PENDING' ? 'amber' : 'red'}>
                      {v.registration_status}
                    </StatusTag>
                  </td>
                  <td className="py-2.5 px-3 flex flex-wrap gap-1.5">
                    {v.registration_status === 'ACTIVE' && (
                      <Button size="sm" variant="primary" onClick={() => quickAdmit(v.plate_canonical)}>Vào bãi</Button>
                    )}
                    <Button size="sm" onClick={() => setDetail(v)}>Xem</Button>
                    <Button size="sm" onClick={() => openEdit(v)}>Sửa</Button>
                    <Button size="sm" onClick={() => setLockTarget(v)}>
                      <Lock className="w-3 h-3" /> {v.registration_status === 'LOCKED' ? 'Mở' : 'Khóa'}
                    </Button>
                    <Button size="sm" onClick={() => setDeleteTarget(v)} title="Xóa hồ sơ">
                      <Trash2 className="w-3 h-3 text-[#DC2626]" />
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="flex items-center justify-between text-xs text-[#64748B]">
        <span>Tổng: {filtered.length} phương tiện</span>
        <div className="flex items-center gap-2">
          <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Trước</Button>
          <span className="tabular">Trang {page}/{totalPages}</span>
          <Button size="sm" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>Sau</Button>
        </div>
      </div>

      <Modal open={formOpen} title={editing ? `Chỉnh sửa ${editing.plate_display}` : 'Thêm phương tiện mới'} onClose={() => setFormOpen(false)}>
        <form onSubmit={saveForm} className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <div>
            <label className="block font-medium mb-1">Biển số ô tô</label>
            <input required disabled={!!editing} value={form.plate} onChange={(e) => setForm({ ...form, plate: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" placeholder="93A-123.45" />
          </div>
          <div>
            <label className="block font-medium mb-1">Chủ phương tiện</label>
            <input required value={form.owner_name} onChange={(e) => setForm({ ...form, owner_name: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div>
            <label className="block font-medium mb-1">Số điện thoại</label>
            <input value={form.owner_phone} onChange={(e) => setForm({ ...form, owner_phone: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div>
            <label className="block font-medium mb-1">Loại nhiên liệu</label>
            <select value={form.vehicle_type} onChange={(e) => setForm({ ...form, vehicle_type: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0] bg-white">
              <option value="GASOLINE">Xe xăng</option>
              <option value="DIESEL">Xe dầu</option>
              <option value="ELECTRIC">Xe điện</option>
            </select>
          </div>
          <div>
            <label className="block font-medium mb-1">Hãng xe</label>
            <input value={form.brand} onChange={(e) => setForm({ ...form, brand: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div>
            <label className="block font-medium mb-1">Mẫu xe</label>
            <input value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div>
            <label className="block font-medium mb-1">Màu xe</label>
            <input value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div>
            <label className="block font-medium mb-1">Số chỗ ngồi</label>
            <input type="number" min={2} max={45} value={form.seats} onChange={(e) => setForm({ ...form, seats: Number(e.target.value) })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div>
            <label className="block font-medium mb-1">Ngày đăng kiểm</label>
            <input type="date" value={form.inspection_date} onChange={(e) => setForm({ ...form, inspection_date: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div>
            <label className="block font-medium mb-1">Hạn đăng kiểm</label>
            <input type="date" value={form.inspection_expiry} onChange={(e) => setForm({ ...form, inspection_expiry: e.target.value })} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
          </div>
          <div className="sm:col-span-2 flex justify-end gap-2 pt-2">
            <Button type="button" onClick={() => setFormOpen(false)}>Hủy</Button>
            <Button type="submit" variant="primary">Lưu hồ sơ</Button>
          </div>
        </form>
      </Modal>

      <Modal open={!!detail} title={`Hồ sơ phương tiện ${detail?.plate_display}`} onClose={() => setDetail(null)}>
        {detail && (
          <div className="space-y-2 text-xs">
            <div>Mã định danh duy nhất: <strong className="tabular">{detail.plate_canonical}</strong></div>
            <div>Chủ xe: <strong>{detail.owner_name}</strong> ({detail.owner_phone || '—'})</div>
            <div>Xe: <strong>{detail.brand} {detail.model}</strong> · {detail.color} · {detail.seats} chỗ</div>
            <div>Nhiên liệu: <strong>{FUEL_VI[detail.vehicle_type]}</strong></div>
            <div>Đăng kiểm: <strong className="tabular">{detail.inspection_date} → {detail.inspection_expiry}</strong></div>
            <div>Ghi chú xác minh: <strong>{detail.verification_note || '—'}</strong></div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={!!lockTarget}
        danger={lockTarget?.registration_status !== 'LOCKED'}
        title="Xác nhận thay đổi trạng thái khóa hồ sơ"
        message={`${lockTarget?.registration_status === 'LOCKED' ? 'Mở khóa' : 'Khóa'} quyền vào bãi cho phương tiện ${lockTarget?.plate_display}?`}
        onConfirm={confirmLock}
        onCancel={() => setLockTarget(null)}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        danger
        title="Xác nhận xóa hồ sơ phương tiện"
        message={`Xóa vĩnh viễn phương tiện ${deleteTarget?.plate_display} khỏi cơ sở dữ liệu?`}
        onConfirm={confirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
};

export const RegistrationsPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [note, setNote] = useState('');
  const [selected, setSelected] = useState<VehicleInfo | null>(null);

  const labelMap: Record<string, { label: string; tone: 'amber' | 'green' | 'red' | 'blue' | 'gray' }> = {
    PENDING: { label: 'Chờ duyệt', tone: 'amber' },
    ACTIVE: { label: 'Đã xác minh', tone: 'green' },
    REJECTED: { label: 'Bị từ chối', tone: 'red' },
    NEEDS_INFO: { label: 'Cần bổ sung', tone: 'blue' },
    LOCKED: { label: 'Đã khóa', tone: 'gray' },
  };

  async function updateStatus(v: VehicleInfo, status: string) {
    try {
      await apiFetch('/api/admin/vehicles/status', {
        method: 'POST',
        body: JSON.stringify({ vehicle_id: v.vehicle_id, status, note }),
      });
      notify(`Đã cập nhật hồ sơ ${v.plate_display}`, 'success');
      setSelected(null);
      setNote('');
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi duyệt hồ sơ', 'error');
    }
  }

  return (
    <div className="space-y-4">
      {snapshot.vehicles.length === 0 ? (
        <EmptyState message="Chưa có yêu cầu đăng ký phương tiện." />
      ) : (
        <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr><th className="py-2.5 px-3">Biển số</th><th className="py-2.5 px-3">Chủ xe</th><th className="py-2.5 px-3">Loại</th><th className="py-2.5 px-3">Hạn ĐK</th><th className="py-2.5 px-3">Trạng thái</th><th className="py-2.5 px-3">Xét duyệt</th></tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {snapshot.vehicles.map((v) => {
                const m = labelMap[v.registration_status] || { label: v.registration_status, tone: 'gray' as const };
                return (
                  <tr key={v.vehicle_id}>
                    <td className="py-2.5 px-3 font-semibold tabular">{v.plate_display}</td>
                    <td className="py-2.5 px-3">{v.owner_name}</td>
                    <td className="py-2.5 px-3">{FUEL_VI[v.vehicle_type]}</td>
                    <td className="py-2.5 px-3 tabular">{v.inspection_expiry}</td>
                    <td className="py-2.5 px-3"><StatusTag tone={m.tone}>{m.label}</StatusTag></td>
                    <td className="py-2.5 px-3">
                      <Button size="sm" onClick={() => { setSelected(v); setNote(v.verification_note || ''); }}>Kiểm tra hồ sơ</Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={!!selected} title={`Xét duyệt hồ sơ ${selected?.plate_display}`} onClose={() => setSelected(null)}>
        {selected && (
          <div className="space-y-4 text-xs">
            <div className="space-y-1">
              <div>Chủ xe: <strong>{selected.owner_name}</strong> · SĐT: <strong>{selected.owner_phone || '—'}</strong></div>
              <div>Phương tiện: <strong>{selected.brand} {selected.model}</strong> ({FUEL_VI[selected.vehicle_type]})</div>
              <div>Tài liệu xác minh: <strong>{selected.document_note || 'Không có ghi chú'}</strong></div>
            </div>
            <div>
              <label className="block font-medium mb-1">Ghi chú phản hồi cho chủ xe</label>
              <input value={note} onChange={(e) => setNote(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" placeholder="VD: Đủ điều kiện, hoặc yêu cầu bổ sung giấy ĐK" />
            </div>
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="danger" onClick={() => updateStatus(selected, 'REJECTED')}>Từ chối</Button>
              <Button onClick={() => updateStatus(selected, 'NEEDS_INFO')}>Yêu cầu bổ sung</Button>
              <Button variant="primary" onClick={() => updateStatus(selected, 'ACTIVE')}>Phê duyệt</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};

export const InspectionsPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh?: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [filter, setFilter] = useState<'ALL' | 'VALID' | 'SOON' | 'EXPIRED'>('ALL');
  const [historyOpen, setHistoryOpen] = useState(false);
  const [renewTarget, setRenewTarget] = useState<VehicleInfo | null>(null);
  const [renewDate, setRenewDate] = useState(new Date().toISOString().slice(0, 10));
  const [renewExpiry, setRenewExpiry] = useState(new Date(Date.now() + 365 * 86400000).toISOString().slice(0, 10));
  const [renewFee, setRenewFee] = useState(340000);
  const [renewNote, setRenewNote] = useState('Đăng kiểm định kỳ');

  const items = snapshot.vehicles.filter((v) => {
    const d = daysRemaining(v.inspection_expiry);
    if (filter === 'VALID') return d > 30;
    if (filter === 'SOON') return d >= 0 && d <= 30;
    if (filter === 'EXPIRED') return d < 0;
    return true;
  });

  async function remind(plateCanonical: string) {
    try {
      await apiFetch('/api/admin/inspections/remind', {
        method: 'POST',
        body: JSON.stringify({ plate_canonical: plateCanonical }),
      });
      notify(`Đã gửi nhắc hạn đăng kiểm cho ${plateCanonical}`, 'success');
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi gửi nhắc hạn', 'error');
    }
  }

  async function submitRenew(e: React.FormEvent) {
    e.preventDefault();
    if (!renewTarget) return;
    try {
      await apiFetch('/api/admin/inspections/renew', {
        method: 'POST',
        body: JSON.stringify({
          vehicle_id: renewTarget.vehicle_id,
          inspection_date: renewDate,
          inspection_expiry: renewExpiry,
          fee: renewFee,
          note: renewNote,
        }),
      });
      notify(`Đã lưu kỳ đăng kiểm mới cho ${renewTarget.plate_display}`, 'success');
      setRenewTarget(null);
      onRefresh?.();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Lỗi cập nhật đăng kiểm', 'error');
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-2">
          {([['ALL', 'Tất cả'], ['VALID', 'Còn hạn'], ['SOON', 'Sắp hết hạn'], ['EXPIRED', 'Hết hạn']] as const).map(([k, lbl]) => (
            <Button key={k} size="sm" variant={filter === k ? 'primary' : 'secondary'} onClick={() => setFilter(k)}>{lbl}</Button>
          ))}
        </div>
        <Button size="sm" onClick={() => setHistoryOpen(true)}>Lịch sử đăng kiểm</Button>
      </div>

      {items.length === 0 ? (
        <EmptyState message="Không có phương tiện phù hợp bộ lọc." />
      ) : (
        <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr><th className="py-2.5 px-3">Biển số</th><th className="py-2.5 px-3">Chủ xe</th><th className="py-2.5 px-3">Ngày ĐK</th><th className="py-2.5 px-3">Ngày hết hạn</th><th className="py-2.5 px-3">Còn lại</th><th className="py-2.5 px-3">Phí ĐK</th><th className="py-2.5 px-3">Trạng thái</th><th className="py-2.5 px-3">Thao tác</th></tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {items.map((v) => {
                const d = daysRemaining(v.inspection_expiry);
                return (
                  <tr key={v.vehicle_id}>
                    <td className="py-2.5 px-3 font-semibold tabular">{v.plate_display}</td>
                    <td className="py-2.5 px-3">{v.owner_name}</td>
                    <td className="py-2.5 px-3 tabular">{v.inspection_date}</td>
                    <td className="py-2.5 px-3 tabular">{v.inspection_expiry}</td>
                    <td className="py-2.5 px-3 tabular">{d >= 0 ? `${d} ngày` : `Quá ${Math.abs(d)} ngày`}</td>
                    <td className="py-2.5 px-3 tabular">{v.inspection_fee ? `${v.inspection_fee.toLocaleString('vi-VN')} đ` : '—'}</td>
                    <td className="py-2.5 px-3">
                      <StatusTag tone={d > 30 ? 'green' : d >= 0 ? 'amber' : 'red'}>
                        {d > 30 ? 'Còn hạn' : d >= 0 ? 'Sắp hết hạn' : 'Hết hạn'}
                      </StatusTag>
                    </td>
                    <td className="py-2.5 px-3 flex gap-1.5">
                      <Button size="sm" variant="primary" onClick={() => setRenewTarget(v)}>Gia hạn ĐK</Button>
                      <Button size="sm" onClick={() => remind(v.plate_canonical)}>
                        <Bell className="w-3.5 h-3.5" /> Nhắc hạn
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={!!renewTarget} title={`Cập nhật đăng kiểm ${renewTarget?.plate_display}`} onClose={() => setRenewTarget(null)}>
        <form onSubmit={submitRenew} className="space-y-3 text-xs">
          <div><label className="block font-medium mb-1">Ngày đăng kiểm mới</label><input type="date" required value={renewDate} onChange={(e) => setRenewDate(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
          <div><label className="block font-medium mb-1">Ngày hết hạn mới</label><input type="date" required value={renewExpiry} onChange={(e) => setRenewExpiry(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
          <div><label className="block font-medium mb-1">Phí đăng kiểm (VNĐ)</label><input type="number" min={0} value={renewFee} onChange={(e) => setRenewFee(Number(e.target.value))} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
          <div><label className="block font-medium mb-1">Ghi chú</label><input value={renewNote} onChange={(e) => setRenewNote(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" /></div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" onClick={() => setRenewTarget(null)}>Hủy</Button>
            <Button type="submit" variant="primary">Lưu kỳ đăng kiểm</Button>
          </div>
        </form>
      </Modal>

      <Modal open={historyOpen} title="Lịch sử đăng kiểm" onClose={() => setHistoryOpen(false)}>
        {snapshot.inspection_history.length === 0 ? (
          <EmptyState message="Chưa có lịch sử đăng kiểm." />
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr><th className="py-2 px-2">Biển số</th><th className="py-2 px-2">Ngày ĐK</th><th className="py-2 px-2">Hết hạn</th><th className="py-2 px-2">Ghi chú</th></tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {snapshot.inspection_history.map((h) => (
                <tr key={h.history_id}>
                  <td className="py-2 px-2 font-semibold">{h.plate_display || h.vehicle_id}</td>
                  <td className="py-2 px-2 tabular">{h.inspection_date}</td>
                  <td className="py-2 px-2 tabular">{h.inspection_expiry}</td>
                  <td className="py-2 px-2">{h.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Modal>
    </div>
  );
};
