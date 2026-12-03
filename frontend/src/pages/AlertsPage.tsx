import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell, CheckCheck, ExternalLink, RefreshCw } from 'lucide-react';
import { ApiErrorState, EmptyState, LoadingState } from '../components/StateViews';
import { PlateBadge, ReviewStatusBadge, formatUtcToLocal } from '../components/StatusBadges';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import type { AlertItem } from '../types/api';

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

  const loadAlerts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const ackFilter = tab === 'unread' ? false : tab === 'acknowledged' ? true : undefined;
      const resp = await api.listAlerts(ackFilter, 1, 50);
      setItems(resp.items);
      setTotal(resp.total);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка загрузки оповещений');
    } finally {
      setLoading(false);
    }
  }, [tab]);

  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  const handleAckOne = async (id: string) => {
    setBusyId(id);
    try {
      await api.acknowledgeAlert(id);
      showToast('Оповещение принято в работу');
      await loadAlerts();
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
      await loadAlerts();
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
            Очередь зафиксированных карточек, требующих внимания дежурного оператора
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadAlerts()}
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
        <ApiErrorState message={error} onRetry={loadAlerts} />
      ) : items.length === 0 ? (
        <EmptyState
          title="Нет оповещений по выбранному фильтру"
          description="Новые уведомления поступают автоматически, когда автомобиль остаётся неподвижным в зоне запрета дольше установленного времени."
        />
      ) : (
        <div className="bento-card divide-y divide-graphite-700 overflow-hidden">
          {items.map((alt) => (
            <div
              key={alt.id}
              className="p-5 sm:px-6 flex flex-wrap items-center justify-between gap-4 hover:bg-graphite-850/70 transition-colors"
            >
              <div className="flex items-start gap-4 min-w-0">
                <div
                  className={`mt-0.5 w-10 h-10 rounded-xl flex items-center justify-center shrink-0 ${
                    alt.acknowledged
                      ? 'bg-graphite-850 text-slate-400'
                      : 'bg-red-500/12 text-red-500'
                  }`}
                >
                  <Bell className="w-5 h-5" />
                </div>
                <div className="space-y-1.5 min-w-0">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <PlateBadge plate={alt.plate_number} />
                    <ReviewStatusBadge status={alt.review_status} />
                    <span className="text-xs font-mono text-slate-400">
                      {formatUtcToLocal(alt.created_at_utc)}
                    </span>
                  </div>
                  <div className="text-sm font-semibold text-slate-100 truncate">
                    {alt.camera_name} — <span className="text-gov">{alt.zone_name}</span>
                  </div>
                  {alt.acknowledged && (
                    <div className="text-xs text-slate-400">
                      Принято сотрудником @{alt.acknowledged_by} ({formatUtcToLocal(alt.acknowledged_at_utc)})
                    </div>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-2.5 ml-auto">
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
                <Link
                  to={`/violations/${alt.violation_id}`}
                  className="h-9 inline-flex items-center gap-1.5 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
                >
                  Карточка <ExternalLink className="w-3.5 h-3.5" />
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
