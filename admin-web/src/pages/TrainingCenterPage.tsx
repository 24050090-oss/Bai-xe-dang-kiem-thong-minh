import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  Cpu,
  Database,
  Play,
  RefreshCw,
  Rocket,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-react';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { apiFetch } from '../api';
import { AdminSnapshot } from '../types';
import { Button, ConfirmDialog, StatusTag } from '../components/ui';

interface TrainingStatus {
  ok: boolean;
  shadow_mode: boolean;
  process: {
    running: boolean;
    active_job: string;
    elapsed_sec: number;
    last_exit_code: number | null;
    log_tail: string[];
  };
  dataset: {
    raw_images: number;
    labeled_images: number;
    verified_images: number;
    need_review_images: number;
    quarantined_images: number;
    split_statistics?: {
      totals?: {
        images?: number;
        groups?: number;
        plates?: number;
        augmented_images?: number;
      };
      splits?: Record<string, { images?: number; real_images?: number; augmented_images?: number }>;
    };
  };
  training: {
    detector_history: Array<Record<string, string>>;
    ocr_history: Array<Record<string, string>>;
    detector_info?: Record<string, unknown>;
    ocr_info?: Record<string, unknown>;
  };
  evaluation: {
    detector?: Record<string, unknown>;
    ocr?: Record<string, unknown>;
  };
  hardware: {
    gpu_name: string;
    vram_gb: number;
    cuda_available: boolean;
    recommended?: {
      yolo_model?: string;
      imgsz?: number;
      batch?: number;
    };
  };
  active_weights: {
    detector_bien_so_onnx: boolean;
    detector_best_pt: boolean;
    ocr_best_pt: boolean;
  };
}

