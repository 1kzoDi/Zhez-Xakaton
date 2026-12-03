import React, { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  CheckCircle,
  Download,
  FileSpreadsheet,
  Printer,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import {
  ApiErrorState,
  LoadingState,
  ProtectedEvidenceImage,
} from '../components/StateViews';
import {
  PlateBadge,
  ReviewStatusBadge,
  ViolationStatusBadge,
  formatDuration,
  formatUtcToLocal,
} from '../components/StatusBadges';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import type { ViolationCard } from '../types/api';

export const ViolationCardPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const { hasRole } = useAuth();
  const { showToast } = useToast();
  const canReview = hasRole('INSPECTOR', 'ADMIN');

  const [card, setCard] = useState<ViolationCard | null>(null);
  const [loading, setLoading] = useState(true);
  const [exportingXlsx, setExportingXlsx] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [plateInput, setPlateInput] = useState('');
  const [commentInput, setCommentInput] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const loadCard = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const data = await api.getViolationCard(id);
      setCard(data);
      setPlateInput(data.plate_number || '');
      setCommentInput(data.review_comment || '');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Не удалось загрузить карточку нарушения');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void loadCard();
  }, [loadCard]);

  const handleReview = async (decision: 'VERIFIED' | 'REJECTED') => {
    if (!card) return;
    setSubmitting(true);
    setError(null);
    try {
      const updated = await api.reviewViolation(
        card.violation_id,
        decision,
        plateInput.trim() || undefined,
        commentInput.trim() || undefined,
      );
      setCard(updated);
      showToast(
        decision === 'VERIFIED'
          ? 'Доказательная база подтверждена сотрудником'
          : 'Материалы отклонены сотрудником',
        decision === 'VERIFIED' ? 'success' : 'info',
      );
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка сохранения решения', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleExportXlsx = async () => {
    if (!card) return;
    setExportingXlsx(true);
    try {
      await api.downloadViolationCardXlsx(card.violation_id);
      showToast('Карточка с кадрами выгружена в Excel (.xlsx)');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка экспорта Excel', 'error');
    } finally {
      setExportingXlsx(false);
    }
  };

  const handleExportJson = () => {
    if (!card) return;
    const blob = new Blob([JSON.stringify(card, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `violation_card_${card.violation_id}.json`;
    a.click();
    URL.revokeObjectURL(url);
    showToast('Файл JSON сохранён');
  };

  if (loading) return <LoadingState label="Загрузка доказательной карточки…" />;
  if (error && !card) return <ApiErrorState message={error} onRetry={loadCard} />;
  if (!card) return null;

  return (
    <div className="space-y-6">
      {/* Top Action Bar */}
      <div className="no-print bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5">
          <Link
            to="/violations"
            className="w-10 h-10 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 inline-flex items-center justify-center text-slate-200"
            aria-label="Назад в журнал"
          >
            <ArrowLeft className="w-4 h-4" />
          </Link>
          <div>
            <div className="text-xs font-mono text-slate-400">Материал № {card.violation_id}</div>
            <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
              Доказательная карточка события
            </h1>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={handleExportJson}
            className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
          >
            <Download className="w-4 h-4 text-gov" />
            JSON
          </button>
          <button
            type="button"
            onClick={() => window.print()}
            className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
          >
            <Printer className="w-4 h-4 text-gov" />
            Печать / PDF
          </button>
          <button
            type="button"
            disabled={exportingXlsx}
            onClick={() => void handleExportXlsx()}
            className="h-10 inline-flex items-center gap-2 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
          >
            <FileSpreadsheet className="w-4 h-4" />
            {exportingXlsx ? 'Формирование…' : 'Скачать Excel (с фото)'}
          </button>
        </div>
      </div>

      {/* Metadata Bento */}
      <div className="bento-card p-6 grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-6">
        <div className="space-y-2">
          <div className="text-xs font-semibold text-slate-400">Госномер и автомобиль</div>
          <div>
            <PlateBadge plate={card.plate_number} />
          </div>
          <div className="text-xs text-slate-400">
            Тип: {card.vehicle_class.toUpperCase()} • Авто #{card.track_id}
            {card.plate_confidence !== null && ` • Чтение ${(card.plate_confidence * 100).toFixed(0)}%`}
          </div>
        </div>

        <div className="space-y-1.5">
          <div className="text-xs font-semibold text-slate-400">Место фиксации</div>
          <div className="text-base font-bold text-slate-100">{card.camera_name}</div>
          <div className="text-xs font-medium text-gov">{card.zone_name}</div>
        </div>

        <div className="space-y-2">
          <div className="text-xs font-semibold text-slate-400">Статусы материала</div>
          <div className="flex flex-wrap items-center gap-2">
            <ViolationStatusBadge status={card.violation_status} />
            <ReviewStatusBadge status={card.review_status} />
          </div>
          <div className="text-xs text-slate-300 tabular-nums">
            Общее время стоянки: <strong>{formatDuration(card.dwell_duration_seconds)}</strong>
          </div>
        </div>

        <div className="space-y-1 text-xs font-mono tabular-nums">
          <div className="font-sans font-semibold text-slate-400 mb-1">Хронология (Asia/Almaty)</div>
          <div className="text-slate-300">Въезд: {formatUtcToLocal(card.appeared_at_utc)}</div>
          <div className="text-amber-400 font-semibold">Кадр №1: {formatUtcToLocal(card.detected_at_utc)}</div>
          <div className="text-red-400 font-semibold">Кадр №2: {formatUtcToLocal(card.confirmed_at_utc)}</div>
          <div className="text-slate-400">Выезд: {formatUtcToLocal(card.departed_at_utc)}</div>
        </div>
      </div>

      {/* Two Evidence Frames */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bento-card p-5 space-y-3.5">
          <div className="flex items-center justify-between">
            <div>
              <span className="text-xs font-bold text-amber-400 uppercase tracking-wide">
                Кадр №1 — Начало фиксации остановки
              </span>
              <div className="text-xs font-mono text-slate-400 mt-0.5">
                {formatUtcToLocal(card.detected_evidence?.captured_at_utc)}
              </div>
            </div>
            {card.detected_evidence && (
              <span className="px-2.5 py-0.5 rounded-full bg-graphite-850 text-xs font-mono text-slate-300 tabular-nums">
                {card.detected_evidence.timeline_seconds} с
              </span>
            )}
          </div>
          <ProtectedEvidenceImage
            imageUrl={card.detected_evidence?.image_url}
            alt="Доказательный кадр 1 — обнаружение"
            className="w-full aspect-video object-cover rounded-xl border border-graphite-700 video-stage"
          />
        </div>

        <div className="bento-card p-5 space-y-3.5">
          <div className="flex items-center justify-between">
            <div>
              <span className="text-xs font-bold text-red-400 uppercase tracking-wide">
                Кадр №2 — Подтверждение стоянки в запрещённой зоне
              </span>
              <div className="text-xs font-mono text-slate-400 mt-0.5">
                {formatUtcToLocal(card.confirmed_evidence?.captured_at_utc)}
              </div>
            </div>
            {card.confirmed_evidence && (
              <span className="px-2.5 py-0.5 rounded-full bg-graphite-850 text-xs font-mono text-slate-300 tabular-nums">
                {card.confirmed_evidence.timeline_seconds} с
              </span>
            )}
          </div>
          <ProtectedEvidenceImage
            imageUrl={card.confirmed_evidence?.image_url}
            alt="Доказательный кадр 2 — фиксация"
            className="w-full aspect-video object-cover rounded-xl border border-graphite-700 video-stage"
          />
        </div>
      </div>

      {/* Inspector Decision Section */}
      <div className="bento-card p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-100">
              Проверка материалов уполномоченным сотрудником
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Система не выписывает штрафы автоматически — итоговое решение принимает инспектор по двум фотокадрам
            </p>
          </div>
          {card.reviewed_by_username && (
            <div className="text-xs font-mono text-slate-200 bg-graphite-850 border border-graphite-700 px-3.5 py-2 rounded-xl">
              Проверил: @{card.reviewed_by_username} ({formatUtcToLocal(card.reviewed_at_utc)})
            </div>
          )}
        </div>

        {!card.is_plate_readable && (
          <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-center gap-3 text-xs text-amber-300">
            <ShieldAlert className="w-5 h-5 shrink-0" />
            <span>
              Госномер требует визуальной сверки по фотокадрам. Укажите точный ГРНЗ перед подтверждением или отклоните карточку.
            </span>
          </div>
        )}

        {canReview && card.violation_status === 'CONFIRMED' ? (
          <div className="no-print grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div>
              <label className="block text-xs font-semibold text-slate-200 mb-1.5">
                Госномер ГРНЗ (ввод / уточнение)
              </label>
              <input
                type="text"
                value={plateInput}
                onChange={(e) => setPlateInput(e.target.value)}
                placeholder="Напр. 045 KBM 20"
                className="w-full h-11 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm font-mono uppercase text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-200 mb-1.5">
                Служебный комментарий
              </label>
              <input
                type="text"
                value={commentInput}
                onChange={(e) => setCommentInput(e.target.value)}
                placeholder="Основание принятого решения"
                className="w-full h-11 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>

            <div className="flex items-center gap-2.5">
              <button
                type="button"
                disabled={submitting}
                onClick={() => void handleReview('VERIFIED')}
                style={{ backgroundColor: '#059669', color: '#FFFFFF' }}
                className="flex-1 h-11 px-4 rounded-xl hover:opacity-95 font-semibold text-xs inline-flex items-center justify-center gap-1.5 shadow-sm"
              >
                <CheckCircle className="w-4 h-4" />
                Подтвердить
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => void handleReview('REJECTED')}
                style={{ backgroundColor: '#DC2626', color: '#FFFFFF' }}
                className="flex-1 h-11 px-4 rounded-xl hover:opacity-95 font-semibold text-xs inline-flex items-center justify-center gap-1.5 shadow-sm"
              >
                <XCircle className="w-4 h-4" />
                Отклонить
              </button>
            </div>
          </div>
        ) : (
          <div className="text-sm text-slate-400">
            {card.violation_status !== 'CONFIRMED'
              ? 'Инспекторская проверка проводится только по зафиксированным событиям с двумя кадрами.'
              : 'Открыт режим ознакомления (принятие решения доступно ролям Инспектор ДП и Администратор).'}
            {card.review_comment && (
              <div className="mt-2 text-slate-200 font-medium">
                Комментарий инспектора: {card.review_comment}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
