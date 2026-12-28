import React from 'react';
import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react';

export interface ToastItem {
  id: number;
  type: 'success' | 'error' | 'info';
  message: string;
}

export const Button: React.FC<
  React.ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: 'primary' | 'secondary' | 'danger' | 'ghost';
    size?: 'sm' | 'md';
  }
> = ({ variant = 'secondary', size = 'md', className = '', children, ...props }) => {
  const base =
    'inline-flex items-center justify-center gap-1.5 font-medium rounded-[8px] transition-colors duration-150 disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap';
  const sz = size === 'sm' ? 'h-8 px-3 text-xs' : 'h-9 px-3.5 text-xs';
  const styles = {
    primary: 'bg-[#14263D] hover:bg-[#0F1C30] text-white',
    secondary: 'bg-white hover:bg-[#F5F7FA] text-[#172033] border border-[#E2E8F0]',
    danger: 'bg-[#DC2626] hover:bg-red-700 text-white',
    ghost: 'bg-transparent hover:bg-[#F5F7FA] text-[#172033]',
  }[variant];
  return (
    <button className={`${base} ${sz} ${styles} ${className}`} {...props}>
      {children}
    </button>
  );
};

export const StatusTag: React.FC<{
  tone: 'green' | 'navy' | 'amber' | 'red' | 'gray' | 'blue';
  children: React.ReactNode;
}> = ({ tone, children }) => {
  const map = {
    green: 'bg-emerald-50 text-[#059669] border-emerald-200',
    navy: 'bg-slate-100 text-[#14263D] border-slate-300',
    amber: 'bg-amber-50 text-[#D97706] border-amber-200',
    red: 'bg-red-50 text-[#DC2626] border-red-200',
    gray: 'bg-slate-100 text-[#64748B] border-slate-200',
    blue: 'bg-blue-50 text-[#2563EB] border-blue-200',
  }[tone];
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-[6px] border text-[11px] font-semibold ${map}`}>
      {children}
    </span>
  );
};

export const ConfirmDialog: React.FC<{
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}> = ({ open, title, message, confirmLabel = 'Xác nhận', danger = false, onConfirm, onCancel }) => {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white border border-[#E2E8F0] rounded-[10px] p-5">
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex items-center gap-2">
            <AlertTriangle className={`w-5 h-5 ${danger ? 'text-[#DC2626]' : 'text-[#D97706]'}`} />
            <h3 className="text-sm font-semibold text-[#172033]">{title}</h3>
          </div>
          <button onClick={onCancel} className="text-[#64748B] hover:text-[#172033]">
            <X className="w-4 h-4" />
          </button>
        </div>
        <p className="text-xs text-[#64748B] leading-relaxed mb-5">{message}</p>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onCancel}>Hủy</Button>
          <Button variant={danger ? 'danger' : 'primary'} onClick={onConfirm}>{confirmLabel}</Button>
        </div>
      </div>
    </div>
  );
};

export const Modal: React.FC<{
  open: boolean;
  title: string;
  onClose: () => void;
  children: React.ReactNode;
}> = ({ open, title, onClose, children }) => {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4">
      <div className="w-full max-w-xl bg-white border border-[#E2E8F0] rounded-[10px] overflow-hidden max-h-[90vh] flex flex-col">
        <div className="px-5 py-3.5 border-b border-[#E2E8F0] flex items-center justify-between">
          <h3 className="text-sm font-semibold text-[#172033]">{title}</h3>
          <button onClick={onClose} className="text-[#64748B] hover:text-[#172033]">
            <X className="w-4 h-4" />
          </button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
      </div>
    </div>
  );
};

export const ToastContainer: React.FC<{ toasts: ToastItem[]; onRemove: (id: number) => void }> = ({
  toasts,
  onRemove,
}) => (
  <div className="fixed bottom-4 right-4 z-50 space-y-2 max-w-sm">
    {toasts.map((t) => (
      <div
        key={t.id}
        className={`flex items-center gap-2.5 px-3.5 py-2.5 rounded-[8px] border text-xs font-medium bg-white ${
          t.type === 'error'
            ? 'border-red-300 text-[#DC2626]'
            : t.type === 'success'
            ? 'border-emerald-300 text-[#059669]'
            : 'border-[#E2E8F0] text-[#172033]'
        }`}
      >
        {t.type === 'error' ? <AlertTriangle className="w-4 h-4 shrink-0" /> : t.type === 'success' ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <Info className="w-4 h-4 shrink-0" />}
        <span className="flex-1">{t.message}</span>
        <button onClick={() => onRemove(t.id)} className="text-[#64748B] hover:text-[#172033]">
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
    ))}
  </div>
);

export const SkeletonGrid: React.FC = () => (
  <div className="space-y-4 animate-pulse">
    <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
      {[1, 2, 3, 4, 5, 6].map((i) => (
        <div key={i} className="h-20 bg-[#F5F7FA] border border-[#E2E8F0] rounded-[8px]" />
      ))}
    </div>
    <div className="h-56 bg-[#F5F7FA] border border-[#E2E8F0] rounded-[10px]" />
  </div>
);

export const EmptyState: React.FC<{ message: string }> = ({ message }) => (
  <div className="py-10 text-center text-xs text-[#64748B] border border-dashed border-[#E2E8F0] rounded-[8px] bg-[#F5F7FA]">
    {message}
  </div>
);
