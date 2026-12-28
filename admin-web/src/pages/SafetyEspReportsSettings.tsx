import React, { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Cpu, RefreshCw, ShieldAlert } from 'lucide-react';
import { AdminSnapshot, SafetyEvent } from '../types';
import { apiFetch, getStoredToken } from '../api';
import { Button, ConfirmDialog, EmptyState, Modal, StatusTag } from '../components/ui';

export const SafetyPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [selected, setSelected] = useState<SafetyEvent | null>(null);
  const [resNote, setResNote] = useState('');
  const [simSlot, setSimSlot] = useState('P01');

  async function handleResolve(eventId: string, action: 'ACKNOWLEDGED' | 'RESOLVED') {
    try {
      await apiFetch('/api/admin/resolve-safety', {
        method: 'POST',
        body: JSON.stringify({
          event_id: eventId,
          action,
          restore_slot: action === 'RESOLVED',
          resolution_note: resNote,
        }),
      });
      notify(`Đã cập nhật sự cố sang ${action}`, 'success');
      setSelected(null);
      setResNote('');
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi xử lý cảnh báo', 'error');
    }
  }

  async function triggerSensorTest(kind: 'fire' | 'smoke' | 'co' | 'ev' | 'offline') {
    const targetSlot = kind === 'ev' ? 'P04' : simSlot;
    try {
      await apiFetch('/api/admin/esp32/simulate-telemetry', {
        method: 'POST',
        body: JSON.stringify({
          slot_id: targetSlot,
          fire_detected: kind === 'fire',
          smoke_ppm: kind === 'smoke' ? 420 : 0,
          co_ppm: kind === 'co' ? 85 : 0,
          ev_electrical_fault: kind === 'ev',
          sensor_online: kind !== 'offline',
        }),
      });
      notify(`Đã ghi nhận tín hiệu kiểm thử an toàn tại ${targetSlot}`, 'info');
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi gửi tín hiệu kiểm thử', 'error');
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs pb-3 border-b border-[#E2E8F0]">
        <div className="flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-[#DC2626]" />
          <span>Sự cố đang mở: <strong className="text-[#DC2626] tabular">{snapshot.open_safety_count}</strong></span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select value={simSlot} onChange={(e) => setSimSlot(e.target.value)} className="h-8 px-2 rounded-[6px] border border-[#E2E8F0] bg-white">
            <option value="P01">P01</option><option value="P02">P02</option><option value="P03">P03</option><option value="P04">P04</option>
          </select>
          <Button size="sm" onClick={() => triggerSensorTest('fire')}>Test Lửa</Button>
          <Button size="sm" onClick={() => triggerSensorTest('smoke')}>Test Khói</Button>
          <Button size="sm" onClick={() => triggerSensorTest('co')}>Test CO</Button>
          <Button size="sm" onClick={() => triggerSensorTest('ev')}>Test Lỗi P04</Button>
          <Button size="sm" onClick={() => triggerSensorTest('offline')}>Test Mất cảm biến</Button>
        </div>
      </div>

      <div className="text-xs text-[#64748B]">
        Cảm biến CO: {snapshot.esp32.co_calibrated ? 'Đã hiệu chuẩn ppm' : 'Chưa hiệu chuẩn ppm (chỉ hiển thị trạng thái ngưỡng cảnh báo)'}
      </div>

      {snapshot.safety_events.length === 0 ? (
        <EmptyState message="Không có sự cố an toàn nào được ghi nhận." />
      ) : (
        <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr><th className="py-2.5 px-3">Loại cảnh báo</th><th className="py-2.5 px-3">Ô đỗ</th><th className="py-2.5 px-3">Biển số</th><th className="py-2.5 px-3">Thời gian</th><th className="py-2.5 px-3">Mức độ</th><th className="py-2.5 px-3">Trạng thái</th><th className="py-2.5 px-3">Phương án xử lý</th><th className="py-2.5 px-3">Thao tác</th></tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {snapshot.safety_events.map((ev) => (
                <tr key={ev.event_id}>
                  <td className="py-2.5 px-3 font-semibold text-[#DC2626]">{ev.incident_type}</td>
                  <td className="py-2.5 px-3 font-medium">{ev.slot_id}</td>
                  <td className="py-2.5 px-3 tabular">{ev.plate_canonical || '—'}</td>
                  <td className="py-2.5 px-3 tabular">{ev.detected_at}</td>
                  <td className="py-2.5 px-3"><StatusTag tone={ev.alert_level === 'CRITICAL' ? 'red' : 'amber'}>{ev.alert_level}</StatusTag></td>
                  <td className="py-2.5 px-3"><StatusTag tone={ev.resolution_status === 'RESOLVED' ? 'green' : 'amber'}>{ev.resolution_status}</StatusTag></td>
                  <td className="py-2.5 px-3 text-[#64748B]">{ev.resolution_note || '—'}</td>
                  <td className="py-2.5 px-3">
                    {ev.resolution_status !== 'RESOLVED' ? (
                      <Button size="sm" variant="primary" onClick={() => { setSelected(ev); setResNote(ev.resolution_note || ''); }}>Xử lý</Button>
                    ) : (
                      <span className="text-[#64748B]">Đã hoàn tất</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal open={!!selected} title={`Xử lý cảnh báo tại ${selected?.slot_id}`} onClose={() => setSelected(null)}>
        {selected && (
          <div className="space-y-4 text-xs">
            <div>Loại sự cố: <strong className="text-[#DC2626]">{selected.incident_type}</strong></div>
            <div>Biển số liên quan: <strong>{selected.plate_canonical || 'Không có xe'}</strong></div>
            <div>Thời gian phát hiện: <strong className="tabular">{selected.detected_at}</strong></div>
            <div>
              <label className="block font-medium mb-1">Ghi nhận phương án xử lý</label>
              <input value={resNote} onChange={(e) => setResNote(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" placeholder="VD: Đã kiểm tra hiện trường, an toàn điện" />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button onClick={() => handleResolve(selected.event_id, 'ACKNOWLEDGED')}>Xác nhận đã tiếp nhận</Button>
              <Button variant="primary" onClick={() => handleResolve(selected.event_id, 'RESOLVED')}>Xác nhận đã xử lý & Mở lại ô</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};

export const Esp32Page: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
  keepalive?: boolean;
  onToggleKeepalive?: () => void;
}> = ({ snapshot, notify, onRefresh, keepalive = false, onToggleKeepalive }) => {
  const [confirmCmd, setConfirmCmd] = useState<{ gate: string; action: string; label: string } | null>(null);
  const e = snapshot.esp32;

  async function syncHeartbeat() {
    try {
      await apiFetch('/api/admin/esp32/simulate-heartbeat', {
        method: 'POST',
        body: JSON.stringify({ gate_healthy: true, mqtt_connected: true }),
      });
      notify('Đã đồng bộ kết nối ESP32-S3 (ONLINE)', 'success');
      onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Lỗi đồng bộ ESP32-S3', 'error');
    }
  }

  async function execCommand() {
    if (!confirmCmd) return;
    const cmd = confirmCmd;
    setConfirmCmd(null);
    try {
      await apiFetch('/api/admin/esp32/command', {
        method: 'POST',
        body: JSON.stringify({ gate: cmd.gate, action: cmd.action }),
      });
      notify(`Đã gửi lệnh ${cmd.label} (có mã lệnh & TTL)`, 'success');
      onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Lỗi gửi lệnh ESP32-S3', 'error');
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap justify-end gap-2">
        {onToggleKeepalive && (
          <Button size="sm" variant={keepalive ? 'primary' : 'secondary'} onClick={onToggleKeepalive}>
            {keepalive ? 'Đang giữ Heartbeat (4s) — Tắt' : 'Giữ Heartbeat kiểm thử (4s)'}
          </Button>
        )}
        <Button size="sm" variant="primary" onClick={syncHeartbeat}>
          <RefreshCw className="w-3.5 h-3.5" /> Đồng bộ Heartbeat ESP32-S3
        </Button>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Trạng thái kết nối</div>
          <div className={`text-base font-bold mt-1 ${e.connected ? 'text-[#059669]' : 'text-[#DC2626]'}`}>
            {e.connected ? 'ONLINE' : 'OFFLINE'}
          </div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Địa chỉ IP · Firmware</div>
          <div className="text-sm font-semibold tabular mt-1">{e.ip_address} · {e.firmware_version}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Wi-Fi · MQTT</div>
          <div className="text-sm font-semibold mt-1">
            Wi-Fi: {e.wifi_connected ? 'OK' : 'Mất'} · MQTT: {e.mqtt_connected ? 'OK' : 'REST'}
          </div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Lần gửi cuối</div>
          <div className="text-sm font-semibold tabular mt-1">
            {e.last_heartbeat_ts ? new Date(e.last_heartbeat_ts * 1000).toLocaleTimeString('vi-VN') : 'Chưa có'}
          </div>
        </div>
      </div>

      <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
        <table className="w-full text-left text-xs">
          <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
            <tr><th className="py-2.5 px-3">Thành phần phần cứng</th><th className="py-2.5 px-3">Trạng thái</th><th className="py-2.5 px-3">Thao tác kiểm tra</th></tr>
          </thead>
          <tbody className="divide-y divide-[#E2E8F0]">
            <tr><td className="py-2.5 px-3 font-medium">Relay cổng vào (GPIO4)</td><td className="py-2.5 px-3">{e.relay_health.GATE_IN ? 'Sẵn sàng' : 'Lỗi'}</td><td className="py-2.5 px-3"><Button size="sm" onClick={() => setConfirmCmd({ gate: 'GATE_IN', action: 'OPEN', label: 'Mở cổng vào' })}>Kiểm tra mở cổng vào</Button></td></tr>
            <tr><td className="py-2.5 px-3 font-medium">Relay cổng ra (GPIO5)</td><td className="py-2.5 px-3">{e.relay_health.GATE_OUT ? 'Sẵn sàng' : 'Lỗi'}</td><td className="py-2.5 px-3"><Button size="sm" onClick={() => setConfirmCmd({ gate: 'GATE_OUT', action: 'OPEN', label: 'Mở cổng ra' })}>Kiểm tra mở cổng ra</Button></td></tr>
            <tr><td className="py-2.5 px-3 font-medium">Còi cảnh báo (GPIO7)</td><td className="py-2.5 px-3">{e.buzzer_active ? 'Đang bật' : 'Tắt'}</td><td className="py-2.5 px-3 flex gap-2"><Button size="sm" onClick={() => setConfirmCmd({ gate: 'ALARM_BUZZER', action: 'ON', label: 'Bật còi' })}>Bật còi</Button><Button size="sm" onClick={() => setConfirmCmd({ gate: 'ALARM_BUZZER', action: 'OFF', label: 'Tắt còi' })}>Tắt còi</Button></td></tr>
            <tr><td className="py-2.5 px-3 font-medium">LED trạng thái & LCD 20x4</td><td className="py-2.5 px-3 tabular">{e.lcd_line1} / {e.lcd_line2}</td><td className="py-2.5 px-3 text-[#64748B]">Đồng bộ tự động</td></tr>
            <tr><td className="py-2.5 px-3 font-medium">Trạm sạc mô hình P04 (GPIO6)</td><td className="py-2.5 px-3">{e.ev_charger_enabled ? 'Đang cấp nguồn' : 'Đã ngắt'}</td><td className="py-2.5 px-3 flex gap-2"><Button size="sm" variant="danger" onClick={() => setConfirmCmd({ gate: 'CHARGER_P04', action: 'CUT_POWER', label: 'Ngắt nguồn sạc P04' })}>Ngắt nguồn sạc</Button><Button size="sm" onClick={() => setConfirmCmd({ gate: 'CHARGER_P04', action: 'RESTORE_POWER', label: 'Cấp lại nguồn sạc P04' })}>Cấp lại nguồn</Button></td></tr>
          </tbody>
        </table>
      </div>

      <ConfirmDialog
        open={!!confirmCmd}
        title="Xác nhận gửi lệnh phần cứng ESP32-S3"
        message={`Lệnh "${confirmCmd?.label}" sẽ được ghi nhật ký kiểm toán và gửi kèm mã lệnh duy nhất + TTL đến ESP32-S3. Tiếp tục?`}
        onConfirm={execCommand}
        onCancel={() => setConfirmCmd(null)}
      />
    </div>
  );
};

export const ReportsPage: React.FC<{ snapshot: AdminSnapshot }> = ({ snapshot }) => {
  const [period, setPeriod] = useState<'day' | 'week' | 'month' | 'year'>('day');
  const a = snapshot.analytics;
  const COLORS = ['#14263D', '#2563EB', '#059669', '#64748B'];

  const occupiedNow = snapshot.slots.filter((s) => s.status === 'OCCUPIED').length;
  const utilization = Math.round((occupiedNow / Math.max(1, snapshot.slots.length)) * 100);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#E2E8F0]">
        <div className="flex gap-2">
          {([['day', 'Ngày'], ['week', 'Tuần'], ['month', 'Tháng'], ['year', 'Năm']] as const).map(([k, lbl]) => (
            <Button key={k} size="sm" variant={period === k ? 'primary' : 'secondary'} onClick={() => setPeriod(k)}>{lbl}</Button>
          ))}
        </div>
        <Button size="sm" onClick={() => window.open(`/api/admin/export-vehicles.csv?token=${encodeURIComponent(getStoredToken())}`, '_blank')}>
          Xuất dữ liệu CSV
        </Button>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Tỷ lệ sử dụng ô đỗ</div>
          <div className="text-2xl font-bold text-[#14263D] tabular mt-1">{utilization}%</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Thời gian đỗ trung bình</div>
          <div className="text-2xl font-bold text-[#14263D] tabular mt-1">{a.avg_duration_minutes} phút</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Số lượt cảnh báo</div>
          <div className="text-2xl font-bold text-[#DC2626] tabular mt-1">{a.total_safety_events}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white">
          <div className="text-[#64748B]">Tỷ lệ nhận diện biển đạt ngưỡng</div>
          <div className="text-2xl font-bold text-[#059669] tabular mt-1">{a.detection_success_rate}%</div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white h-64">
          <div className="text-xs font-semibold text-[#172033] mb-2">Lưu lượng vào / ra thực tế ({period})</div>
          <ResponsiveContainer width="100%" height="90%">
            <BarChart data={a.daily_traffic.length ? a.daily_traffic : [{ day: 'Hôm nay', entries: a.today_entries, exits: a.today_exits }]}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
              <XAxis dataKey="day" tick={{ fontSize: 11, fill: '#64748B' }} />
              <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#64748B' }} />
              <Tooltip />
              <Bar dataKey="entries" name="Lượt vào" fill="#14263D" radius={[4, 4, 0, 0]} />
              <Bar dataKey="exits" name="Lượt ra" fill="#2563EB" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>

        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white h-64">
          <div className="text-xs font-semibold text-[#172033] mb-2">Tỷ lệ xe xăng / dầu / điện</div>
          {a.vehicle_type_breakdown.length === 0 ? (
            <EmptyState message="Chưa có dữ liệu phiên đỗ để thống kê tỷ lệ." />
          ) : (
            <ResponsiveContainer width="100%" height="90%">
              <PieChart>
                <Pie data={a.vehicle_type_breakdown} dataKey="count" nameKey="vehicle_type" outerRadius={75} label>
                  {a.vehicle_type_breakdown.map((_, i) => (
                    <Cell key={i} fill={COLORS[i % COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </div>
  );
};

export const SettingsPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh?: () => void;
}> = ({ snapshot, notify, onRefresh }) => {
  const [ocrConf, setOcrConf] = useState(snapshot.settings?.ocr_confidence_threshold ?? 0.78);
  const [confirmFrames, setConfirmFrames] = useState(snapshot.settings?.entry_confirm_frames ?? 3);

  useEffect(() => {
    if (snapshot.settings) {
      if (snapshot.settings.ocr_confidence_threshold !== undefined) {
        setOcrConf(Number(snapshot.settings.ocr_confidence_threshold));
      }
      if (snapshot.settings.entry_confirm_frames !== undefined) {
        setConfirmFrames(Number(snapshot.settings.entry_confirm_frames));
      }
    }
  }, [snapshot.settings]);

  async function save() {
    try {
      await apiFetch('/api/admin/settings', {
        method: 'POST',
        body: JSON.stringify({ ocr_confidence_threshold: ocrConf, entry_confirm_frames: confirmFrames }),
      });
      notify('Đã lưu cấu hình hệ thống vào cơ sở dữ liệu', 'success');
      onRefresh?.();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi lưu cấu hình', 'error');
    }
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 max-w-2xl text-xs">
        <div>
          <label className="block font-medium mb-1">Ngưỡng tin cậy OCR tối thiểu</label>
          <input type="number" step="0.01" min="0.5" max="0.99" value={ocrConf} onChange={(e) => setOcrConf(Number(e.target.value))} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <label className="block font-medium mb-1">Số khung hình xác nhận biển số</label>
          <input type="number" min="1" max="10" value={confirmFrames} onChange={(e) => setConfirmFrames(Number(e.target.value))} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" />
        </div>
        <div>
          <Button variant="primary" onClick={save}><Cpu className="w-3.5 h-3.5" /> Lưu cài đặt</Button>
        </div>
      </div>

      <div className="border-t border-[#E2E8F0] pt-4">
        <h2 className="text-sm font-semibold text-[#172033] mb-3">Nhật ký thao tác quản trị (Audit Log)</h2>
        {snapshot.audit_logs.length === 0 ? (
          <EmptyState message="Chưa có nhật ký thao tác." />
        ) : (
          <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
            <table className="w-full text-left text-xs">
              <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
                <tr><th className="py-2 px-3">Thời gian</th><th className="py-2 px-3">Tài khoản</th><th className="py-2 px-3">Hành động</th><th className="py-2 px-3">Đối tượng</th><th className="py-2 px-3">Chi tiết</th></tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {snapshot.audit_logs.map((l) => (
                  <tr key={l.log_id}>
                    <td className="py-2 px-3 tabular">{l.created_at}</td>
                    <td className="py-2 px-3 font-medium">{l.actor_username}</td>
                    <td className="py-2 px-3">{l.action}</td>
                    <td className="py-2 px-3">{l.target}</td>
                    <td className="py-2 px-3 text-[#64748B]">{l.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
