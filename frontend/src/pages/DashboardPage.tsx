import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Cpu,
  FileSpreadsheet,
  MonitorPlay,
  Percent,
  RefreshCw,
  Repeat,
  ShieldCheck,
} from 'lucide-react';
import { ApiErrorState, EmptyState, LoadingState } from '../components/StateViews';
import {
  PlateBadge,
  ReviewStatusBadge,
  formatUtcToLocal,
} from '../components/StatusBadges';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import type { AlertItem, AnalyticsSummary, DetailedAnalytics } from '../types/api';

export const DashboardPage: React.FC = () => {
  const { showToast } = useToast();

  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [detailed, setDetailed] = useState<DetailedAnalytics | null>(null);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [ackingId, setAckingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(
    async (silent = false) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setError(null);
      try {
        const periodParams = {
          date_from: dateFrom ? new Date(dateFrom).toISOString() : undefined,
          date_to: dateTo ? new Date(dateTo).toISOString() : undefined,
        };
        const [sumData, detData, alertsData] = await Promise.all([
          api.getAnalyticsSummary(),
          api.getDetailedAnalytics(periodParams),
          api.listAlerts(undefined, 1, 6),
        ]);
        setSummary(sumData);
        setDetailed(detData);
        setAlerts(alertsData.items);
        if (silent) showToast('Сводка обновлена');
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : 'Ошибка получения аналитики');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [dateFrom, dateTo, showToast],
  );

  const handleExportExcel = async () => {
    setExporting(true);
    try {
      await api.downloadPeriodReportXlsx({
        date_from: dateFrom ? new Date(dateFrom).toISOString() : undefined,
        date_to: dateTo ? new Date(dateTo).toISOString() : undefined,
      });
      showToast('Отчёт Excel (.xlsx) успешно сформирован и скачан');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось выгрузить Excel-отчёт', 'error');
    } finally {
      setExporting(false);
    }
  };

  useEffect(() => {
    void loadData(false);
  }, [loadData]);

  const handleAck = async (alertId: string) => {
    setAckingId(alertId);
    try {
      const updated = await api.acknowledgeAlert(alertId);
      setAlerts((prev) => prev.map((a) => (a.id === alertId ? updated : a)));
      showToast('Оповещение принято дежурным');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось отметить оповещение', 'error');
    } finally {
      setAckingId(null);
    }
  };

  if (loading) return <LoadingState label="Загрузка оперативной сводки…" />;
  if (error || !summary) return <ApiErrorState message={error || 'Нет данных'} onRetry={() => loadData(false)} />;

  const activeDetected = summary.by_violation_status.DETECTED || 0;
  const resolvedCount = summary.by_violation_status.RESOLVED || 0;
  const confirmedCount = summary.by_violation_status.CONFIRMED || 0;
  const totalDetectedEvents = summary.total_violations;
  const completedOutcomes = resolvedCount + confirmedCount;
  const resolutionRate =
    completedOutcomes > 0 ? Math.round((resolvedCount / completedOutcomes) * 100) : 0;

  const maxDailyTotal = Math.max(1, ...summary.daily_series.map((b) => b.total));

  return (
    <div className="space-y-6">
      {/* Clean Action Bar */}
      <div className="bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
            Оперативная сводка ситуационного центра
          </h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Показатели контроля остановки и стоянки по ПДД РК в реальном времени
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <input
            type="datetime-local"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            title="Начало периода"
            className="h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100 focus:border-gov focus:outline-none"
          />
          <input
            type="datetime-local"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            title="Конец периода"
            className="h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100 focus:border-gov focus:outline-none"
          />
          <button
            type="button"
            disabled={refreshing}
            onClick={() => void loadData(true)}
            className="h-10 inline-flex items-center gap-2 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
          >
            <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin text-gov' : ''}`} />
            Обновить
          </button>
          <button
            type="button"
            disabled={exporting}
            onClick={handleExportExcel}
            className="h-10 inline-flex items-center gap-2 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
          >
            <FileSpreadsheet className="w-4 h-4" />
            {exporting ? 'Формирование…' : 'Скачать Excel-отчёт'}
          </button>
        </div>
      </div>

      {/* Primary Bento KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-5">
        <div className="bento-card p-6 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-400">Всего обнаружено</span>
            <span className="w-10 h-10 rounded-xl bg-amber-500/12 text-amber-400 flex items-center justify-center">
              <AlertTriangle className="w-5 h-5" />
            </span>
          </div>
          <div className="text-3xl font-bold text-slate-100 tabular-nums">{totalDetectedEvents}</div>
          <div className="text-xs text-slate-400">
            Сейчас под контролем таймера:{' '}
            <strong className="text-slate-100 font-mono">{activeDetected}</strong>
          </div>
        </div>

        <div className="bento-card p-6 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-400">Уехали вовремя</span>
            <span className="w-10 h-10 rounded-xl bg-emerald-500/12 text-emerald-500 flex items-center justify-center">
              <CheckCircle2 className="w-5 h-5" />
            </span>
          </div>
          <div className="text-3xl font-bold text-emerald-400 tabular-nums">{resolvedCount}</div>
          <div className="text-xs text-slate-400">Освободили полосу без передачи на штраф</div>
        </div>

        <div className="bento-card p-6 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-400">Зафиксировано (2 фото)</span>
            <span className="w-10 h-10 rounded-xl bg-red-500/12 text-red-500 flex items-center justify-center">
              <AlertOctagon className="w-5 h-5" />
            </span>
          </div>
          <div className="text-3xl font-bold text-red-400 tabular-nums">{confirmedCount}</div>
          <div className="text-xs text-slate-400">
            На ручной сверке ГРНЗ:{' '}
            <strong className="text-amber-300 font-mono">{summary.unreadable_plate_count}</strong>
          </div>
        </div>

        <div className="bento-card p-6 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-400">Доля само-устранения</span>
            <span className="w-10 h-10 rounded-xl bg-gov/12 text-gov flex items-center justify-center">
              <Percent className="w-5 h-5" />
            </span>
          </div>
          <div className="text-3xl font-bold text-slate-100 tabular-nums">
            {completedOutcomes > 0 ? `${resolutionRate}%` : '—'}
          </div>
          <div className="text-xs text-slate-400">
            Среднее время стоянки:{' '}
            <strong className="text-slate-100 font-mono">{summary.average_dwell_seconds} с</strong>
          </div>
        </div>
      </div>

      {/* Period Strip (Day / Week / Month) */}
      {detailed && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {[
            { title: `За сегодня (${detailed.timezone})`, data: detailed.day },
            { title: 'За последние 7 дней', data: detailed.week },
            { title: 'За последние 30 дней', data: detailed.month },
          ].map((item) => (
            <div
              key={item.title}
              className="bento-card px-6 py-4 flex items-center justify-between gap-4"
            >
              <div>
                <div className="text-xs font-medium text-slate-400">{item.title}</div>
                <div className="text-2xl font-bold text-slate-100 tabular-nums mt-0.5">
                  {item.data.total}
                </div>
              </div>
              <div className="text-right text-xs space-y-1">
                <div className="text-red-400 font-medium tabular-nums">
                  Зафиксировано: {item.data.confirmed}
                </div>
                <div className="text-emerald-400 font-medium tabular-nums">
                  Устранено: {item.data.resolved}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Human-Friendly System Capabilities Bento Strip */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        <div className="bento-card p-5 flex items-start gap-3.5">
          <div className="w-10 h-10 rounded-xl bg-gov/12 text-gov flex items-center justify-center shrink-0">
            <Cpu className="w-5 h-5" />
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-100">30 кадров/с • NVIDIA CUDA</div>
            <p className="text-xs text-slate-400 mt-1 leading-relaxed">
              Плавный видеопоток с задержкой 14 мс и изолированным процессом распознавания ГРНЗ РК.
            </p>
          </div>
        </div>
        <div className="bento-card p-5 flex items-start gap-3.5">
          <div className="w-10 h-10 rounded-xl bg-emerald-500/12 text-emerald-500 flex items-center justify-center shrink-0">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-100">Строго по ПДД РК (ст. 597)</div>
            <p className="text-xs text-slate-400 mt-1 leading-relaxed">
              Проезжающий поток и откалиброванные карманы не создают ложных карточек.
            </p>
          </div>
        </div>
        <div className="bento-card p-5 flex items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-slate-100">Живой пост наблюдения</div>
            <p className="text-xs text-slate-400 mt-1">
              Перейти к просмотру камер и контролю жёлтой линии
            </p>
          </div>
          <Link
            to="/monitoring"
            className="h-10 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0 shadow-sm"
          >
            <MonitorPlay className="w-4 h-4" />
            Открыть
          </Link>
        </div>
      </div>

      {/* Charts or Clean Empty State */}
      {totalDetectedEvents === 0 ? (
        <EmptyState
          title="Нарушений за выбранный период не зафиксировано"
          description="Движение на контролируемых участках идёт в штатном режиме. Вы можете открыть живой видеопоток или настроить зоны контроля."
          action={
            <div className="flex flex-wrap items-center justify-center gap-3">
              <Link
                to="/monitoring"
                className="h-10 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-xs inline-flex items-center gap-2 shadow-sm"
              >
                <MonitorPlay className="w-4 h-4" />
                Открыть видеомониторинг
              </Link>
              <Link
                to="/zones"
                className="h-10 px-4 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-slate-200 font-semibold text-xs inline-flex items-center"
              >
                Настроить зоны камер
              </Link>
            </div>
          }
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 bento-card p-6">
            <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
              <div>
                <h2 className="text-base font-bold text-slate-100">Динамика событий по дням</h2>
                <p className="text-xs text-slate-400">Соотношение устранённых и зафиксированных остановок</p>
              </div>
              <div className="flex items-center gap-4 text-xs text-slate-300">
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full bg-emerald-500" /> Устранено
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full bg-amber-500" /> В зоне
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full bg-red-500" /> Зафиксировано
                </span>
              </div>
            </div>

            {summary.daily_series.length === 0 ? (
              <div className="h-52 flex items-center justify-center text-sm text-slate-400">
                Недостаточно данных для графика
              </div>
            ) : (
              <div className="h-56 flex items-end gap-3 pt-4 pb-2 px-2 border-b border-graphite-700">
                {summary.daily_series.map((b) => {
                  const hTotal = Math.max(14, Math.round((b.total / maxDailyTotal) * 168));
                  const pRes = b.total > 0 ? (b.resolved / b.total) * 100 : 0;
                  const pDet = b.total > 0 ? (b.detected / b.total) * 100 : 0;
                  const pCnf = b.total > 0 ? (b.confirmed / b.total) * 100 : 0;

                  return (
                    <div key={b.date} className="flex-1 flex flex-col items-center min-w-0">
                      <span className="text-xs font-mono font-semibold text-slate-200 mb-1.5 tabular-nums">
                        {b.total}
                      </span>
                      <div
                        style={{ height: `${hTotal}px` }}
                        className="w-full max-w-[42px] rounded-t-lg overflow-hidden flex flex-col bg-graphite-850"
                        title={`${b.date}: Устранено ${b.resolved}, В зоне ${b.detected}, Зафиксировано ${b.confirmed}`}
                      >
                        {pCnf > 0 && <div style={{ height: `${pCnf}%` }} className="bg-red-500" />}
                        {pDet > 0 && <div style={{ height: `${pDet}%` }} className="bg-amber-500" />}
                        {pRes > 0 && <div style={{ height: `${pRes}%` }} className="bg-emerald-500" />}
                      </div>
                      <span className="text-[11px] font-mono text-slate-400 mt-2 truncate w-full text-center">
                        {b.date.slice(5)}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className="bento-card p-6 flex flex-col justify-between space-y-6">
            <div>
              <h2 className="text-base font-bold text-slate-100 mb-1">Распределение по камерам</h2>
              <p className="text-xs text-slate-400 mb-4">Доля событий по постам наблюдения</p>

              <div className="space-y-3.5">
                {Object.entries(summary.by_camera).map(([camId, count]) => {
                  const pct = Math.round((count / Math.max(1, totalDetectedEvents)) * 100);
                  return (
                    <div key={camId} className="space-y-1.5">
                      <div className="flex justify-between text-xs font-medium">
                        <span className="font-mono text-slate-100 truncate">{camId}</span>
                        <span className="font-mono text-slate-400 tabular-nums">
                          {count} ({pct}%)
                        </span>
                      </div>
                      <div className="h-2 rounded-full bg-graphite-850 overflow-hidden">
                        <div style={{ width: `${pct}%` }} className="h-full bg-gov rounded-full" />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="pt-4 border-t border-graphite-700 space-y-2.5 text-xs">
              <div className="text-slate-400 font-semibold">Верификация материалов инспектором:</div>
              <div className="flex justify-between">
                <span className="text-slate-300">Ожидают проверки:</span>
                <span className="font-mono font-semibold text-sky-300 tabular-nums">
                  {summary.by_review_status.PENDING_REVIEW || 0}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-300">Ручная сверка ГРНЗ:</span>
                <span className="font-mono font-semibold text-amber-300 tabular-nums">
                  {summary.by_review_status.NEEDS_MANUAL_REVIEW || 0}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-300">Проверено сотрудником:</span>
                <span className="font-mono font-semibold text-emerald-400 tabular-nums">
                  {summary.by_review_status.VERIFIED || 0}
                </span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Time-of-Day & Repeat Offenders */}
      {detailed && totalDetectedEvents > 0 && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bento-card p-6 space-y-4">
            <div className="flex items-center gap-2">
              <Clock className="w-4 h-4 text-gov" />
              <h2 className="text-base font-bold text-slate-100">
                Активность по времени суток ({detailed.timezone})
              </h2>
            </div>
            <div className="space-y-3.5">
              {detailed.by_day_part.map((part) => {
                const maxPart = Math.max(1, ...detailed.by_day_part.map((p) => p.count));
                const pct = Math.round((part.count / maxPart) * 100);
                return (
                  <div key={part.key} className="space-y-1.5">
                    <div className="flex justify-between text-xs font-medium">
                      <span className="text-slate-200">{part.label}</span>
                      <span className="font-mono text-slate-100 tabular-nums">{part.count}</span>
                    </div>
                    <div className="h-2 rounded-full bg-graphite-850 overflow-hidden">
                      <div style={{ width: `${pct}%` }} className="h-full bg-gov rounded-full" />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="bento-card p-6 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Repeat className="w-4 h-4 text-gov" />
                <h2 className="text-base font-bold text-slate-100">Повторные остановки по ГРНЗ</h2>
              </div>
              <span className="text-xs text-slate-400">Только распознанные номера</span>
            </div>

            {detailed.repeat_offenders.length === 0 ? (
              <div className="py-8 text-center text-sm text-slate-400">
                Повторных нарушителей за выбранный период нет
              </div>
            ) : (
              <div className="divide-y divide-graphite-700">
                {detailed.repeat_offenders.map((rep) => (
                  <div key={rep.plate_compact} className="py-3 flex items-center justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <PlateBadge plate={rep.plate_number} />
                      <div className="text-xs text-slate-400">
                        Последний раз: <span className="font-mono">{rep.last_seen_local}</span>
                      </div>
                    </div>
                    <div className="text-xs font-mono text-slate-200 tabular-nums">
                      Эпизодов: <strong>{rep.total_incidents}</strong> (фикс: {rep.confirmed_count})
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Recent Alerts */}
      <div className="bento-card overflow-hidden">
        <div className="px-6 py-4 border-b border-graphite-700 flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-100">Последние оперативные оповещения</h2>
            <p className="text-xs text-slate-400">Сформированные карточки зафиксированных остановок</p>
          </div>
          <Link
            to="/alerts"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-gov hover:underline"
          >
            Все оповещения <ArrowRight className="w-4 h-4" />
          </Link>
        </div>

        {alerts.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-400">Новых оповещений нет</div>
        ) : (
          <div className="divide-y divide-graphite-700">
            {alerts.map((alt) => (
              <div
                key={alt.id}
                className="px-6 py-4 flex flex-wrap items-center justify-between gap-3 hover:bg-graphite-850/70 transition-colors"
              >
                <div className="flex items-center gap-3.5 min-w-0">
                  <span
                    className={`w-2.5 h-2.5 rounded-full shrink-0 ${
                      alt.acknowledged ? 'bg-slate-400' : 'bg-red-500'
                    }`}
                  />
                  <PlateBadge plate={alt.plate_number} />
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-100 truncate">
                      {alt.camera_name} — <span className="text-slate-400">{alt.zone_name}</span>
                    </div>
                    <div className="text-xs font-mono text-slate-400">
                      {formatUtcToLocal(alt.created_at_utc)}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2.5">
                  <ReviewStatusBadge status={alt.review_status} />
                  {!alt.acknowledged && (
                    <button
                      type="button"
                      disabled={ackingId === alt.id}
                      onClick={() => void handleAck(alt.id)}
                      className="h-9 px-3 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                    >
                      {ackingId === alt.id ? 'Приём…' : 'Принять'}
                    </button>
                  )}
                  <Link
                    to={`/violations/${alt.violation_id}`}
                    className="h-9 px-3.5 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold inline-flex items-center shadow-sm"
                  >
                    Открыть карточку
                  </Link>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
