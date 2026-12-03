import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileSpreadsheet,
  RotateCcw,
  Search,
} from 'lucide-react';
import { ApiErrorState, EmptyState, LoadingState } from '../components/StateViews';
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
import type {
  CameraItem,
  EvidenceReviewStatus,
  ViolationJournalItem,
  ViolationStatus,
} from '../types/api';

export const ViolationsPage: React.FC = () => {
  const { hasRole } = useAuth();
  const { showToast } = useToast();
  const canReadCameras = hasRole('ADMIN', 'OPERATOR');

  const [cameras, setCameras] = useState<CameraItem[]>([]);
  const [plate, setPlate] = useState('');
  const [cameraId, setCameraId] = useState('');
  const [violationStatus, setViolationStatus] = useState<ViolationStatus | ''>('');
  const [reviewStatus, setReviewStatus] = useState<EvidenceReviewStatus | ''>('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [unreadableOnly, setUnreadableOnly] = useState(false);

  const [page, setPage] = useState(1);
  const pageSize = 12;

  const [items, setItems] = useState<ViolationJournalItem[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!canReadCameras) return;
    api
      .listCameras()
      .then(setCameras)
      .catch(() => setCameras([]));
  }, [canReadCameras]);

  const fetchJournal = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await api.listViolations({
        plate: plate.trim() || undefined,
        camera_id: cameraId || undefined,
        violation_status: violationStatus || undefined,
        review_status: reviewStatus || undefined,
        date_from: dateFrom ? new Date(dateFrom).toISOString() : undefined,
        date_to: dateTo ? new Date(dateTo).toISOString() : undefined,
        unreadable_only: unreadableOnly ? true : undefined,
        page,
        page_size: pageSize,
      });
      setItems(resp.items);
      setTotal(resp.total);
      setTotalPages(resp.total_pages);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка загрузки журнала нарушений');
    } finally {
      setLoading(false);
    }
  }, [plate, cameraId, violationStatus, reviewStatus, dateFrom, dateTo, unreadableOnly, page]);

  useEffect(() => {
    void fetchJournal();
  }, [fetchJournal]);

  const handleResetFilters = () => {
    setPlate('');
    setCameraId('');
    setViolationStatus('');
    setReviewStatus('');
    setDateFrom('');
    setDateTo('');
    setUnreadableOnly(false);
    setPage(1);
    showToast('Фильтры сброшены', 'info');
  };

  const handleExportXlsx = async () => {
    setExporting(true);
    try {
      await api.downloadPeriodReportXlsx({
        plate: plate.trim() || undefined,
        camera_id: cameraId || undefined,
        violation_status: violationStatus || undefined,
        review_status: reviewStatus || undefined,
        date_from: dateFrom ? new Date(dateFrom).toISOString() : undefined,
        date_to: dateTo ? new Date(dateTo).toISOString() : undefined,
      });
      showToast('Журнал выгружен в Excel (.xlsx)');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка выгрузки Excel', 'error');
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
            Реестр зафиксированных событий
          </h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Поиск по госномеру, фильтрация по камерам и переход к проверке двух доказательных кадров
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs font-mono font-semibold text-slate-400 tabular-nums">
            Найдено: {total}
          </span>
          <button
            type="button"
            disabled={exporting}
            onClick={() => void handleExportXlsx()}
            className="h-10 inline-flex items-center gap-2 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
          >
            <FileSpreadsheet className="w-4 h-4" />
            {exporting ? 'Выгрузка…' : 'Скачать Excel (.xlsx)'}
          </button>
        </div>
      </div>

      {/* Spacious Filter Bento */}
      <div className="bento-card p-5 sm:p-6 space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div>
            <label className="block text-xs font-semibold text-slate-300 mb-1.5">Поиск по ГРНЗ РК</label>
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={plate}
                onChange={(e) => {
                  setPlate(e.target.value);
                  setPage(1);
                }}
                placeholder="Напр. 777 KBM 20"
                className="w-full h-10 pl-9 pr-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-mono text-slate-100 placeholder:text-slate-500 focus:border-gov focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-300 mb-1.5">Пост камеры</label>
            {cameras.length > 0 ? (
              <select
                value={cameraId}
                onChange={(e) => {
                  setCameraId(e.target.value);
                  setPage(1);
                }}
                className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100 focus:border-gov focus:outline-none"
              >
                <option value="">Все камеры</option>
                {cameras.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                value={cameraId}
                onChange={(e) => {
                  setCameraId(e.target.value);
                  setPage(1);
                }}
                placeholder="ID камеры"
                className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100 focus:border-gov focus:outline-none"
              />
            )}
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-300 mb-1.5">Статус события</label>
            <select
              value={violationStatus}
              onChange={(e) => {
                setViolationStatus(e.target.value as ViolationStatus | '');
                setPage(1);
              }}
              className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100 focus:border-gov focus:outline-none"
            >
              <option value="">Все события</option>
              <option value="CONFIRMED">Зафиксировано (2 фото)</option>
              <option value="DETECTED">Контроль остановки</option>
              <option value="RESOLVED">Устранено водителем</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-300 mb-1.5">Статус проверки</label>
            <select
              value={reviewStatus}
              onChange={(e) => {
                setReviewStatus(e.target.value as EvidenceReviewStatus | '');
                setPage(1);
              }}
              className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100 focus:border-gov focus:outline-none"
            >
              <option value="">Любой статус</option>
              <option value="PENDING_REVIEW">На проверке инспектора</option>
              <option value="NEEDS_MANUAL_REVIEW">Ручная сверка ГРНЗ</option>
              <option value="VERIFIED">Проверено сотрудником</option>
              <option value="REJECTED">Отклонено</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-end justify-between gap-4 pt-3 border-t border-graphite-700/70">
          <div className="flex flex-wrap items-end gap-4">
            <div>
              <label className="block text-xs text-slate-400 mb-1">Период с</label>
              <input
                type="datetime-local"
                value={dateFrom}
                onChange={(e) => {
                  setDateFrom(e.target.value);
                  setPage(1);
                }}
                className="h-9 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-200 focus:border-gov focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400 mb-1">по</label>
              <input
                type="datetime-local"
                value={dateTo}
                onChange={(e) => {
                  setDateTo(e.target.value);
                  setPage(1);
                }}
                className="h-9 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-200 focus:border-gov focus:outline-none"
              />
            </div>
            <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-200 pb-2 cursor-pointer">
              <input
                type="checkbox"
                checked={unreadableOnly}
                onChange={(e) => {
                  setUnreadableOnly(e.target.checked);
                  setPage(1);
                }}
                className="w-4 h-4 accent-blue-600 rounded"
              />
              Только требующие ручной сверки ГРНЗ
            </label>
          </div>

          <button
            type="button"
            onClick={handleResetFilters}
            className="h-9 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Сбросить фильтры
          </button>
        </div>
      </div>

      {/* Spacious 5-Focus Table */}
      {loading ? (
        <LoadingState label="Загрузка журнала событий…" />
      ) : error ? (
        <ApiErrorState message={error} onRetry={fetchJournal} />
      ) : items.length === 0 ? (
        <EmptyState
          title="Записей по выбранным фильтрам нет"
          description="Попробуйте сбросить фильтры периода или статуса, чтобы увидеть все события."
        />
      ) : (
        <div className="bento-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-graphite-850/80 border-b border-graphite-700 text-xs font-semibold text-slate-400">
                  <th className="py-4 px-5">Госномер / Авто</th>
                  <th className="py-4 px-5">Пост и участок</th>
                  <th className="py-4 px-5">Дата и длительность</th>
                  <th className="py-4 px-5">Статус фиксации</th>
                  <th className="py-4 px-5">Решение инспектора</th>
                  <th className="py-4 px-5 text-right">Материалы</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-graphite-700 text-sm">
                {items.map((row) => (
                  <tr key={row.id} className="hover:bg-graphite-850/65 transition-colors">
                    <td className="py-4 px-5">
                      <div className="flex flex-col items-start gap-1.5">
                        <PlateBadge plate={row.plate_number} />
                        <span className="text-xs text-slate-400">
                          {row.vehicle_class.toUpperCase()} • Авто #{row.track_id}
                        </span>
                      </div>
                    </td>
                    <td className="py-4 px-5">
                      <div className="font-semibold text-slate-100">{row.camera_name}</div>
                      <div className="text-xs text-slate-400 mt-0.5">{row.zone_name}</div>
                    </td>
                    <td className="py-4 px-5 whitespace-nowrap">
                      <div className="font-mono text-xs text-slate-200 tabular-nums">
                        {formatUtcToLocal(row.detected_at_utc)}
                      </div>
                      <div className="text-xs text-slate-400 mt-0.5 tabular-nums">
                        Стоянка: <strong>{formatDuration(row.dwell_duration_seconds)}</strong>
                      </div>
                    </td>
                    <td className="py-4 px-5 whitespace-nowrap">
                      <ViolationStatusBadge status={row.violation_status} />
                    </td>
                    <td className="py-4 px-5 whitespace-nowrap">
                      <ReviewStatusBadge status={row.review_status} />
                    </td>
                    <td className="py-4 px-5 text-right whitespace-nowrap">
                      <Link
                        to={`/violations/${row.id}`}
                        className="h-9 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
                      >
                        Карточка <ExternalLink className="w-3.5 h-3.5" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="px-6 py-4 bg-graphite-850/60 border-t border-graphite-700 flex items-center justify-between text-xs">
            <span className="text-slate-400 font-medium tabular-nums">
              Страница {page} из {Math.max(1, totalPages)} • Всего записей: {total}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="h-9 w-9 inline-flex items-center justify-center rounded-xl bg-graphite-900 border border-graphite-700 text-slate-200 hover:bg-graphite-800"
                aria-label="Предыдущая страница"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="h-9 w-9 inline-flex items-center justify-center rounded-xl bg-graphite-900 border border-graphite-700 text-slate-200 hover:bg-graphite-800"
                aria-label="Следующая страница"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
