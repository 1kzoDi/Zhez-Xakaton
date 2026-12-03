import React from 'react';
import type { EvidenceReviewStatus, UserRole, ViolationStatus } from '../types/api';

export const ViolationStatusBadge: React.FC<{ status: ViolationStatus }> = ({ status }) => {
  const map: Record<ViolationStatus, { label: string; classes: string; dot: string }> = {
    RESOLVED: {
      label: 'Устранено водителем',
      classes: 'bg-emerald-500/12 text-emerald-400 border-emerald-500/30',
      dot: 'bg-emerald-500',
    },
    DETECTED: {
      label: 'Контроль остановки',
      classes: 'bg-amber-500/12 text-amber-300 border-amber-500/30',
      dot: 'bg-amber-500',
    },
    CONFIRMED: {
      label: 'Зафиксировано',
      classes: 'bg-red-500/12 text-red-400 border-red-500/30',
      dot: 'bg-red-500',
    },
  };
  const cfg = map[status];
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border ${cfg.classes}`}
    >
      <span className={`w-2 h-2 rounded-full ${cfg.dot}`} />
      {cfg.label}
    </span>
  );
};

export const ReviewStatusBadge: React.FC<{ status: EvidenceReviewStatus }> = ({ status }) => {
  const map: Record<EvidenceReviewStatus, { label: string; classes: string }> = {
    NOT_APPLICABLE: {
      label: 'Штраф не требуется',
      classes: 'bg-graphite-850 text-slate-400 border-graphite-700',
    },
    PENDING_REVIEW: {
      label: 'На проверке инспектора',
      classes: 'bg-sky-500/12 text-sky-300 border-sky-500/30',
    },
    NEEDS_MANUAL_REVIEW: {
      label: 'Ручная сверка ГРНЗ',
      classes: 'bg-amber-500/12 text-amber-300 border-amber-500/30',
    },
    VERIFIED: {
      label: 'Проверено сотрудником',
      classes: 'bg-emerald-500/12 text-emerald-300 border-emerald-500/30',
    },
    REJECTED: {
      label: 'Отклонено',
      classes: 'bg-graphite-850 text-slate-400 border-graphite-600',
    },
  };
  const cfg = map[status];
  return (
    <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium border ${cfg.classes}`}>
      {cfg.label}
    </span>
  );
};

export const RoleBadge: React.FC<{ role: UserRole }> = ({ role }) => {
  const labels: Record<UserRole, string> = {
    ADMIN: 'АДМИНИСТРАТОР УЦТ',
    OPERATOR: 'ОПЕРАТОР ЦЕНТРА',
    INSPECTOR: 'ИНСПЕКТОР ДП',
  };
  return (
    <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-mono font-semibold tracking-wide bg-gov/12 text-gov border border-gov/25">
      {labels[role]}
    </span>
  );
};

export const PlateBadge: React.FC<{ plate: string | null }> = ({ plate }) => {
  if (!plate) {
    return (
      <span className="inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-medium bg-amber-500/10 text-amber-300 border border-amber-500/25">
        ГРНЗ уточняется
      </span>
    );
  }
  return (
    <span
      style={{ backgroundColor: '#FFFFFF', color: '#0F172A', borderColor: '#CBD5E1' }}
      className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md font-mono text-xs font-bold tracking-wider border shadow-sm"
    >
      <span
        style={{ backgroundColor: '#1D4ED8', color: '#FFFFFF' }}
        className="px-1 py-0.5 rounded text-[9px] font-sans font-extrabold leading-none"
      >
        KZ
      </span>
      <span>{plate}</span>
    </span>
  );
};

export function formatUtcToLocal(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('ru-RU', {
    timeZone: 'Asia/Almaty',
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—';
  const total = Math.max(0, Math.round(seconds));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')} (${total} с)`;
}
