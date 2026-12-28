import React, { useState } from 'react';
import { Plus, Power, Wrench, Zap } from 'lucide-react';
import { AdminSnapshot, SlotInfo } from '../types';
import { apiFetch } from '../api';
import { Button, ConfirmDialog, EmptyState, Modal, StatusTag } from '../components/ui';

export const SlotsPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [detailSlot, setDetailSlot] = useState<SlotInfo | null>(null);
  const [maintTarget, setMaintTarget] = useState<{ slotId: string; maint: boolean } | null>(null);
  const [exitPlate, setExitPlate] = useState<string | null>(null);

  async function toggleMaintenance() {
    if (!maintTarget) return;
    const { slotId, maint } = maintTarget;
    setMaintTarget(null);
    try {
      await apiFetch('/api/admin/slots/maintenance', {
        method: 'POST',
        body: JSON.stringify({ slot_id: slotId, maintenance: maint }),
      });
      notify(`Đã cập nhật trạng thái bảo trì ${slotId}`, 'success');
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Không thể chuyển bảo trì', 'error');
    }
  }

  async function confirmSlotExit() {
    if (!exitPlate) return;
    const p = exitPlate;
    setExitPlate(null);
    try {
      await apiFetch('/api/admin/manual-exit', {
        method: 'POST',
        body: JSON.stringify({ plate: p, vehicle_left_slot_confirmed: true }),
      });
      notify(`Đã xác nhận xe ${p} rời ô và giải phóng chỗ`, 'success');
      setDetailSlot(null);
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi xác nhận xe ra', 'error');
    }
  }

  const sessionMap = Object.fromEntries(snapshot.active_sessions.map((s) => [s.slot_id, s]));

  return (
    <div className="space-y-5">
      <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
        <table className="w-full text-left text-xs">
          <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
            <tr>
              <th className="py-2.5 px-3">Mã ô</th>
              <th className="py-2.5 px-3">Loại phương tiện</th>
              <th className="py-2.5 px-3">Biển số hiện tại</th>
              <th className="py-2.5 px-3">Bắt đầu đỗ</th>
              <th className="py-2.5 px-3">Trạng thái</th>
              <th className="py-2.5 px-3">Lửa / Khói / CO</th>
              <th className="py-2.5 px-3">Kết nối</th>
              <th className="py-2.5 px-3">Thao tác</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#E2E8F0]">
            {snapshot.slots.map((s) => {
              const sess = sessionMap[s.slot_id];
              const isMaint = s.status === 'OUT_OF_SERVICE';
              return (
                <tr key={s.slot_id}>
                  <td className="py-2.5 px-3 font-bold text-[#14263D]">{s.slot_id}</td>
                  <td className="py-2.5 px-3">{s.allowed_types.join(' / ')}</td>
                  <td className="py-2.5 px-3 font-semibold tabular">{sess?.plate_display || s.current_plate || '—'}</td>
                  <td className="py-2.5 px-3 tabular">{sess?.entry_time || '—'}</td>
                  <td className="py-2.5 px-3">
                    <StatusTag tone={s.status === 'AVAILABLE' ? 'green' : s.status === 'OCCUPIED' ? 'navy' : s.status === 'RESERVED' ? 'amber' : 'red'}>
                      {s.status}
                    </StatusTag>
                  </td>
                  <td className="py-2.5 px-3">
                    {s.sensor_status === 'NORMAL' ? (
                      <span className="text-[#059669]">An toàn</span>
                    ) : (
                      <span className="text-[#DC2626] font-medium">{s.sensor_status}</span>
                    )}
                  </td>
                  <td className="py-2.5 px-3">
                    {snapshot.esp32.connected ? <span className="text-[#059669]">Online</span> : <span className="text-[#DC2626]">Offline</span>}
                  </td>
                  <td className="py-2.5 px-3 flex flex-wrap gap-1.5">
                    <Button size="sm" onClick={() => setDetailSlot(s)}>Chi tiết</Button>
                    {s.current_plate && (
                      <Button size="sm" variant="primary" onClick={() => setExitPlate(s.current_plate)}>Xác nhận ra</Button>
                    )}
                    <Button
                      size="sm"
                      disabled={s.status === 'OCCUPIED' || s.status === 'RESERVED'}
                      onClick={() => setMaintTarget({ slotId: s.slot_id, maint: !isMaint })}
                    >
                      <Wrench className="w-3.5 h-3.5" /> {isMaint ? 'Mở lại' : 'Bảo trì'}
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="border-t border-[#E2E8F0] pt-4 text-xs">
        <h3 className="font-semibold text-[#172033] mb-2">Thông số riêng trạm sạc P04 (Xe điện)</h3>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="border border-[#E2E8F0] rounded-[8px] px-4 py-3 bg-white">
            <div className="text-[#64748B]">Trạng thái trạm sạc</div>
            <div className="font-semibold mt-1">{snapshot.esp32.ev_charger_enabled ? 'Đang cấp nguồn' : 'Đã ngắt nguồn'}</div>
          </div>
          <div className="border border-[#E2E8F0] rounded-[8px] px-4 py-3 bg-white">
            <div className="text-[#64748B]">Bảo vệ nguồn điện</div>
            <div className="font-semibold mt-1 text-[#059669]">Cầu chì + Relay độc lập</div>
          </div>
          <div className="border border-[#E2E8F0] rounded-[8px] px-4 py-3 bg-white">
            <div className="text-[#64748B]">Trạng thái lỗi điện P04</div>
            <div className="font-semibold mt-1">
              {snapshot.slots.find((x) => x.slot_id === 'P04')?.sensor_status === 'ELECTRICAL_FAULT'
                ? <span className="text-[#DC2626]">Có lỗi điện</span>
                : <span className="text-[#059669]">Bình thường</span>}
            </div>
          </div>
        </div>
      </div>

      <Modal open={!!detailSlot} title={`Chi tiết ô ${detailSlot?.slot_id}`} onClose={() => setDetailSlot(null)}>
        {detailSlot && (
          <div className="space-y-3 text-xs">
            <div>Mã ô: <strong>{detailSlot.slot_id}</strong></div>
            <div>Trạng thái: <strong>{detailSlot.status}</strong></div>
            <div>Biển số hiện tại: <strong>{detailSlot.current_plate || 'Trống'}</strong></div>
            <div>Trạng thái cảm biến: <strong>{detailSlot.sensor_status}</strong></div>
            <div>Cập nhật lần cuối: <strong className="tabular">{detailSlot.updated_at}</strong></div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={!!maintTarget}
        title="Xác nhận chế độ bảo trì"
        message={`Chuyển ô ${maintTarget?.slotId} sang trạng thái ${maintTarget?.maint ? 'Ngừng hoạt động (Bảo trì)' : 'Sẵn sàng'}?`}
        onConfirm={toggleMaintenance}
        onCancel={() => setMaintTarget(null)}
      />

      <ConfirmDialog
        open={!!exitPlate}
        title="Xác nhận xe đã rời khỏi ô"
        message={`Chỉ giải phóng ô khi xe ${exitPlate} đã rời khỏi ô đỗ. Tiếp tục?`}
        onConfirm={confirmSlotExit}
        onCancel={() => setExitPlate(null)}
      />
    </div>
  );
};

export const ChargerPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [pendingAction, setPendingAction] = useState<'CUT_POWER' | 'RESTORE_POWER' | null>(null);
  const p04 = snapshot.slots.find((s) => s.slot_id === 'P04');

  async function execCharger() {
    if (!pendingAction) return;
    const act = pendingAction;
    setPendingAction(null);
    try {
      await apiFetch('/api/admin/esp32/command', {
        method: 'POST',
        body: JSON.stringify({ gate: 'CHARGER_P04', action: act, slot_id: 'P04' }),
      });
      notify(act === 'CUT_POWER' ? 'Đã gửi lệnh ngắt nguồn sạc P04' : 'Đã gửi lệnh cấp lại nguồn sạc P04', 'success');
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi điều khiển trạm sạc', 'error');
    }
  }

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-xs text-[#64748B]">Vị trí trạm sạc</div>
          <div className="text-lg font-bold text-[#14263D] mt-1">Ô P04 (Xe điện)</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-xs text-[#64748B]">Trạng thái cấp nguồn</div>
          <div className={`text-lg font-bold mt-1 ${snapshot.esp32.ev_charger_enabled ? 'text-[#059669]' : 'text-[#DC2626]'}`}>
            {snapshot.esp32.ev_charger_enabled ? 'ĐANG BẬT' : 'ĐÃ NGẮT'}
          </div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-xs text-[#64748B]">Xe đang đỗ tại P04</div>
          <div className="text-lg font-bold tabular mt-1">{p04?.current_plate || 'Trống'}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-xs text-[#64748B]">Bảo vệ lỗi điện</div>
          <div className="text-lg font-bold mt-1">{p04?.sensor_status || 'NORMAL'}</div>
        </div>
      </div>

      <div className="border-t border-[#E2E8F0] pt-4 flex flex-wrap gap-3">
        <Button variant="danger" onClick={() => setPendingAction('CUT_POWER')}>
          <Power className="w-4 h-4" /> Ngắt nguồn trạm sạc P04
        </Button>
        <Button variant="primary" onClick={() => setPendingAction('RESTORE_POWER')}>
          <Zap className="w-4 h-4" /> Cấp lại nguồn trạm sạc P04
        </Button>
      </div>

      <ConfirmDialog
        open={!!pendingAction}
        danger={pendingAction === 'CUT_POWER'}
        title="Xác nhận điều khiển nguồn trạm sạc P04"
        message={
          pendingAction === 'CUT_POWER'
            ? 'Xác nhận gửi lệnh ngắt relay cấp nguồn trạm sạc P04 qua ESP32-S3?'
            : 'Chỉ cấp lại nguồn khi đã kiểm tra an toàn điện tại P04. Tiếp tục?'
        }
        onConfirm={execCharger}
        onCancel={() => setPendingAction(null)}
      />
    </div>
  );
};

export const QueuePage: React.FC<{
  snapshot: AdminSnapshot;
  notify?: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh?: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [addOpen, setAddOpen] = useState(false);
  const [plate, setPlate] = useState('');

  const fuelQ = snapshot.waiting_queue.filter((q) => q.vehicle_group === 'FUEL');
  const evQ = snapshot.waiting_queue.filter((q) => q.vehicle_group === 'ELECTRIC');

  async function enqueue(e: React.FormEvent) {
    e.preventDefault();
    try {
      await apiFetch('/api/admin/queue/enqueue', {
        method: 'POST',
        body: JSON.stringify({ plate }),
      });
      notify?.(`Đã đưa xe ${plate} vào hàng chờ FIFO`, 'success');
      setAddOpen(false);
      setPlate('');
      onRefresh?.();
    } catch (err) {
      notify?.(err instanceof Error ? err.message : 'Lỗi thêm vào hàng chờ', 'error');
    }
  }

  async function cancelQueue(queueId: string) {
    try {
      await apiFetch('/api/admin/queue/cancel', {
        method: 'POST',
        body: JSON.stringify({ queue_id: queueId }),
      });
      notify?.('Đã hủy lượt chờ', 'info');
      onRefresh?.();
    } catch (err) {
      notify?.(err instanceof Error ? err.message : 'Lỗi hủy lượt chờ', 'error');
    }
  }

  async function admitFromQueue(plateCanon: string) {
    try {
      const res = await apiFetch<{ ok: boolean; slot_id?: string }>('/api/admin/manual-entry', {
        method: 'POST',
        body: JSON.stringify({ plate: plateCanon }),
      });
      notify?.(`Đã mở cổng cho xe ${plateCanon} vào ô ${res.slot_id}`, 'success');
      onRefresh?.();
    } catch (err) {
      notify?.(err instanceof Error ? err.message : 'Chưa thể mở cổng vào', 'error');
    }
  }

  const renderTable = (title: string, items: typeof fuelQ) => (
    <div>
      <h2 className="text-sm font-semibold text-[#172033] mb-3">{title} ({items.length})</h2>
      {items.length === 0 ? (
        <EmptyState message="Không có xe trong hàng chờ." />
      ) : (
        <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr><th className="py-2.5 px-3">Thứ tự</th><th className="py-2.5 px-3">Biển số</th><th className="py-2.5 px-3">Thời gian đến</th><th className="py-2.5 px-3">Trạng thái</th><th className="py-2.5 px-3">Thao tác</th></tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {items.map((q, idx) => (
                <tr key={q.queue_id}>
                  <td className="py-2.5 px-3 font-bold tabular">#{idx + 1}</td>
                  <td className="py-2.5 px-3 font-semibold tabular">{q.plate_canonical}</td>
                  <td className="py-2.5 px-3 tabular">{q.queued_at}</td>
                  <td className="py-2.5 px-3">
                    <StatusTag tone={q.queue_status === 'NOTIFIED' ? 'green' : 'amber'}>
                      {q.queue_status === 'NOTIFIED' ? 'Đến lượt vào' : 'Đang chờ'}
                    </StatusTag>
                  </td>
                  <td className="py-2.5 px-3 flex gap-1.5">
                    {idx === 0 && <Button size="sm" variant="primary" onClick={() => admitFromQueue(q.plate_canonical)}>Mở cổng vào</Button>}
                    <Button size="sm" onClick={() => cancelQueue(q.queue_id)}>Hủy</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button size="sm" variant="primary" onClick={() => setAddOpen(true)}>
          <Plus className="w-3.5 h-3.5" /> Thêm xe vào hàng chờ
        </Button>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {renderTable('Hàng chờ xe xăng / dầu (P01–P03)', fuelQ)}
        {renderTable('Hàng chờ xe điện (P04)', evQ)}
      </div>

      <Modal open={addOpen} title="Ghi nhận xe vào hàng chờ FIFO" onClose={() => setAddOpen(false)}>
        <form onSubmit={enqueue} className="space-y-4 text-xs">
          <div>
            <label className="block font-medium mb-1">Biển số phương tiện đã đăng ký</label>
            <input required value={plate} onChange={(e) => setPlate(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" placeholder="VD: 93A-123.45" />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setAddOpen(false)}>Hủy</Button>
            <Button type="submit" variant="primary">Xếp vào hàng chờ</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

export const HistoryPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [search, setSearch] = useState('');
  const [exitTarget, setExitTarget] = useState<string | null>(null);

  const filtered = snapshot.recent_sessions.filter(
    (s) =>
      !search.trim() ||
      s.plate_display.toLowerCase().includes(search.toLowerCase()) ||
      s.plate_canonical.includes(search.toUpperCase().replace(/[^A-Z0-9]/g, ''))
  );

  async function confirmExit() {
    if (!exitTarget) return;
    const plate = exitTarget;
    setExitTarget(null);
    try {
      await apiFetch('/api/admin/manual-exit', {
        method: 'POST',
        body: JSON.stringify({ plate, vehicle_left_slot_confirmed: true }),
      });
      notify(`Đã xác nhận xe ${plate} rời bãi và giải phóng ô`, 'success');
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi xác nhận xe ra', 'error');
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Tìm theo biển số..."
          className="h-9 px-3 rounded-[8px] border border-[#E2E8F0] text-xs w-64"
        />
      </div>

      {filtered.length === 0 ? (
        <EmptyState message="Không có lịch sử ra vào phù hợp." />
      ) : (
        <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr><th className="py-2.5 px-3">Biển số</th><th className="py-2.5 px-3">Chủ xe</th><th className="py-2.5 px-3">Ô đỗ</th><th className="py-2.5 px-3">Giờ vào</th><th className="py-2.5 px-3">Giờ ra</th><th className="py-2.5 px-3">Trạng thái</th><th className="py-2.5 px-3">Thao tác</th></tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {filtered.map((s) => (
                <tr key={s.session_id}>
                  <td className="py-2.5 px-3 font-semibold tabular">{s.plate_display}</td>
                  <td className="py-2.5 px-3">{s.owner_name}</td>
                  <td className="py-2.5 px-3 font-medium">{s.slot_id}</td>
                  <td className="py-2.5 px-3 tabular">{s.entry_time}</td>
                  <td className="py-2.5 px-3 tabular">{s.exit_time || '—'}</td>
                  <td className="py-2.5 px-3"><StatusTag tone={s.session_status === 'COMPLETED' ? 'green' : 'blue'}>{s.session_status}</StatusTag></td>
                  <td className="py-2.5 px-3">
                    {s.session_status !== 'COMPLETED' && (
                      <Button size="sm" onClick={() => setExitTarget(s.plate_canonical)}>Xác nhận ra</Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog
        open={!!exitTarget}
        title="Xác nhận xe đã rời khỏi ô và qua cổng ra"
        message={`Chỉ xác nhận khi camera/cảm biến đã xác nhận xe ${exitTarget} rời khỏi ô đỗ. Tiếp tục?`}
        onConfirm={confirmExit}
        onCancel={() => setExitTarget(null)}
      />
    </div>
  );
};