export const TrainingCenterPage: React.FC<{
  snapshot: AdminSnapshot;
  notify: (m: string, t?: 'success' | 'error' | 'info') => void;
  onRefresh: () => void;
}> = ({ notify, onRefresh }) => {
  const [status, setStatus] = useState<TrainingStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyJob, setBusyJob] = useState('');
  const [epochsDet, setEpochsDet] = useState(20);
  const [epochsOcr, setEpochsOcr] = useState(30);
  const [confirmDeploy, setConfirmDeploy] = useState(false);

  const loadStatus = useCallback(async () => {
    try {
      const res = await apiFetch<TrainingStatus>('/api/admin/training/status');
      setStatus(res);
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Không tải được trạng thái AI Training Center', 'error');
    } finally {
      setLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    loadStatus();
    const timer = setInterval(loadStatus, 3000);
    return () => clearInterval(timer);
  }, [loadStatus]);

  async function runJob(job: string, params: Record<string, unknown> = {}) {
    setBusyJob(job);
    try {
      const res = await apiFetch<{ ok: boolean; error?: string; job?: string }>('/api/admin/training/run', {
        method: 'POST',
        body: JSON.stringify({ job, params }),
      });
      if (!res.ok) {
        notify(res.error || 'Không khởi chạy được tác vụ', 'error');
      } else {
        notify(`Đã khởi chạy tác vụ: ${job}`, 'success');
        loadStatus();
      }
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi khởi chạy tác vụ', 'error');
    } finally {
      setBusyJob('');
    }
  }

  async function stopJob() {
    try {
      const res = await apiFetch<{ ok: boolean; error?: string }>('/api/admin/training/stop', {
        method: 'POST',
        body: JSON.stringify({}),
      });
      notify(res.ok ? 'Đã gửi tín hiệu dừng an toàn' : res.error || 'Không có tiến trình đang chạy', res.ok ? 'info' : 'error');
      loadStatus();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi dừng tiến trình', 'error');
    }
  }

  async function toggleShadowMode(enabled: boolean) {
    try {
      const res = await apiFetch<{ ok: boolean; shadow_mode: boolean }>('/api/admin/training/shadow-mode', {
        method: 'POST',
        body: JSON.stringify({ enabled }),
      });
      notify(
        res.shadow_mode
          ? 'Đã bật Shadow Mode: AI kiểm tra quyết định nhưng không mở relay thật'
          : 'Đã tắt Shadow Mode: Cho phép điều khiển cổng qua ESP32-S3',
        'info'
      );
      loadStatus();
      onRefresh();
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi chuyển chế độ Shadow Mode', 'error');
    }
  }

  async function deployModel() {
    setConfirmDeploy(false);
    try {
      const res = await apiFetch<{ ok: boolean; deployed?: string[]; error?: string }>('/api/admin/training/deploy', {
        method: 'POST',
        body: JSON.stringify({}),
      });
      if (res.ok) {
        notify(`Đã triển khai trọng số: ${(res.deployed || []).join(', ')}`, 'success');
        loadStatus();
      } else {
        notify(res.error || 'Không triển khai được trọng số', 'error');
      }
    } catch (e) {
      notify(e instanceof Error ? e.message : 'Lỗi triển khai mô hình', 'error');
    }
  }

  if (loading && !status) {
    return <div className="text-xs text-[#64748B] py-8">Đang tải dữ liệu AI Training Center...</div>;
  }

  const detHist = (status?.training.detector_history || []).map((r, i) => ({
    epoch: Number(r.epoch || i + 1),
    map50: Number(r['metrics/mAP50(B)'] || r['metrics/mAP50'] || 0) * 100,
    precision: Number(r['metrics/precision(B)'] || r['metrics/precision'] || 0) * 100,
    recall: Number(r['metrics/recall(B)'] || r['metrics/recall'] || 0) * 100,
    box_loss: Number(r['train/box_loss'] || 0),
  }));

  const ocrHist = (status?.training.ocr_history || []).map((r, i) => ({
    epoch: Number(r.epoch || i + 1),
    val_full_acc: Number(r.val_exact_row || r.val_full_plate_acc || 0) * 100,
    train_acc: Number(r.train_exact_row || r.val_char_acc || 0) * 100,
    train_loss: Number(r.train_loss || 0),
  }));

  const latestDet = detHist.length > 0 ? detHist[detHist.length - 1] : null;
  const latestOcr = ocrHist.length > 0 ? ocrHist[ocrHist.length - 1] : null;
  const detEval = status?.evaluation.detector || {};
  const ocrEval = status?.evaluation.ocr || {};

  return (
    <div className="space-y-6">
      {/* Thanh trạng thái phần cứng & Shadow Mode */}
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[#E2E8F0]">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span className="flex items-center gap-1.5 font-medium text-[#14263D]">
            <Cpu className="w-4 h-4 text-[#2563EB]" />
            {status?.hardware.gpu_name || 'Chưa kiểm tra GPU'}
            {status?.hardware.vram_gb ? ` (${status.hardware.vram_gb} GB VRAM)` : ''}
          </span>
          <StatusTag tone={status?.hardware.cuda_available ? 'green' : 'amber'}>
            {status?.hardware.cuda_available ? 'CUDA Ready' : 'CPU Mode'}
          </StatusTag>
          <StatusTag tone={status?.process.running ? 'blue' : 'gray'}>
            {status?.process.running
              ? `Đang chạy: ${status.process.active_job} (${status.process.elapsed_sec}s)`
              : status?.process.active_job
                ? `Xong: ${status.process.active_job} (exit ${status.process.last_exit_code ?? 0})`
                : 'Sẵn sàng'}
          </StatusTag>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => toggleShadowMode(!status?.shadow_mode)}
            className={`h-8 px-3 rounded-[6px] border text-xs font-medium flex items-center gap-1.5 ${
              status?.shadow_mode
                ? 'bg-[#FFFBEB] border-[#D97706] text-[#92400E]'
                : 'bg-[#ECFDF5] border-[#059669] text-[#065F46]'
            }`}
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            {status?.shadow_mode ? 'Shadow Mode: BẬT (Không mở relay)' : 'Shadow Mode: TẮT (Điều khiển thật)'}
          </button>
          <Button size="sm" onClick={loadStatus}>
            <RefreshCw className="w-3.5 h-3.5" /> Làm mới
          </Button>
        </div>
      </div>

      {/* Số liệu Dataset & Trọng số thật */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <div className="border border-[#E2E8F0] rounded-[8px] p-3 bg-white">
          <div className="text-[11px] text-[#64748B]">Ảnh thô thu thập</div>
          <div className="text-xl font-semibold text-[#172033] tabular mt-1">{status?.dataset.raw_images ?? 0}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-3 bg-white">
          <div className="text-[11px] text-[#64748B]">Ảnh đã gán nhãn</div>
          <div className="text-xl font-semibold text-[#172033] tabular mt-1">{status?.dataset.labeled_images ?? 0}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-3 bg-white">
          <div className="text-[11px] text-[#64748B]">Đã xác minh</div>
          <div className="text-xl font-semibold text-[#059669] tabular mt-1">{status?.dataset.verified_images ?? 0}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-3 bg-white">
          <div className="text-[11px] text-[#64748B]">Cần xác minh</div>
          <div className="text-xl font-semibold text-[#D97706] tabular mt-1">{status?.dataset.need_review_images ?? 0}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-3 bg-white">
          <div className="text-[11px] text-[#64748B]">Ảnh loại (Quarantine)</div>
          <div className="text-xl font-semibold text-[#DC2626] tabular mt-1">{status?.dataset.quarantined_images ?? 0}</div>
        </div>
        <div className="border border-[#E2E8F0] rounded-[8px] p-3 bg-white">
          <div className="text-[11px] text-[#64748B]">mAP50 / OCR Val</div>
          <div className="text-sm font-semibold text-[#14263D] tabular mt-1.5">
            {latestDet ? `${latestDet.map50.toFixed(1)}%` : '—'} / {latestOcr ? `${latestOcr.val_full_acc.toFixed(1)}%` : '—'}
          </div>
        </div>
      </div>

      {/* Điều khiển pipeline */}
      <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-[#F5F7FA] space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-semibold text-[#14263D]">Điều khiển quy trình MLOps (Dữ liệu & Huấn luyện thực tế)</div>
          <div className="flex items-center gap-3 text-xs">
            <label className="flex items-center gap-1.5 text-[#64748B]">
              YOLO Epochs:
              <input
                type="number"
                min={1}
                max={200}
                value={epochsDet}
                onChange={(e) => setEpochsDet(Number(e.target.value) || 20)}
                className="w-16 h-7 px-2 rounded border border-[#E2E8F0] bg-white text-[#172033]"
              />
            </label>
            <label className="flex items-center gap-1.5 text-[#64748B]">
              OCR Epochs:
              <input
                type="number"
                min={1}
                max={200}
                value={epochsOcr}
                onChange={(e) => setEpochsOcr(Number(e.target.value) || 30)}
                className="w-16 h-7 px-2 rounded border border-[#E2E8F0] bg-white text-[#172033]"
              />
            </label>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button size="sm" disabled={!!status?.process.running || !!busyJob} onClick={() => runJob('audit')}>
            <Cpu className="w-3.5 h-3.5" /> Kiểm tra GPU
          </Button>
          <Button size="sm" disabled={!!status?.process.running || !!busyJob} onClick={() => runJob('collect')}>
            <Database className="w-3.5 h-3.5" /> Thu thập ảnh
          </Button>
          <Button size="sm" disabled={!!status?.process.running || !!busyJob} onClick={() => runJob('clean')}>
            <Trash2 className="w-3.5 h-3.5" /> Làm sạch dataset
          </Button>
          <Button size="sm" disabled={!!status?.process.running || !!busyJob} onClick={() => runJob('auto_label', { limit: 200 })}>
            <Sparkles className="w-3.5 h-3.5" /> Gán nhãn tự động
          </Button>
          <Button size="sm" disabled={!!status?.process.running || !!busyJob} onClick={() => runJob('prepare', { augment_train: 1 })}>
            <CheckCircle2 className="w-3.5 h-3.5" /> Chia tập 70/20/10
          </Button>
          <Button
            size="sm"
            variant="primary"
            disabled={!!status?.process.running || !!busyJob}
            onClick={() => runJob('train_detector', { epochs: epochsDet })}
          >
            <Play className="w-3.5 h-3.5" /> Train YOLO11
          </Button>
          <Button
            size="sm"
            variant="primary"
            disabled={!!status?.process.running || !!busyJob}
            onClick={() => runJob('train_ocr', { epochs: epochsOcr })}
          >
            <Play className="w-3.5 h-3.5" /> Train CRNN OCR
          </Button>
          <Button size="sm" disabled={!!status?.process.running || !!busyJob} onClick={() => runJob('evaluate')}>
            <Activity className="w-3.5 h-3.5" /> Đánh giá tập Test
          </Button>
          <Button size="sm" variant="danger" disabled={!status?.process.running} onClick={stopJob}>
            <Square className="w-3.5 h-3.5" /> Dừng an toàn
          </Button>
          <Button
            size="sm"
            disabled={!status?.active_weights.detector_best_pt}
            onClick={() => setConfirmDeploy(true)}
          >
            <Rocket className="w-3.5 h-3.5" /> Triển khai trọng số
          </Button>
        </div>
      </div>

      {/* Trạng thái trọng số & Kết quả đánh giá Test */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold text-[#14263D]">Tiến trình Detector (YOLO11)</h3>
            <StatusTag tone={status?.active_weights.detector_best_pt ? 'green' : 'gray'}>
              {status?.active_weights.detector_best_pt ? 'models/detector/best.pt' : 'Chưa có trọng số'}
            </StatusTag>
          </div>
          {detHist.length > 0 ? (
            <div className="h-52">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={detHist}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="epoch" tick={{ fontSize: 11 }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Line type="monotone" dataKey="map50" name="mAP50 (%)" stroke="#14263D" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="precision" name="Precision (%)" stroke="#2563EB" strokeWidth={1.5} dot={false} />
                  <Line type="monotone" dataKey="recall" name="Recall (%)" stroke="#059669" strokeWidth={1.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-52 flex items-center justify-center text-xs text-[#64748B]">
              Chưa có lịch sử huấn luyện YOLO (results.csv).
            </div>
          )}
          {detEval && Object.keys(detEval).length > 0 && (
            <div className="text-xs text-[#172033] pt-2 border-t border-[#E2E8F0] flex flex-wrap gap-4 tabular">
              <span>Test mAP50: <strong>{String((detEval as Record<string, unknown>).mAP50 ?? '—')}</strong></span>
              <span>Precision: <strong>{String((detEval as Record<string, unknown>).precision ?? '—')}</strong></span>
              <span>Recall: <strong>{String((detEval as Record<string, unknown>).recall ?? '—')}</strong></span>
            </div>
          )}
        </div>

        <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold text-[#14263D]">Tiến trình OCR (CRNN CNN+BiGRU+CTC)</h3>
            <StatusTag tone={status?.active_weights.ocr_best_pt ? 'green' : 'gray'}>
              {status?.active_weights.ocr_best_pt ? 'models/ocr/best.pt' : 'Chưa có trọng số'}
            </StatusTag>
          </div>
          {ocrHist.length > 0 ? (
            <div className="h-52">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={ocrHist}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="epoch" tick={{ fontSize: 11 }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Line type="monotone" dataKey="val_full_acc" name="Val Exact Row (%)" stroke="#14263D" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="train_acc" name="Train Exact Row (%)" stroke="#2563EB" strokeWidth={1.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-52 flex items-center justify-center text-xs text-[#64748B]">
              Chưa có lịch sử huấn luyện OCR (training_results.csv).
            </div>
          )}
          {ocrEval && Object.keys(ocrEval).length > 0 && (
            <div className="text-xs text-[#172033] pt-2 border-t border-[#E2E8F0] flex flex-wrap gap-4 tabular">
              <span>Test Full Plate: <strong>{String((ocrEval as Record<string, unknown>).full_plate_accuracy ?? '—')}</strong></span>
              <span>Char Acc: <strong>{String((ocrEval as Record<string, unknown>).char_accuracy ?? '—')}</strong></span>
              <span>Samples: <strong>{String((ocrEval as Record<string, unknown>).test_samples ?? '—')}</strong></span>
            </div>
          )}
        </div>
      </div>

      {/* Nhật ký tiến trình */}
      <div className="border border-[#E2E8F0] rounded-[8px] p-4 bg-white space-y-2">
        <div className="flex items-center justify-between text-xs">
          <span className="font-semibold text-[#14263D]">Nhật ký tiến trình thực tế</span>
          <span className="text-[#64748B]">
            Trọng số đang phục vụ: {status?.active_weights.detector_bien_so_onnx ? 'models/bien_so.onnx' : 'Chưa có'}
          </span>
        </div>
        <pre className="bg-[#0F1C30] text-[#E2E8F0] rounded-[6px] p-3 text-[11px] leading-relaxed overflow-x-auto max-h-56">
          {(status?.process.log_tail || []).length > 0
            ? status?.process.log_tail.join('\n')
            : 'Chưa có nhật ký chạy nền.'}
        </pre>
      </div>

      <ConfirmDialog
        open={confirmDeploy}
        title="Triển khai trọng số AI mới"
        message="Hệ thống sẽ sao lưu models/bien_so.onnx hiện tại và thay bằng models/detector/best.onnx vừa đánh giá. Bạn chắc chắn muốn triển khai?"
        onCancel={() => setConfirmDeploy(false)}
        onConfirm={deployModel}
      />
    </div>
  );
};
