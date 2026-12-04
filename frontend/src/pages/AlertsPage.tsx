import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Bell,
  Camera,
  CheckCheck,
  Clock,
  ExternalLink,
  RefreshCw,
  X,
} from 'lucide-react';
import { ApiErrorState, EmptyState, LoadingState } from '../components/StateViews';
import { PlateBadge, ReviewStatusBadge, formatDuration, formatUtcToLocal } from '../components/StatusBadges';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import type { AlertItem } from '../types/api';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

type FilterTab = 'unread' | 'all' | 'acknowledged';

export const AlertsPage: React.FC = () => {
  const { showToast } = useToast();

  const [tab, setTab] = useState<FilterTab>('unread');
  const [items, setItems] = useState<AlertItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busyAll, setBusyAll] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [zoomPhotoUrl, setZoomPhotoUrl] = useState<string | null>(null);

  const loadAlerts = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
        setError(null);
      }
      try {
        const ackFilter = tab === 'unread' ? false : tab === 'acknowledged' ? true : undefined;
        const resp = await api.listAlerts(ackFilter, 1, 50);
        setItems(resp.items);
        setTotal(resp.total);
      } catch (err: unknown) {
        if (!silent) {
          setError(err instanceof Error ? err.message : 'Ошибка загрузки оповещений');
        }
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [tab],
  );

  useEffect(() => {
    void loadAlerts(false);
    const timer = window.setInterval(() => {
      void loadAlerts(true);
    }, 3000);
    return () => window.clearInterval(timer);
  }, [loadAlerts]);

  const handleAckOne = async (id: string) => {
    setBusyId(id);
    try {
      await api.acknowledgeAlert(id);
      showToast('Оповещение принято в работу');
      await loadAlerts(true);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось подтвердить оповещение', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleAckAll = async () => {
    setBusyAll(true);
    try {
      const res = await api.acknowledgeAllAlerts();
      showToast(`Отмечено прочитанными: ${res.acknowledged_count}`);
      await loadAlerts(true);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось обработать оповещения', 'error');
    } finally {
      setBusyAll(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
            Центр оперативных оповещений
          </h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Все нарушения ПДД РК (с фото, статьёй КоАП и номером авто) поступают сюда мгновенно, как в Telegram
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadAlerts(false)}
            className="h-10 inline-flex items-center gap-2 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-gov' : ''}`} />
            Обновить
          </button>
          <button
            type="button"
            disabled={busyAll || items.length === 0}
            onClick={() => void handleAckAll()}
            className="h-10 inline-flex items-center gap-2 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
          >
            <CheckCheck className="w-4 h-4" />
            {busyAll ? 'Обработка…' : 'Отметить все прочитанными'}
          </button>
        </div>
      </div>

      {/* Clean Pill Filter Tabs */}
      <div className="flex flex-wrap items-center gap-2">
        {(
          [
            ['unread', 'Новые (непрочитанные)'],
            ['all', 'Все оповещения'],
            ['acknowledged', 'Принятые дежурным'],
          ] as [FilterTab, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`h-10 px-4 rounded-xl text-xs font-semibold transition-all ${
              tab === key
                ? 'bg-gov text-white shadow-sm'
                : 'bg-graphite-900 text-slate-300 border border-graphite-700 hover:bg-graphite-850'
            }`}
          >
            {label}
          </button>
        ))}
        <span className="ml-auto text-xs font-mono font-semibold text-slate-400 tabular-nums">
          Записей: {total}
        </span>
      </div>

      {loading ? (
        <LoadingState label="Получение очереди оповещений…" />
      ) : error ? (
        <ApiErrorState message={error} onRetry={() => void loadAlerts(false)} />
      ) : items.length === 0 ? (
        <EmptyState
          title="Нет оповещений по выбранному фильтру"
          description="Как только ИИ зафиксирует нарушение ПДД РК на камере, карточка с фотографией и нормой закона сразу появится здесь."
        />
      ) : (
        <div className="space-y-4">
          {items.map((alt) => {
            const fullPhotoUrl = alt.photo_url ? `${API_BASE}${alt.photo_url}` : null;
            return (
              <div
                key={alt.id}
                className={`bento-card p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-5 transition-colors ${
                  !alt.acknowledged ? 'border-red-500/40' : ''
                }`}
              >
                <div className="flex flex-col sm:flex-row items-start gap-4 min-w-0 flex-1">
                  {/* Photo Thumbnail (Telegram-style instant snapshot) */}
                  {fullPhotoUrl ? (
                    <button
                      type="button"
                      onClick={() => setZoomPhotoUrl(fullPhotoUrl)}
                      className="w-full sm:w-44 aspect-video rounded-xl overflow-hidden border border-graphite-700 bg-black shrink-0 hover:opacity-90 transition-opacity"
                      title="Нажмите, чтобы увеличить фото нарушения"
                    >
                      <img
                        src={fullPhotoUrl}
                        alt={`Нарушение ${alt.camera_name}`}
                        className="w-full h-full object-cover"
                      />
                    </button>
                  ) : (
                    <div
                      className={`w-12 h-12 rounded-xl flex items-center justify-center shrink-0 ${
                        alt.acknowledged
                          ? 'bg-graphite-850 text-slate-400'
                          : 'bg-red-500/12 text-red-500'
                      }`}
                    >
                      <Bell className="w-5 h-5" />
                    </div>
                  )}

                  <div className="space-y-2 min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      {!alt.acknowledged && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-red-500/15 text-red-400 border border-red-500/30 text-[11px] font-bold">
                          <AlertTriangle className="w-3 h-3" /> Нарушение ПДД РК
                        </span>
                      )}
                      <PlateBadge plate={alt.plate_number} />
                      <ReviewStatusBadge status={alt.review_status} />
                      <span className="text-xs font-mono text-slate-400">
                        {formatUtcToLocal(alt.created_at_utc)}
                      </span>
                    </div>

                    <div className="text-sm font-semibold text-slate-100">
                      {alt.camera_name} — <span className="text-gov">{alt.zone_name}</span>
                    </div>

                    {alt.description && (
                      <div className="text-xs text-slate-300">{alt.description}</div>
                    )}

                    <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                      {alt.pdd_rule && (
                        <span className="px-2 py-0.5 rounded-lg bg-graphite-850 border border-graphite-700 text-slate-300">
                          {alt.pdd_rule}
                        </span>
                      )}
                      {alt.koap_article && (
                        <span className="px-2 py-0.5 rounded-lg bg-red-500/12 border border-red-500/25 text-red-300 font-semibold">
                          {alt.koap_article}
                        </span>
                      )}
                      {alt.dwell_seconds !== null && alt.dwell_seconds !== undefined && (
                        <span className="inline-flex items-center gap-1 text-slate-400">
                          <Clock className="w-3 h-3 text-gov" />
                          Стоянка: {formatDuration(alt.dwell_seconds)}
                        </span>
                      )}
                    </div>

                    {alt.acknowledged && (
                      <div className="text-xs text-slate-400">
                        Принято сотрудником @{alt.acknowledged_by} ({formatUtcToLocal(alt.acknowledged_at_utc)})
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2.5 shrink-0">
                  {!alt.acknowledged && (
                    <button
                      type="button"
                      disabled={busyId === alt.id}
                      onClick={() => void handleAckOne(alt.id)}
                      className="h-9 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                    >
                      {busyId === alt.id ? 'Приём…' : 'Подтвердить приём'}
                    </button>
                  )}
                  {alt.has_violation_card !== false ? (
                    <Link
                      to={`/violations/${alt.violation_id}`}
                      className="h-9 inline-flex items-center gap-1.5 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
                    >
                      Карточка <ExternalLink className="w-3.5 h-3.5" />
                    </Link>
                  ) : (
                    <Link
                      to={`/monitoring?camera=${encodeURIComponent(alt.camera_id)}`}
                      className="h-9 inline-flex items-center gap-1.5 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
                    >
                      <Camera className="w-3.5 h-3.5" /> К камере
                    </Link>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Fullscreen Photo Preview Modal */}
      {zoomPhotoUrl && (
        <div
          className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setZoomPhotoUrl(null)}
        >
          <div
            className="relative max-w-4xl w-full rounded-2xl overflow-hidden border border-graphite-700 bg-graphite-950 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setZoomPhotoUrl(null)}
              className="absolute top-3 right-3 p-2 rounded-xl bg-black/70 hover:bg-black text-white"
              title="Закрыть"
            >
              <X className="w-5 h-5" />
            </button>
            <img src={zoomPhotoUrl} alt="Фото нарушения" className="w-full h-auto max-h-[85vh] object-contain" />
          </div>
        </div>
      )}
    </div>
  );
};
