import React, { useRef, useState } from 'react';
import {
  Camera,
  Car,
  CheckCircle2,
  Eye,
  Maximize2,
  Pause,
  Play,
  ShieldAlert,
  Upload,
} from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { AdminSnapshot, SlotInfo } from '../types';
import { apiFetch, cameraFrameUrl } from '../api';
import { Button, ConfirmDialog, EmptyState, Modal, StatusTag } from '../components/ui';

const SLOT_STYLE: Record<
  SlotInfo['status'],
  { border: string; badgeTone: 'green' | 'navy' | 'amber' | 'red' | 'gray'; label: string }
> = {
  AVAILABLE: { border: '#059669', badgeTone: 'green', label: 'Còn trống' },
  OCCUPIED: { border: '#14263D', badgeTone: 'navy', label: 'Đang sử dụng' },
  RESERVED: { border: '#D97706', badgeTone: 'amber', label: 'Đã giữ chỗ' },
  WARNING: { border: '#DC2626', badgeTone: 'red', label: 'Có sự cố' },
  OUT_OF_SERVICE: { border: '#64748B', badgeTone: 'gray', label: 'Ngừng hoạt động' },
};

export const OverviewPage: React.FC<{
  snapshot: AdminSnapshot;
  onNavigate: (tab: string) => void;
  notify?: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh?: () => void;
}> = ({ snapshot, onNavigate, notify, onRefresh }) => {
  const [selectedSlot, setSelectedSlot] = useState<SlotInfo | null>(null);
  const [entryPlate, setEntryPlate] = useState('');
  const [entryModal, setEntryModal] = useState(false);

  const occupiedCount = snapshot.slots.filter((s) => s.status === 'OCCUPIED' || s.status === 'RESERVED').length;
  const availableCount = snapshot.slots.filter((s) => s.status === 'AVAILABLE').length;
  const sessionBySlot = Object.fromEntries(snapshot.active_sessions.map((s) => [s.slot_id, s]));

  const metrics = [
    { label: 'Tổng ô đỗ', value: snapshot.slots.length, color: '#14263D' },
    { label: 'Ô đang sử dụng', value: occupiedCount, color: '#14263D' },
    { label: 'Ô còn trống', value: availableCount, color: '#059669' },
    { label: 'Xe đang chờ', value: snapshot.waiting_queue.length, color: '#D97706' },
    { label: 'Lượt xe vào hôm nay', value: snapshot.analytics.today_entries, color: '#2563EB' },
    { label: 'Lượt xe ra hôm nay', value: snapshot.analytics.today_exits, color: '#64748B' },
  ];

  const hourly = snapshot.analytics.hourly_traffic.length
    ? snapshot.analytics.hourly_traffic.map((h) => ({ hour: `${h.hour}h`, count: h.count }))
    : [{ hour: 'Hiện tại', count: 0 }];

  const openAlerts = snapshot.safety_events.filter((e) => e.resolution_status !== 'RESOLVED');

  async function quickEntry(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await apiFetch<{ ok: boolean; slot_id?: string }>('/api/admin/manual-entry', {
        method: 'POST',
        body: JSON.stringify({ plate: entryPlate }),
      });
      notify?.(`Đã cấp ô ${res.slot_id} và mở cổng vào`, 'success');
      setEntryModal(false);
      setEntryPlate('');
      onRefresh?.();
    } catch (err) {
      notify?.(err instanceof Error ? err.message : 'Không thể cho xe vào', 'error');
    }
  }

  async function quickExit(plate: string) {
    try {
      await apiFetch('/api/admin/manual-exit', {
        method: 'POST',
        body: JSON.stringify({ plate, vehicle_left_slot_confirmed: true }),
      });
      notify?.(`Đã xác nhận xe ${plate} rời bãi`, 'success');
      setSelectedSlot(null);
      onRefresh?.();
    } catch (err) {
      notify?.(err instanceof Error ? err.message : 'Lỗi xác nhận xe ra', 'error');
    }
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        {metrics.map((m) => (
          <div key={m.label} className="border border-[#E2E8F0] rounded-[8px] px-4 py-3 bg-white">
            <div className="text-xs text-[#64748B]">{m.label}</div>
            <div className="text-2xl font-bold tabular mt-1" style={{ color: m.color }}>
              {m.value}
            </div>
          </div>
        ))}
      </div>

      <section className="border-t border-[#E2E8F0] pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-semibold text-[#172033]">Sơ đồ bãi đỗ xe (4 ô)</h2>
            <Button size="sm" variant="primary" onClick={() => setEntryModal(true)}>Cấp ô & Mở cổng vào</Button>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-xs text-[#64748B]">
            <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-[#059669]" />Còn trống</span>
            <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-[#14263D]" />Đang sử dụng</span>
            <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-[#D97706]" />Đã giữ chỗ</span>
            <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-[#DC2626]" />Có sự cố</span>
            <span className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-sm bg-[#64748B]" />Ngừng hoạt động</span>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          {snapshot.slots.map((slot) => {
            const st = SLOT_STYLE[slot.status];
            const sess = sessionBySlot[slot.slot_id];
            return (
              <button
                key={slot.slot_id}
                type="button"
                onClick={() => setSelectedSlot(slot)}
                className="text-left border-2 rounded-[10px] p-4 bg-white hover:bg-[#F5F7FA] transition-colors duration-150"
                style={{ borderColor: st.border }}
              >
                <div className="flex items-center justify-between gap-2 mb-3">
                  <span className="text-sm font-bold text-[#14263D] whitespace-nowrap">
                    {slot.slot_id} – {slot.slot_id === 'P04' ? 'Xe điện' : 'Xe xăng/dầu'}
                  </span>
                  <StatusTag tone={st.badgeTone}>{st.label}</StatusTag>
                </div>

                <div className="h-20 rounded-[8px] bg-[#F5F7FA] border border-[#E2E8F0] flex flex-col items-center justify-center mb-3">
                  <Car className="w-6 h-6" style={{ color: st.border }} />
                  <div className="text-sm font-bold tabular text-[#172033] mt-1">
                    {sess?.plate_display || slot.current_plate || 'Trống'}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2 text-xs text-[#64748B]">
                  <div className="truncate">
                    Vào: <strong className="text-[#172033] tabular">{sess?.entry_time ? sess.entry_time.slice(11, 16) : '—'}</strong>
                  </div>
                  <div className="text-right truncate">
                    <strong className={slot.sensor_status === 'NORMAL' ? 'text-[#059669]' : 'text-[#DC2626]'}>
                      {slot.sensor_status === 'NORMAL' ? 'An toàn' : slot.sensor_status}
                    </strong>
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-3 gap-6 border-t border-[#E2E8F0] pt-5">
        <div className="lg:col-span-2">
          <h2 className="text-sm font-semibold text-[#172033] mb-3">Hoạt động gần đây</h2>
          {snapshot.recent_sessions.length === 0 ? (
            <EmptyState message="Chưa có lượt xe nào được ghi nhận." />
          ) : (
            <div className="border border-[#E2E8F0] rounded-[8px] overflow-x-auto bg-white">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
                  <tr>
                    <th className="py-2.5 px-3">Biển số</th>
                    <th className="py-2.5 px-3">Ô đỗ</th>
                    <th className="py-2.5 px-3">Giờ vào</th>
                    <th className="py-2.5 px-3">Giờ ra</th>
                    <th className="py-2.5 px-3">Trạng thái</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {snapshot.recent_sessions.slice(0, 8).map((s) => (
                    <tr key={s.session_id}>
                      <td className="py-2.5 px-3 font-semibold tabular">{s.plate_display}</td>
                      <td className="py-2.5 px-3 font-medium">{s.slot_id}</td>
                      <td className="py-2.5 px-3 tabular">{s.entry_time}</td>
                      <td className="py-2.5 px-3 tabular">{s.exit_time || '—'}</td>
                      <td className="py-2.5 px-3">
                        <StatusTag tone={s.session_status === 'COMPLETED' ? 'green' : s.session_status === 'WRONG_SLOT' ? 'red' : 'blue'}>
                          {s.session_status}
                        </StatusTag>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="space-y-4">
          <div>
            <h2 className="text-sm font-semibold text-[#172033] mb-3">Lưu lượng xe theo giờ</h2>
            <div className="border border-[#E2E8F0] rounded-[8px] p-3 bg-white h-48">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={hourly}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="hour" tick={{ fontSize: 11, fill: '#64748B' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#64748B' }} />
                  <Tooltip />
                  <Bar dataKey="count" fill="#14263D" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="border-t border-[#E2E8F0] pt-3">
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-xs font-semibold text-[#172033]">Cảnh báo an toàn</h3>
              <button onClick={() => onNavigate('safety')} className="text-xs text-[#2563EB] hover:underline">
                Xem tất cả
              </button>
            </div>
            {openAlerts.length === 0 ? (
              <div className="flex items-center gap-2 text-xs text-[#059669]">
                <CheckCircle2 className="w-4 h-4" />
                <span>Không có sự cố đang mở</span>
              </div>
            ) : (
              <div className="space-y-1.5">
                {openAlerts.slice(0, 3).map((ev) => (
                  <div key={ev.event_id} className="flex items-center gap-2 text-xs text-[#DC2626]">
                    <ShieldAlert className="w-4 h-4 shrink-0" />
                    <span className="truncate">[{ev.slot_id}] {ev.incident_type} {ev.plate_canonical}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </section>

      <Modal open={!!selectedSlot} title={`Quản lý nhanh ô ${selectedSlot?.slot_id}`} onClose={() => setSelectedSlot(null)}>
        {selectedSlot && (
          <div className="space-y-4 text-xs">
            <div className="space-y-1">
              <div>Trạng thái: <strong>{SLOT_STYLE[selectedSlot.status].label}</strong></div>
              <div>Biển số hiện tại: <strong className="tabular">{selectedSlot.current_plate || 'Trống'}</strong></div>
              <div>Cảm biến an toàn: <strong>{selectedSlot.sensor_status}</strong></div>
            </div>
            <div className="flex flex-wrap justify-end gap-2">
              <Button onClick={() => { setSelectedSlot(null); onNavigate('slots'); }}>Mở Quản lý ô đỗ</Button>
              {selectedSlot.current_plate && (
                <Button variant="primary" onClick={() => quickExit(selectedSlot.current_plate)}>Xác nhận xe ra</Button>
              )}
            </div>
          </div>
        )}
      </Modal>

      <Modal open={entryModal} title="Cấp ô đỗ & Mở cổng vào cho xe đã đăng ký" onClose={() => setEntryModal(false)}>
        <form onSubmit={quickEntry} className="space-y-4 text-xs">
          <div>
            <label className="block font-medium mb-1.5">Biển số xe (VD: 93A-123.45)</label>
            <input required value={entryPlate} onChange={(e) => setEntryPlate(e.target.value)} className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0]" placeholder="Nhập biển số đã xác minh" />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setEntryModal(false)}>Hủy</Button>
            <Button type="submit" variant="primary">Cấp ô & Mở cổng</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
};

export const CamerasPage: React.FC<{
  snapshot: AdminSnapshot;
  bust: number;
  notify: (msg: string, type?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ snapshot, bust, notify, onRefresh }) => {
  const [paused, setPaused] = useState(false);
  const [showBox, setShowBox] = useState(true);
  const [showOcr, setShowOcr] = useState(true);
  const [showTrack, setShowTrack] = useState(true);
  const [fullscreenCam, setFullscreenCam] = useState<string | null>(null);
  const [logOpen, setLogOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);
  const [manualPlate, setManualPlate] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [lastAiResult, setLastAiResult] = useState<{ camId: string; payload: Record<string, unknown> } | null>(null);
  const [sources, setSources] = useState<Record<string, string>>({
    PARKING_LOT: '1',
    GATE_IN: '0',
    GATE_OUT: '2',
  });
  const fileRefs = useRef<Record<string, HTMLInputElement | null>>({});

  async function startCamera(camId: string) {
    try {
      await apiFetch(`/api/camera/${camId}/start`, {
        method: 'POST',
        body: JSON.stringify({ source: sources[camId] || '0' }),
      });
      notify(`Đang kết nối nguồn ${camId}...`, 'info');
      setTimeout(onRefresh, 600);
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi mở camera', 'error');
    }
  }

  function handleUploadFrame(camId: string, file?: File) {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const res = await apiFetch<Record<string, unknown>>(`/api/camera/${camId}/process-image`, {
          method: 'POST',
          body: JSON.stringify({ image_base64: reader.result, confirm_frames: 3 }),
        });
        setLastAiResult({ camId, payload: res });
        notify(`Đã chạy AI nhận diện trên ${camId}`, 'success');
        onRefresh();
      } catch (e) {
        notify(e instanceof Error ? e.message : 'Lỗi xử lý ảnh', 'error');
      }
    };
    reader.readAsDataURL(file);
  }

  function captureEvidence(camId: string) {
    const a = document.createElement('a');
    a.href = cameraFrameUrl(camId, Date.now());
    a.download = `evidence_${camId}_${Date.now()}.jpg`;
    a.click();
    notify(`Đã tải ảnh minh chứng từ ${camId}`, 'info');
  }

  async function submitManualVerify() {
    setConfirmOpen(false);
    try {
      const res = await apiFetch<{ ok: boolean; slot_id?: string }>('/api/admin/manual-entry', {
        method: 'POST',
        body: JSON.stringify({ plate: manualPlate }),
      });
      notify(`Đã xác minh & cấp ô ${res.slot_id}`, 'success');
      setManualOpen(false);
      setManualPlate('');
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Xác minh thủ công thất bại', 'error');
    }
  }

  const renderFeed = (camId: string, title: string) => {
    const cam = snapshot.cameras[camId];
    const connected = cam?.connected ?? false;
    const lotTracks = Array.isArray(cam?.last_detections?.tracks)
      ? (cam.last_detections.tracks as Array<Record<string, unknown>>)
      : [];

    return (
      <div className="border border-[#E2E8F0] rounded-[10px] overflow-hidden bg-white flex flex-col">
        <div className="px-4 py-2.5 border-b border-[#E2E8F0] flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-[#172033]">
            <Camera className="w-4 h-4 text-[#14263D]" />
            <span>{title}</span>
          </div>
          <StatusTag tone={connected ? 'green' : 'red'}>
            {connected ? 'Đang kết nối' : 'Mất kết nối camera'}
          </StatusTag>
        </div>

        <div className="relative bg-[#0F1C30] aspect-video flex items-center justify-center overflow-hidden">
          {connected ? (
            <img
              src={cameraFrameUrl(camId, paused ? 0 : bust)}
              alt={camId}
              className="w-full h-full object-contain"
            />
          ) : (
            <div className="text-center px-4 text-xs text-slate-300 space-y-1">
              <div className="font-semibold text-white">Không có tín hiệu camera thật ({camId})</div>
              <div className="text-slate-400">{cam?.error || 'Chọn nguồn camera hoặc nạp ảnh thật để kiểm tra AI'}</div>
            </div>
          )}

          {showBox && lotTracks.length > 0 && typeof lotTracks[0] === 'object' && (
            <div className="absolute bottom-2 left-2 right-2 flex flex-wrap gap-1.5 pointer-events-none">
              {lotTracks.slice(0, 4).map((t, idx) => (
                <div key={idx} className="bg-[#14263D]/90 text-white text-[11px] px-2 py-1 rounded-[6px] border border-slate-600 tabular">
                  {showTrack && <span>Track #{String(t.track_id ?? idx + 1)} · </span>}
                  {showOcr && <strong>{String(t.plate_display || 'CHƯA RÕ')}</strong>}
                  {t.slot_id ? <span> · {String(t.slot_id)}</span> : null}
                  {t.confidence ? <span> · {Math.round(Number(t.confidence) * 100)}%</span> : null}
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="px-3 py-2 border-t border-[#E2E8F0] flex items-center justify-between gap-2 bg-[#F5F7FA]">
          <div className="flex items-center gap-1.5">
            <input
              value={sources[camId]}
              onChange={(e) => setSources({ ...sources, [camId]: e.target.value })}
              className="h-8 w-16 px-2 rounded-[6px] border border-[#E2E8F0] bg-white text-xs"
              placeholder="0"
            />
            <Button size="sm" onClick={() => startCamera(camId)}>Mở nguồn</Button>
          </div>
          <div className="flex items-center gap-1.5">
            <input
              type="file"
              accept="image/*"
              className="hidden"
              ref={(el) => (fileRefs.current[camId] = el)}
              onChange={(e) => { handleUploadFrame(camId, e.target.files?.[0]); e.target.value = ''; }}
            />
            <Button size="sm" variant="primary" onClick={() => fileRefs.current[camId]?.click()}>
              <Upload className="w-3.5 h-3.5" /> Nạp ảnh thật
            </Button>
            <Button size="sm" onClick={() => captureEvidence(camId)}>Chụp</Button>
            <Button size="sm" variant="ghost" onClick={() => setFullscreenCam(camId)} title="Toàn màn hình">
              <Maximize2 className="w-3.5 h-3.5" />
            </Button>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[#E2E8F0]">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant={showBox ? 'primary' : 'secondary'} onClick={() => setShowBox(!showBox)}>
            <Eye className="w-3.5 h-3.5" /> Khung nhận diện
          </Button>
          <Button size="sm" variant={showOcr ? 'primary' : 'secondary'} onClick={() => setShowOcr(!showOcr)}>
            Thông tin OCR
          </Button>
          <Button size="sm" variant={showTrack ? 'primary' : 'secondary'} onClick={() => setShowTrack(!showTrack)}>
            Track ID
          </Button>
          <Button size="sm" onClick={() => setPaused(!paused)}>
            {paused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
            {paused ? 'Tiếp tục video' : 'Tạm dừng video'}
          </Button>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" onClick={() => setLogOpen(true)}>Nhật ký nhận diện</Button>
          <Button size="sm" variant="primary" onClick={() => setManualOpen(true)}>Xác minh biển số thủ công</Button>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="xl:col-span-2">{renderFeed('PARKING_LOT', 'Camera Giám Sát Bãi Đỗ (PARKING_LOT)')}</div>
        <div className="space-y-4">
          {renderFeed('GATE_IN', 'Camera Cổng Vào (GATE_IN)')}
          {renderFeed('GATE_OUT', 'Camera Cổng Ra (GATE_OUT)')}
        </div>
      </div>

      {lastAiResult && (
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-[#F5F7FA] text-xs space-y-1.5">
          <div className="flex items-center justify-between">
            <strong className="text-[#14263D]">Kết quả xử lý AI mới nhất trên {lastAiResult.camId}</strong>
            <button onClick={() => setLastAiResult(null)} className="text-[#64748B] hover:text-[#172033]">Đóng</button>
          </div>
          <pre className="bg-white border border-[#E2E8F0] rounded-[6px] p-3 overflow-x-auto text-[11px] tabular">
            {JSON.stringify(lastAiResult.payload, null, 2)}
          </pre>
        </div>
      )}

      <Modal open={!!fullscreenCam} title={`Toàn màn hình: ${fullscreenCam}`} onClose={() => setFullscreenCam(null)}>
        {fullscreenCam && (
          <img
            src={cameraFrameUrl(fullscreenCam, bust)}
            alt={fullscreenCam}
            className="w-full rounded-[8px] bg-[#0F1C30]"
          />
        )}
      </Modal>

      <Modal open={logOpen} title="Nhật ký nhận diện OCR gần nhất" onClose={() => setLogOpen(false)}>
        {snapshot.detection_events.length === 0 ? (
          <EmptyState message="Chưa có dữ liệu nhận diện." />
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F5F7FA] text-[#64748B] border-b border-[#E2E8F0]">
              <tr><th className="py-2 px-2">Camera</th><th className="py-2 px-2">Track</th><th className="py-2 px-2">OCR gốc</th><th className="py-2 px-2">Chuẩn hóa</th><th className="py-2 px-2">Tin cậy</th></tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {snapshot.detection_events.map((d) => (
                <tr key={d.event_id}>
                  <td className="py-2 px-2">{d.camera_id}</td>
                  <td className="py-2 px-2 tabular">#{d.track_id}</td>
                  <td className="py-2 px-2">{d.raw_ocr}</td>
                  <td className="py-2 px-2 font-semibold">{d.plate_canonical || '—'}</td>
                  <td className="py-2 px-2 tabular">{Math.round(d.confidence * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Modal>

      <Modal open={manualOpen} title="Xác minh biển số & mở cổng vào thủ công" onClose={() => setManualOpen(false)}>
        <div className="space-y-4">
          <div>
            <label className="block text-xs font-medium mb-1.5">Biển số phương tiện đã đăng ký</label>
            <input
              value={manualPlate}
              onChange={(e) => setManualPlate(e.target.value)}
              placeholder="VD: 93A-123.45"
              className="w-full h-9 px-3 rounded-[8px] border border-[#E2E8F0] text-xs"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button onClick={() => setManualOpen(false)}>Đóng</Button>
            <Button variant="primary" onClick={() => setConfirmOpen(true)}>Xác minh & Mở cổng</Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={confirmOpen}
        title="Xác nhận mở cổng vào"
        message={`Xác nhận kiểm tra hồ sơ và cấp ô đỗ cho biển số ${manualPlate}?`}
        onConfirm={submitManualVerify}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  );
};
