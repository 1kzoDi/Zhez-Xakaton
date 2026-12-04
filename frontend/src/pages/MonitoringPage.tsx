import React, { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  Camera,
  CheckCircle2,
  Clock,
  Cpu,
  Eye,
  EyeOff,
  FolderSync,
  LayoutGrid,
  Maximize2,
  Play,
  RefreshCw,
  ShieldCheck,
  Square,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import {
  ApiErrorState,
  EmptyState,
  LoadingState,
  StreamOfflineState,
} from '../components/StateViews';
import { PlateBadge, formatDuration } from '../components/StatusBadges';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import { makeDemoRoadSvgDataUrl } from '../services/demoStore';
import type {
  CalibrationRuleItem,
  CameraItem,
  CameraTelemetry,
  LiveVehicleTelemetry,
} from '../types/api';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

function pointInPolygon(px: number, py: number, poly: { x: number; y: number }[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const xi = poly[i].x;
    const yi = poly[i].y;
    const xj = poly[j].x;
    const yj = poly[j].y;
    const intersect =
      yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi + 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

function segmentsIntersect(
  ax: number,
  ay: number,
  bx: number,
  by: number,
  cx: number,
  cy: number,
  dx: number,
  dy: number,
): boolean {
  const ccw = (p1x: number, p1y: number, p2x: number, p2y: number, p3x: number, p3y: number) =>
    (p3y - p1y) * (p2x - p1x) > (p2y - p1y) * (p3x - p1x);
  return (
    ccw(ax, ay, cx, cy, dx, dy) !== ccw(bx, by, cx, cy, dx, dy) &&
    ccw(ax, ay, bx, by, cx, cy) !== ccw(ax, ay, bx, by, dx, dy)
  );
}

function isVehicleCrossingZone(
  bbox: [number, number, number, number],
  frameW: number,
  frameH: number,
  poly: { x: number; y: number }[],
): boolean {
  if (poly.length < 3 || frameW <= 0 || frameH <= 0) return false;
  const [x1, y1, x2, y2] = bbox;
  const nx1 = x1 / frameW;
  const ny1 = y1 / frameH;
  const nx2 = x2 / frameW;
  const ny2 = y2 / frameH;
  const ncx = (nx1 + nx2) * 0.5;
  const ncy = (ny1 + ny2) * 0.5;

  if (
    pointInPolygon(ncx, ny2, poly) ||
    pointInPolygon(nx1, ny2, poly) ||
    pointInPolygon(nx2, ny2, poly) ||
    pointInPolygon(ncx, ncy, poly)
  ) {
    return true;
  }

  const edges: [number, number, number, number][] = [
    [nx1, ny2, nx2, ny2],
    [nx1, ny1, nx1, ny2],
    [nx2, ny1, nx2, ny2],
  ];
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i];
    const b = poly[(i + 1) % poly.length];
    for (const [ex1, ey1, ex2, ey2] of edges) {
      if (segmentsIntersect(ex1, ey1, ex2, ey2, a.x, a.y, b.x, b.y)) {
        return true;
      }
    }
  }
  return false;
}

export const MonitoringPage: React.FC = () => {
  const { hasRole, isDemoMode } = useAuth();
  const { showToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const isAdmin = hasRole('ADMIN');

  const initialCameraParam = searchParams.get('camera') || '';
  const initialViewParam = searchParams.get('view') === 'grid' ? 'grid' : 'single';

  const [cameras, setCameras] = useState<CameraItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>(initialCameraParam);
  const selectedIdRef = React.useRef<string>(initialCameraParam);
  selectedIdRef.current = selectedId;
  const [viewMode, setViewMode] = useState<'single' | 'grid'>(initialViewParam);
  const [gridTick, setGridTick] = useState(0);
  const [telemetry, setTelemetry] = useState<CameraTelemetry | null>(null);
  const [loadingCams, setLoadingCams] = useState(true);
  const [localVideoUrl, setLocalVideoUrl] = useState<string | null>(null);
  const [localVideoName, setLocalVideoName] = useState<string | null>(null);
  const localVideoInputRef = React.useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    return () => {
      if (localVideoUrl) {
        URL.revokeObjectURL(localVideoUrl);
      }
    };
  }, [localVideoUrl]);

  const handleLocalVideoSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (localVideoUrl) {
      URL.revokeObjectURL(localVideoUrl);
    }
    const objUrl = URL.createObjectURL(file);
    setLocalVideoUrl(objUrl);
    setLocalVideoName(file.name);
    showToast(`Видео «${file.name}» открыто локально в браузере`);
    e.target.value = '';
  };

  const handleClearLocalVideo = () => {
    if (localVideoUrl) {
      URL.revokeObjectURL(localVideoUrl);
    }
    setLocalVideoUrl(null);
    setLocalVideoName(null);
    showToast('Локальное видео закрыто', 'info');
  };
  const [error, setError] = useState<string | null>(null);
  const [showZonesOverlay, setShowZonesOverlay] = useState(true);
  const [showBoxesOverlay, setShowBoxesOverlay] = useState(true);
  const [streamBroken, setStreamBroken] = useState(false);
  const [gridBrokenIds, setGridBrokenIds] = useState<Record<string, boolean>>({});
  const [streamNonce, setStreamNonce] = useState(0);
  const [streamBusy, setStreamBusy] = useState<'start' | 'stop' | 'sync' | null>(null);
  const autoStartedRef = React.useRef<Set<string>>(new Set());
  const manuallyStoppedRef = React.useRef<Set<string>>(new Set());

  // Camera Calibration Rules ("База ошибок камеры")
  const [calRules, setCalRules] = useState<CalibrationRuleItem[]>([]);
  const [calDraftTarget, setCalDraftTarget] = useState<LiveVehicleTelemetry | null>(null);
  const [calLandmark, setCalLandmark] = useState('');
  const [calReason, setCalReason] = useState('');
  const [calShortRule, setCalShortRule] = useState('');
  const [calSaving, setCalSaving] = useState(false);

  const loadCalibrationRules = useCallback(async (camId: string) => {
    if (!camId) return;
    try {
      const list = await api.listCalibrationRules(camId);
      setCalRules(list);
    } catch {
      setCalRules([]);
    }
  }, []);

  useEffect(() => {
    if (selectedId) void loadCalibrationRules(selectedId);
  }, [selectedId, loadCalibrationRules]);

  const openFalsePositiveModal = (veh: LiveVehicleTelemetry) => {
    setCalDraftTarget(veh);
    setCalLandmark('Размеченный парковочный карман у края проезжей части');
    setCalReason('Парковка в этом кармане разрешена по п. 12.2 ПДД РК (нет помехи движению)');
    setCalShortRule('Не фиксировать нарушение в этом разрешённом парковочном кармане.');
  };

  const handleSaveCalibrationRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId || !calDraftTarget) return;
    const fw = telemetry?.width && telemetry.width > 0 ? telemetry.width : 960;
    const fh = telemetry?.height && telemetry.height > 0 ? telemetry.height : 540;
    const [x1, y1, x2, y2] = calDraftTarget.bbox;
    const padX = Math.max(0.03, ((x2 - x1) / fw) * 0.25);
    const padY = Math.max(0.03, ((y2 - y1) / fh) * 0.25);
    const nx1 = Math.max(0, Math.min(1, x1 / fw - padX));
    const ny1 = Math.max(0, Math.min(1, y1 / fh - padY));
    const nx2 = Math.max(0, Math.min(1, x2 / fw + padX));
    const ny2 = Math.max(0, Math.min(1, y2 / fh + padY));

    setCalSaving(true);
    try {
      const created = await api.createCalibrationRule(selectedId, {
        landmark: calLandmark,
        legal_reason: calReason,
        short_rule: calShortRule,
        polygon: [
          { x: nx1, y: ny1 },
          { x: nx2, y: ny1 },
          { x: nx2, y: ny2 },
          { x: nx1, y: ny2 },
        ],
        enabled: true,
      });
      setCalRules((prev) => [created, ...prev]);
      setCalDraftTarget(null);
      showToast('Правило добавлено в базу исключений камеры');
      await pollTelemetry();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка сохранения правила калибровки', 'error');
    } finally {
      setCalSaving(false);
    }
  };

  const handleDeleteCalibrationRule = async (ruleId: string) => {
    if (!selectedId) return;
    try {
      await api.deleteCalibrationRule(selectedId, ruleId);
      setCalRules((prev) => prev.filter((r) => r.id !== ruleId));
      showToast('Правило калибровки удалено', 'info');
      await pollTelemetry();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка удаления правила', 'error');
    }
  };

  const loadCameras = useCallback(async () => {
    setLoadingCams(true);
    setError(null);
    try {
      const list = await api.listCameras();
      setCameras(list);
      const urlCam = searchParams.get('camera');
      const current = selectedIdRef.current;
      if (urlCam && list.some((c) => c.id === urlCam)) {
        setSelectedId(urlCam);
      } else if (list.length > 0 && (!current || !list.some((c) => c.id === current))) {
        setSelectedId(list[0].id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка загрузки списка камер');
    } finally {
      setLoadingCams(false);
    }
  }, [searchParams]);

  useEffect(() => {
    void loadCameras();
  }, [loadCameras]);

  const pollTelemetry = useCallback(async () => {
    if (!selectedId) return;
    try {
      const t = await api.getCameraTelemetry(selectedId);
      setTelemetry(t);
      if (t.stream_online) {
        setStreamBroken(false);
        autoStartedRef.current.add(selectedId);
      } else if (
        isAdmin &&
        !isDemoMode &&
        !manuallyStoppedRef.current.has(selectedId) &&
        !autoStartedRef.current.has(selectedId)
      ) {
        autoStartedRef.current.add(selectedId);
        void api
          .startStream(selectedId)
          .then(() => setStreamNonce((n) => n + 1))
          .catch(() => {});
      }
    } catch {
      setTelemetry(null);
    }
  }, [selectedId, isAdmin, isDemoMode]);

  const handleSyncRecordings = async () => {
    setStreamBusy('sync');
    try {
      const list = await api.syncRecordings();
      setCameras(list);
      if (list.length > 0 && !selectedId) {
        setSelectedId(list[0].id);
      }
      setStreamNonce((n) => n + 1);
      await pollTelemetry();
      showToast(`Проверена папка recordings • камер доступно: ${list.length}`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка чтения папки recordings/', 'error');
    } finally {
      setStreamBusy(null);
    }
  };

  useEffect(() => {
    if (viewMode !== 'grid' || isDemoMode) return;
    const timer = window.setInterval(() => {
      setGridTick((t) => t + 1);
    }, 450);
    return () => window.clearInterval(timer);
  }, [viewMode, isDemoMode]);

  useEffect(() => {
    setTelemetry(null);
    setStreamBroken(false);
    setStreamNonce((n) => n + 1);
    void pollTelemetry();
    if (viewMode === 'grid') return;
    const timer = window.setInterval(() => {
      void pollTelemetry();
    }, 400);
    return () => window.clearInterval(timer);
  }, [pollTelemetry, viewMode]);

  const activeCamera = cameras.find((c) => c.id === selectedId) || null;
  const activeYellowSeconds = activeCamera?.settings.yellow_line_violation_seconds ?? 5;

  const handleUpdateYellowSeconds = async (nextSec: number) => {
    if (!selectedId || !isAdmin) return;
    const clamped = Math.max(1, Math.min(600, Math.round(nextSec)));
    try {
      const updated = await api.patchCameraSettings(selectedId, {
        yellow_line_violation_seconds: clamped,
      });
      setCameras((prev) =>
        prev.map((c) => (c.id === selectedId ? { ...c, settings: updated } : c)),
      );
      showToast(`Порог нарушения в жёлтой разметке: ${clamped} сек.`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось обновить время', 'error');
    }
  };

  const handleStartStream = async () => {
    if (viewMode === 'grid') {
      if (cameras.length === 0) return;
      setStreamBusy('start');
      try {
        cameras.forEach((c) => {
          manuallyStoppedRef.current.delete(c.id);
          autoStartedRef.current.add(c.id);
        });
        await Promise.allSettled(cameras.map((c) => api.startStream(c.id)));
        setGridBrokenIds({});
        setStreamBroken(false);
        setStreamNonce((n) => n + 1);
        setGridTick((t) => t + 1);
        showToast(`Видеопотоки всех камер запущены (${cameras.length})`);
      } catch (err: unknown) {
        showToast(err instanceof Error ? err.message : 'Не удалось запустить потоки', 'error');
      } finally {
        setStreamBusy(null);
      }
      return;
    }

    if (!selectedId) return;
    manuallyStoppedRef.current.delete(selectedId);
    autoStartedRef.current.add(selectedId);
    setStreamBusy('start');
    try {
      await api.startStream(selectedId);
      setGridBrokenIds((prev) => ({ ...prev, [selectedId]: false }));
      setStreamBroken(false);
      setStreamNonce((n) => n + 1);
      await pollTelemetry();
      showToast('Видеопоток камеры запущен');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось запустить поток', 'error');
    } finally {
      setStreamBusy(null);
    }
  };

  const handleStopStream = async () => {
    if (viewMode === 'grid') {
      if (cameras.length === 0) return;
      setStreamBusy('stop');
      try {
        const stoppedMap: Record<string, boolean> = {};
        cameras.forEach((c) => {
          manuallyStoppedRef.current.add(c.id);
          autoStartedRef.current.add(c.id);
          stoppedMap[c.id] = true;
        });
        await Promise.allSettled(cameras.map((c) => api.stopStream(c.id)));
        setGridBrokenIds(stoppedMap);
        setStreamBroken(true);
        setStreamNonce((n) => n + 1);
        showToast(`Видеопотоки всех камер остановлены (${cameras.length})`, 'info');
      } catch (err: unknown) {
        showToast(err instanceof Error ? err.message : 'Не удалось остановить потоки', 'error');
      } finally {
        setStreamBusy(null);
      }
      return;
    }

    if (!selectedId) return;
    manuallyStoppedRef.current.add(selectedId);
    autoStartedRef.current.add(selectedId);
    setStreamBusy('stop');
    try {
      await api.stopStream(selectedId);
      setGridBrokenIds((prev) => ({ ...prev, [selectedId]: true }));
      await pollTelemetry();
      showToast('Видеопоток остановлен', 'info');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось остановить поток', 'error');
    } finally {
      setStreamBusy(null);
    }
  };

  if (loadingCams) return <LoadingState label="Подключение к реестру камер…" />;
  if (error) return <ApiErrorState message={error} onRetry={loadCameras} />;

  if (cameras.length === 0) {
    return (
      <EmptyState
        title="Камеры наблюдения ещё не добавлены"
        description="Положите видеозапись в папку recordings и нажмите «Подключить из папки», либо зарегистрируйте RTSP-камеру в управлении."
        action={
          <div className="flex flex-wrap items-center justify-center gap-3">
            {!isDemoMode && (
              <button
                type="button"
                disabled={streamBusy !== null}
                onClick={handleSyncRecordings}
                className="h-10 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-xs inline-flex items-center gap-2 shadow-sm"
              >
                <FolderSync className="w-4 h-4" />
                Подключить из папки recordings
              </button>
            )}
            {isAdmin && (
              <Link
                to="/settings"
                className="h-10 px-4 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-slate-200 font-semibold text-xs inline-flex items-center"
              >
                Добавить RTSP-камеру
              </Link>
            )}
          </div>
        }
      />
    );
  }

  const frameW = telemetry?.width && telemetry.width > 0 ? telemetry.width : 960;
  const frameH = telemetry?.height && telemetry.height > 0 ? telemetry.height : 540;
  const isOnline = Boolean(telemetry?.stream_online && !streamBroken);

  const enabledZones = (activeCamera?.zones || []).filter((z) => z.enabled);
  const activeCalPolys = calRules.filter((r) => r.enabled).map((r) => r.polygon);
  const breachedZoneIds = new Set<string>();
  const transitZoneIds = new Set<string>();
  const breachedTrackIds = new Set<number>();
  const activeBreaches: {
    veh: LiveVehicleTelemetry;
    zoneId: string | null;
    zoneName: string;
    trackId: number;
    className: string;
    plateNumber: string | null;
    dwellSeconds: number | null;
    stage: string | null;
    pddRule: string | null;
    koapArticle: string | null;
    pddDescription: string | null;
    autoDetected: boolean;
  }[] = [];

  if (isOnline && telemetry?.vehicles) {
    for (const veh of telemetry.vehicles) {
      const [vx1, , vx2, vy2] = veh.bbox;
      const anchorX = ((vx1 + vx2) * 0.5) / frameW;
      const anchorY = vy2 / frameH;
      const isExempted =
        Boolean(veh.suppressed_by_rule_id) ||
        activeCalPolys.some((poly) => pointInPolygon(anchorX, anchorY, poly));

      if (isExempted) {
        continue;
      }

      let matchedZoneObj = null as (typeof enabledZones)[number] | null;
      for (const zone of enabledZones) {
        const hit =
          veh.zone_id === zone.id ||
          isVehicleCrossingZone(veh.bbox, frameW, frameH, zone.polygon);
        if (hit) {
          matchedZoneObj = zone;
          breachedZoneIds.add(zone.id);
        }
      }

      if (matchedZoneObj || veh.pdd_is_violation) {
        breachedTrackIds.add(veh.track_id);
        const isConfirmedPdd = Boolean(veh.pdd_is_violation);
        activeBreaches.push({
          veh,
          zoneId: matchedZoneObj ? matchedZoneObj.id : null,
          zoneName: matchedZoneObj ? matchedZoneObj.name : 'ИИ ПДД РК (автодетекция)',
          trackId: veh.track_id,
          className: veh.class_name,
          plateNumber: veh.plate_number,
          dwellSeconds: veh.dwell_seconds,
          stage: veh.stage,
          pddRule: isConfirmedPdd
            ? veh.pdd_rule || 'ПДД РК п. 12.4, разметка 1.4'
            : 'Пересечение разметки',
          koapArticle: isConfirmedPdd
            ? veh.koap_article || 'КоАП РК ст. 597'
            : 'Контроль остановки по ПДД РК',
          pddDescription: isConfirmedPdd
            ? veh.pdd_description ||
              (matchedZoneObj
                ? `Остановка в зоне запрета «${matchedZoneObj.name}»`
                : 'Выявлено нарушение правил остановки/стоянки')
            : `Пересечение жёлтой линии «${matchedZoneObj?.name || 'зона контроля'}» (идёт проверка остановки)`,
          autoDetected: Boolean(veh.pdd_auto_detected),
        });
      }
    }
  }
  const hasLineBreach = activeBreaches.length > 0;

  const mjpegSrc = isDemoMode
    ? makeDemoRoadSvgDataUrl(activeCamera?.name || 'Пост контроля', '777 KBM 20', '#FACC15')
    : `${API_BASE}/api/v1/streams/${encodeURIComponent(selectedId)}/mjpeg?t=${streamNonce}`;

  return (
    <div className="space-y-6">
      {/* Spacious Control Header */}
      <div className="bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
            Живой видеомониторинг камер
          </h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Контроль жёлтой линии, распознавание ГРНЗ РК и квалификация по ст. 597 КоАП РК
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Single vs Multi-Camera Grid Switcher */}
          <div className="inline-flex items-center p-1 rounded-xl bg-graphite-850 border border-graphite-700">
            <button
              type="button"
              onClick={() => {
                setViewMode('single');
                setSearchParams(selectedId ? { camera: selectedId } : {});
              }}
              className={`h-8 px-3 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 ${
                viewMode === 'single' ? 'bg-gov text-white shadow-sm' : 'text-slate-300 hover:text-white'
              }`}
            >
              <Maximize2 className="w-3.5 h-3.5" />
              Одна камера
            </button>
            <button
              type="button"
              onClick={() => {
                setViewMode('grid');
                setSearchParams({ view: 'grid' });
                setGridBrokenIds({});
                setStreamNonce((n) => n + 1);
              }}
              className={`h-8 px-3 rounded-lg text-xs font-semibold inline-flex items-center gap-1.5 ${
                viewMode === 'grid' ? 'bg-gov text-white shadow-sm' : 'text-slate-300 hover:text-white'
              }`}
            >
              <LayoutGrid className="w-3.5 h-3.5" />
              Сетка ({cameras.length})
            </button>
          </div>

          {viewMode === 'single' && (
            <select
              value={selectedId}
              onChange={(e) => {
                const next = e.target.value;
                setSelectedId(next);
                setSearchParams({ camera: next });
              }}
              className="h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-semibold text-slate-100 focus:border-gov focus:outline-none"
            >
              {cameras.map((cam) => (
                <option key={cam.id} value={cam.id}>
                  {cam.name}
                </option>
              ))}
            </select>
          )}

          <button
            type="button"
            onClick={() => setShowZonesOverlay((v) => !v)}
            className={`h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl border text-xs font-semibold ${
              showZonesOverlay
                ? 'bg-gov/12 text-gov border-gov/30'
                : 'bg-graphite-850 text-slate-300 border-graphite-700'
            }`}
          >
            {showZonesOverlay ? <Eye className="w-4 h-4" /> : <EyeOff className="w-4 h-4" />}
            Зоны разметки
          </button>

          <button
            type="button"
            onClick={() => setShowBoxesOverlay((v) => !v)}
            className={`h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl border text-xs font-semibold ${
              showBoxesOverlay
                ? 'bg-gov/12 text-gov border-gov/30'
                : 'bg-graphite-850 text-slate-300 border-graphite-700'
            }`}
          >
            Рамки авто
          </button>

          <input
            ref={localVideoInputRef}
            type="file"
            accept="video/mp4,video/webm,video/quicktime,video/x-matroska,video/*"
            onChange={handleLocalVideoSelect}
            className="hidden"
          />
          <button
            type="button"
            onClick={() => localVideoInputRef.current?.click()}
            className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-gov hover:bg-gov-hover text-white text-xs font-semibold shadow-sm"
            title="Выбрать локальный видеофайл (.mp4, .webm, .mov) прямо в браузере без загрузки на сервер"
          >
            <Upload className="w-4 h-4" />
            {localVideoName ? 'Другое видео' : 'Открыть видео'}
          </button>

          {localVideoUrl && (
            <button
              type="button"
              onClick={handleClearLocalVideo}
              className="h-10 inline-flex items-center gap-1.5 px-3 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-slate-300 text-xs font-semibold"
              title="Закрыть локальный видеофайл"
            >
              <X className="w-3.5 h-3.5 text-red-400" />
              Закрыть видео
            </button>
          )}

          {!isDemoMode && (
            <button
              type="button"
              disabled={streamBusy !== null}
              onClick={handleSyncRecordings}
              className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-slate-200 text-xs font-semibold"
              title="Найти и запустить видеофайлы из папки recordings/"
            >
              <FolderSync className={`w-4 h-4 text-gov ${streamBusy === 'sync' ? 'animate-spin' : ''}`} />
              Папка recordings
            </button>
          )}

          {isAdmin && !isDemoMode && (
            <>
              <button
                type="button"
                disabled={streamBusy !== null}
                onClick={handleStartStream}
                className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-emerald-500/12 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 text-xs font-semibold"
              >
                <Play className="w-3.5 h-3.5" />
                {streamBusy === 'start' ? 'Запуск…' : viewMode === 'grid' ? 'Старт все' : 'Старт'}
              </button>
              <button
                type="button"
                disabled={streamBusy !== null}
                onClick={handleStopStream}
                className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-red-500/12 hover:bg-red-500/20 border border-red-500/30 text-red-400 text-xs font-semibold"
              >
                <Square className="w-3.5 h-3.5" />
                {streamBusy === 'stop' ? 'Стоп…' : viewMode === 'grid' ? 'Стоп все' : 'Стоп'}
              </button>
            </>
          )}
        </div>
      </div>

      {/* Multi-Camera Grid View (watch multiple RTSP/MP4 cameras simultaneously) */}
      {viewMode === 'grid' ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          {cameras.map((cam) => {
            const camStreamSrc = isDemoMode
              ? makeDemoRoadSvgDataUrl(cam.name, '777 KBM 20', '#FACC15')
              : `${API_BASE}/api/v1/streams/${encodeURIComponent(cam.id)}/snapshot?t=${streamNonce}-${gridTick}`;
            const camZones = cam.zones.filter((z) => z.enabled);
            return (
              <div key={cam.id} className="bento-card p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-bold text-slate-100 truncate">{cam.name}</div>
                    <div className="text-[11px] font-mono text-slate-400">
                      {cam.id} • {cam.source_kind.toUpperCase()} • зон: {camZones.length}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {isAdmin && !isDemoMode && (
                      <>
                        <button
                          type="button"
                          onClick={() => {
                            manuallyStoppedRef.current.delete(cam.id);
                            autoStartedRef.current.add(cam.id);
                            void api
                              .startStream(cam.id)
                              .then(() => {
                                setGridBrokenIds((prev) => ({ ...prev, [cam.id]: false }));
                                setStreamNonce((n) => n + 1);
                                showToast(`Поток «${cam.name}» запущен`);
                              })
                              .catch((err) =>
                                showToast(err instanceof Error ? err.message : 'Ошибка запуска', 'error'),
                              );
                          }}
                          className="h-8 px-2.5 rounded-lg bg-emerald-500/12 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 text-[11px] font-semibold inline-flex items-center gap-1"
                          title="Запустить поток камеры"
                        >
                          <Play className="w-3 h-3" /> Старт
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            manuallyStoppedRef.current.add(cam.id);
                            autoStartedRef.current.add(cam.id);
                            void api
                              .stopStream(cam.id)
                              .then(() => {
                                setGridBrokenIds((prev) => ({ ...prev, [cam.id]: true }));
                                showToast(`Поток «${cam.name}» остановлен`, 'info');
                              })
                              .catch((err) =>
                                showToast(err instanceof Error ? err.message : 'Ошибка остановки', 'error'),
                              );
                          }}
                          className="h-8 px-2.5 rounded-lg bg-red-500/12 hover:bg-red-500/20 border border-red-500/30 text-red-400 text-[11px] font-semibold inline-flex items-center gap-1"
                          title="Остановить поток камеры"
                        >
                          <Square className="w-3 h-3" /> Стоп
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedId(cam.id);
                        setViewMode('single');
                        setSearchParams({ camera: cam.id });
                      }}
                      className="h-8 px-2.5 rounded-lg bg-gov hover:bg-gov-hover text-white text-[11px] font-semibold inline-flex items-center gap-1"
                    >
                      <Maximize2 className="w-3 h-3" /> Крупно
                    </button>
                  </div>
                </div>

                <div className="video-stage relative w-full aspect-video rounded-xl overflow-hidden border border-slate-800 bg-black">
                  {gridBrokenIds[cam.id] && !isDemoMode ? (
                    <div className="w-full h-full flex flex-col items-center justify-center p-4 text-center space-y-2">
                      <Camera className="w-8 h-8 text-slate-500" />
                      <div className="text-xs font-semibold text-slate-300">Поток не запущен или нет сигнала</div>
                      {isAdmin && (
                        <button
                          type="button"
                          onClick={() => {
                            void api
                              .startStream(cam.id)
                              .then(() => {
                                setGridBrokenIds((prev) => ({ ...prev, [cam.id]: false }));
                                setStreamNonce((n) => n + 1);
                                showToast(`Поток «${cam.name}» запущен`);
                              })
                              .catch((err) =>
                                showToast(err instanceof Error ? err.message : 'Ошибка запуска', 'error'),
                              );
                          }}
                          className="h-8 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold inline-flex items-center gap-1"
                        >
                          <Play className="w-3 h-3" /> Запустить поток
                        </button>
                      )}
                    </div>
                  ) : (
                    <img
                      src={camStreamSrc}
                      alt={cam.name}
                      onError={() => setGridBrokenIds((prev) => ({ ...prev, [cam.id]: true }))}
                      className="w-full h-full object-fill select-none"
                    />
                  )}
                  {showZonesOverlay && camZones.length > 0 && (
                    <svg
                      viewBox="0 0 1280 720"
                      preserveAspectRatio="none"
                      className="absolute inset-0 w-full h-full pointer-events-none"
                    >
                      {camZones.map((zone) => {
                        const pts = zone.polygon
                          .map((p) => `${p.x * 1280},${p.y * 720}`)
                          .join(' ');
                        return (
                          <polygon
                            key={zone.id}
                            points={pts}
                            fill="rgba(250, 204, 21, 0.14)"
                            stroke="#FACC15"
                            strokeWidth={2.5}
                            strokeDasharray="8 5"
                          />
                        );
                      })}
                    </svg>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
      /* Main Split Grid (Single Detailed Camera View) */
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Video Viewport + SVG Vector Overlay */}
        <div
          className={`xl:col-span-2 bento-card p-4 sm:p-5 space-y-4 transition-all ${
            hasLineBreach ? 'border-red-500 shadow-[0_0_28px_rgba(239,68,68,0.22)]' : ''
          }`}
        >
          {/* High-Contrast Red Violation Signal Banner (legible in both Light & Dark themes) */}
          {hasLineBreach && (
            <div
              style={{ backgroundColor: '#991B1B', color: '#FFFFFF', borderColor: '#EF4444' }}
              className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-xl border shadow-sm"
            >
              <div className="flex items-start gap-3">
                <span
                  style={{ backgroundColor: '#EF4444', color: '#FFFFFF' }}
                  className="inline-flex items-center justify-center w-7 h-7 rounded-full shrink-0 mt-0.5"
                >
                  <AlertTriangle className="w-4 h-4" />
                </span>
                <div className="text-xs leading-relaxed">
                  <div className="font-bold uppercase tracking-wide text-sm">
                    Внимание: пересечение жёлтой линии / контроль ПДД РК
                  </div>
                  <div className="mt-1 space-y-1 opacity-95">
                    {activeBreaches.slice(0, 3).map((b, idx) => {
                      const platePart = b.plateNumber ? ` • ГРНЗ ${b.plateNumber}` : '';
                      const timePart =
                        b.dwellSeconds !== null ? ` • ${Math.round(b.dwellSeconds)} с` : '';
                      return (
                        <div key={`${b.trackId}-${idx}`} className="flex flex-wrap items-center gap-2">
                          <span>
                            <strong>
                              Авто #{b.trackId} ({b.className}){platePart}{timePart}
                            </strong>{' '}
                            — {b.pddDescription}{' '}
                            <span className="font-mono text-[11px] opacity-90">
                              [{b.pddRule} • {b.koapArticle}]
                            </span>
                          </span>
                          <button
                            type="button"
                            onClick={() => openFalsePositiveModal(b.veh)}
                            style={{ backgroundColor: '#FFFFFF', color: '#7F1D1D' }}
                            className="px-2.5 py-0.5 rounded-lg text-[11px] font-semibold shadow-sm hover:opacity-90"
                          >
                            Не нарушение (обучить ИИ)
                          </button>
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>
              <span
                style={{ backgroundColor: '#7F1D1D', color: '#FFFFFF' }}
                className="px-2.5 py-1 rounded-lg text-xs font-mono font-bold uppercase border border-white/20"
              >
                Сигнал ({activeBreaches.length})
              </span>
            </div>
          )}

          <div
            className={`video-stage relative w-full aspect-video rounded-xl overflow-hidden border-2 ${
              hasLineBreach ? 'border-red-500' : 'border-slate-800'
            }`}
          >
            {localVideoUrl ? (
              <>
                <video
                  src={localVideoUrl}
                  controls
                  autoPlay
                  loop
                  playsInline
                  className="w-full h-full object-contain bg-black"
                />
                <svg
                  viewBox={`0 0 ${frameW} ${frameH}`}
                  preserveAspectRatio="none"
                  className="absolute inset-0 w-full h-full pointer-events-none"
                >
                  {showZonesOverlay &&
                    enabledZones.map((zone) => {
                      const pts = zone.polygon
                        .map((p) => `${p.x * frameW},${p.y * frameH}`)
                        .join(' ');
                      const first = zone.polygon[0];
                      return (
                        <g key={zone.id}>
                          <polygon
                            points={pts}
                            fill="rgba(250, 204, 21, 0.14)"
                            stroke="#FACC15"
                            strokeWidth={2.5}
                            strokeDasharray="8 5"
                          />
                          {first && (
                            <text
                              x={first.x * frameW + 8}
                              y={Math.max(20, first.y * frameH - 6)}
                              fill="#FACC15"
                              fontSize={16}
                              fontWeight={700}
                              fontFamily="monospace"
                            >
                              {zone.name}
                            </text>
                          )}
                        </g>
                      );
                    })}
                </svg>
                {localVideoName && (
                  <div className="pointer-events-none absolute top-3 left-3 px-3 py-1 rounded-lg bg-black/75 border border-white/15 text-[11px] font-mono text-white">
                    Локальный файл: {localVideoName}
                  </div>
                )}
              </>
            ) : isOnline ? (
              <>
                <img
                  key={`${selectedId}-${streamNonce}`}
                  src={mjpegSrc}
                  alt={activeCamera?.name || 'Видеопоток'}
                  onError={() => setStreamBroken(true)}
                  className="w-full h-full object-fill select-none"
                />
                <svg
                  viewBox={`0 0 ${frameW} ${frameH}`}
                  preserveAspectRatio="none"
                  className="absolute inset-0 w-full h-full pointer-events-none"
                >
                  {showZonesOverlay &&
                    enabledZones.map((zone) => {
                      const pts = zone.polygon
                        .map((p) => `${p.x * frameW},${p.y * frameH}`)
                        .join(' ');
                      const first = zone.polygon[0];
                      const isBreached = breachedZoneIds.has(zone.id);
                      const isTransit = !isBreached && transitZoneIds.has(zone.id);
                      return (
                        <g key={zone.id}>
                          <polygon
                            points={pts}
                            fill={
                              isBreached
                                ? 'rgba(239, 68, 68, 0.28)'
                                : isTransit
                                ? 'rgba(250, 204, 21, 0.24)'
                                : 'rgba(250, 204, 21, 0.15)'
                            }
                            stroke={isBreached ? '#EF4444' : '#FACC15'}
                            strokeWidth={isBreached ? 4 : 2.5}
                            strokeDasharray={isBreached ? undefined : '8 5'}
                          />
                          {first && (
                            <text
                              x={first.x * frameW + 8}
                              y={first.y * frameH + 22}
                              fill={isBreached ? '#FCA5A5' : '#FACC15'}
                              fontSize={14}
                              fontFamily="monospace"
                              fontWeight="bold"
                            >
                              {isBreached
                                ? `⚠ СИГНАЛ • ${zone.name}`
                                : isTransit
                                ? `КОНТРОЛЬ • ${zone.name}`
                                : zone.name}
                            </text>
                          )}
                        </g>
                      );
                    })}

                  {showZonesOverlay &&
                    calRules
                      .filter((r) => r.enabled)
                      .map((r) => {
                        const pts = r.polygon
                          .map((p) => `${p.x * frameW},${p.y * frameH}`)
                          .join(' ');
                        const first = r.polygon[0];
                        return (
                          <g key={r.id}>
                            <polygon
                              points={pts}
                              fill="rgba(16, 185, 129, 0.14)"
                              stroke="#10B981"
                              strokeWidth={2}
                              strokeDasharray="5 4"
                            />
                            {first && (
                              <text
                                x={first.x * frameW + 6}
                                y={first.y * frameH + 16}
                                fill="#6EE7B7"
                                fontSize={12}
                                fontFamily="monospace"
                              >
                                ✓ Разрешённый карман
                              </text>
                            )}
                          </g>
                        );
                      })}

                  {showBoxesOverlay &&
                    telemetry?.vehicles.map((veh) => {
                      const [x1, y1, x2, y2] = veh.bbox;
                      const inBreachedZone = breachedTrackIds.has(veh.track_id);
                      const stroke =
                        veh.stage === 'CONFIRMED' || inBreachedZone
                          ? '#EF4444'
                          : veh.stage === 'DETECTED'
                          ? '#FACC15'
                          : '#38BDF8';
                      const labelParts = [`#${veh.track_id} ${veh.class_name}`];
                      if (veh.plate_number) labelParts.push(veh.plate_number);
                      if (veh.dwell_seconds !== null) {
                        labelParts.push(`${Math.round(veh.dwell_seconds)}с`);
                      }
                      const labelText = labelParts.join(' • ');

                      return (
                        <g key={veh.track_id}>
                          <rect
                            x={x1}
                            y={y1}
                            width={Math.max(4, x2 - x1)}
                            height={Math.max(4, y2 - y1)}
                            fill="none"
                            stroke={stroke}
                            strokeWidth={2.5}
                          />
                          <rect
                            x={x1}
                            y={Math.max(0, y1 - 24)}
                            width={Math.min(frameW - x1, labelText.length * 8.2 + 14)}
                            height={22}
                            fill={stroke}
                            rx={4}
                          />
                          <text
                            x={x1 + 6}
                            y={Math.max(15, y1 - 8)}
                            fill="#0F172A"
                            fontSize={12}
                            fontFamily="monospace"
                            fontWeight="bold"
                          >
                            {labelText}
                          </text>
                        </g>
                      );
                    })}
                </svg>
              </>
            ) : (
              <StreamOfflineState
                reason={
                  telemetry?.last_error ||
                  'Источник видеосигнала остановлен или ожидает подключения.'
                }
                onAction={isAdmin && !isDemoMode ? handleStartStream : pollTelemetry}
                actionLabel={isAdmin && !isDemoMode ? 'Запустить видеопоток' : 'Проверить статус'}
              />
            )}
          </div>

          {/* Clean Human-Readable Diagnostics Strip */}
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs">
            <div className="bg-graphite-850 rounded-xl px-3.5 py-2.5">
              <div className="text-[11px] text-slate-400">Статус камеры</div>
              <div className="font-semibold mt-1 flex items-center gap-2">
                <span
                  className={`w-2 h-2 rounded-full ${
                    isOnline ? 'bg-emerald-500' : 'bg-slate-400'
                  }`}
                />
                <span className={isOnline ? 'text-emerald-400' : 'text-slate-400'}>
                  {isOnline ? 'В эфире' : 'Ожидание'}
                </span>
              </div>
            </div>

            <div className="bg-graphite-850 rounded-xl px-3.5 py-2.5">
              <div className="text-[11px] text-slate-400 flex items-center gap-1">
                <Activity className="w-3.5 h-3.5 text-gov" /> Частота кадров
              </div>
              <div className="font-mono font-bold text-slate-100 mt-1 tabular-nums">
                {telemetry ? `${telemetry.processing_fps.toFixed(1)} кадр/с` : '—'}
              </div>
            </div>

            <div className="bg-graphite-850 rounded-xl px-3.5 py-2.5">
              <div className="text-[11px] text-slate-400 flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-gov" /> Отклик ИИ
              </div>
              <div className="font-mono font-bold text-slate-100 mt-1 tabular-nums">
                {telemetry ? `${telemetry.total_latency_ms.toFixed(1)} мс` : '—'}
              </div>
            </div>

            <div className="bg-graphite-850 rounded-xl px-3.5 py-2.5">
              <div className="text-[11px] text-slate-400 flex items-center gap-1">
                <Cpu className="w-3.5 h-3.5 text-gov" /> Ускоритель
              </div>
              <div className="font-mono font-bold text-slate-100 mt-1 uppercase">
                {telemetry?.device_active === 'cuda' ? 'GPU (CUDA)' : telemetry?.device_active || 'CPU'}
              </div>
            </div>

            <div className="bg-graphite-850 rounded-xl px-3.5 py-2.5">
              <div className="text-[11px] text-slate-400 flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-yellow-400" /> Порог жёлтой линии
              </div>
              {isAdmin && activeCamera ? (
                <select
                  value={activeYellowSeconds}
                  onChange={(e) => void handleUpdateYellowSeconds(Number(e.target.value))}
                  className="mt-1 w-full bg-graphite-900 border border-graphite-700 rounded-lg px-2 py-0.5 text-xs font-mono font-bold text-yellow-300 focus:border-gov focus:outline-none"
                  title="Время остановки в жёлтой разметке до фиксации нарушения"
                >
                  {[1, 2, 3, 5, 10, 15, 30, 60, 120].map((s) => (
                    <option key={s} value={s}>
                      {s} сек.
                    </option>
                  ))}
                  {![1, 2, 3, 5, 10, 15, 30, 60, 120].includes(activeYellowSeconds) && (
                    <option value={activeYellowSeconds}>{activeYellowSeconds} сек.</option>
                  )}
                </select>
              ) : (
                <div className="font-mono font-bold text-yellow-300 mt-1 tabular-nums">
                  {activeYellowSeconds} сек.
                </div>
              )}
            </div>

            <div className="bg-graphite-850 rounded-xl px-3.5 py-2.5">
              <div className="text-[11px] text-slate-400 flex items-center gap-1">
                <RefreshCw className="w-3.5 h-3.5 text-gov" /> Стабильность
              </div>
              <div className="font-semibold text-slate-100 mt-1 tabular-nums">
                {telemetry?.reconnect_count === 0 ? 'Без обрывов' : `Повторов: ${telemetry?.reconnect_count}`}
              </div>
            </div>
          </div>
        </div>

        {/* Right Telemetry Panel: Active Vehicles & Legal Status */}
        <div className="bento-card flex flex-col overflow-hidden">
          <div className="px-5 py-4 border-b border-graphite-700 flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <Camera className="w-4 h-4 text-gov" />
              <h2 className="text-base font-bold text-slate-100">Автомобили в кадре</h2>
            </div>
            <span className="px-2.5 py-0.5 rounded-full bg-graphite-850 text-xs font-mono font-semibold text-slate-200 tabular-nums">
              {telemetry?.vehicles.length || 0}
            </span>
          </div>

          <div className="px-5 py-2.5 bg-graphite-850/70 border-b border-graphite-700 text-xs text-slate-400 flex justify-between">
            <span>Порог остановки: {activeCamera?.settings.detection_stationary_seconds ?? 120} с</span>
            <span>Время на выезд: +{activeCamera?.settings.confirmation_grace_seconds ?? 60} с</span>
          </div>

          <div className="flex-1 divide-y divide-graphite-700 overflow-y-auto max-h-[500px]">
            {!telemetry || telemetry.vehicles.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-400 leading-relaxed">
                {isOnline
                  ? 'Сейчас в секторе обзора нет автомобилей.'
                  : 'Ожидание запуска видеопотока…'}
              </div>
            ) : (
              telemetry.vehicles.map((v) => {
                const detThresh = activeCamera?.settings.detection_stationary_seconds || 120;
                const fullThresh =
                  detThresh + (activeCamera?.settings.confirmation_grace_seconds || 60);
                const pct =
                  v.dwell_seconds !== null
                    ? Math.min(100, Math.round((v.dwell_seconds / fullThresh) * 100))
                    : 0;
                const barColor =
                  v.stage === 'CONFIRMED'
                    ? 'bg-red-500'
                    : v.stage === 'DETECTED'
                    ? 'bg-amber-500'
                    : 'bg-gov';

                return (
                  <div key={v.track_id} className="p-5 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-slate-100">
                        Авто #{v.track_id} • {v.class_name.toUpperCase()}
                      </span>
                      <span className="text-xs font-mono text-slate-400 tabular-nums">
                        Точность {(v.confidence * 100).toFixed(0)}%
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2">
                      <PlateBadge plate={v.plate_number} />
                      <div className="flex items-center gap-1.5">
                        {v.parking_state && (
                          <span className="px-2 py-0.5 rounded-full bg-graphite-850 border border-graphite-700 text-[11px] font-semibold text-slate-300">
                            {v.parking_state === 'parking'
                              ? 'Стоянка (>5 мин)'
                              : v.parking_state === 'stopping'
                              ? 'Остановка'
                              : v.parking_state === 'yielding'
                              ? 'Манёвр (<5 с)'
                              : 'В движении'}
                          </span>
                        )}
                      </div>
                    </div>

                    {v.pdd_is_violation && (
                      <div className="rounded-xl bg-red-500/10 border border-red-500/30 p-3 text-xs space-y-1">
                        <div className="flex items-center justify-between gap-1 font-bold text-red-400">
                          <span>{v.pdd_rule || 'ПДД РК Раздел 12'}</span>
                          {v.pdd_auto_detected && (
                            <span
                              style={{ backgroundColor: '#DC2626', color: '#FFFFFF' }}
                              className="px-1.5 py-0.5 rounded text-[10px] uppercase font-mono"
                            >
                              ИИ-АВТО
                            </span>
                          )}
                        </div>
                        {v.koap_article && (
                          <div className="font-mono text-[11px] font-semibold text-red-400">
                            {v.koap_article}
                          </div>
                        )}
                        {v.pdd_description && (
                          <div className="text-slate-200 leading-snug">{v.pdd_description}</div>
                        )}
                        <button
                          type="button"
                          onClick={() => openFalsePositiveModal(v)}
                          className="mt-1.5 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-graphite-900 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                        >
                          <ShieldCheck className="w-3.5 h-3.5 text-gov" />
                          Не нарушение (обучить ИИ)
                        </button>
                      </div>
                    )}

                    {!v.pdd_is_violation && v.legal_status_note && (
                      <div className="flex items-center gap-1.5 text-xs text-emerald-400 font-medium">
                        <CheckCircle2 className="w-4 h-4 shrink-0" />
                        <span>{v.legal_status_note}</span>
                      </div>
                    )}

                    {v.dwell_seconds !== null && v.dwell_seconds > 0 ? (
                      <div className="space-y-1.5">
                        <div className="flex justify-between text-xs">
                          <span className="text-slate-400">Время на месте:</span>
                          <span className="font-mono font-semibold text-slate-100 tabular-nums">
                            {formatDuration(v.dwell_seconds)}
                          </span>
                        </div>
                        <div className="h-2 rounded-full bg-graphite-850 overflow-hidden">
                          <div style={{ width: `${pct}%` }} className={`h-full rounded-full ${barColor}`} />
                        </div>
                      </div>
                    ) : null}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
      )}

      {/* Inline False-Positive Calibration Modal */}
      {calDraftTarget && (
        <form
          onSubmit={handleSaveCalibrationRule}
          className="bento-card border-gov/50 p-6 space-y-4"
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-base font-bold text-slate-100">
              <ShieldCheck className="w-5 h-5 text-gov" />
              Обучение ИИ: добавить законное исключение для Авто #{calDraftTarget.track_id}
            </div>
            <button
              type="button"
              onClick={() => setCalDraftTarget(null)}
              className="px-3 py-1 rounded-lg bg-graphite-850 text-xs font-semibold text-slate-300 hover:text-slate-100"
            >
              Отмена
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
            <div>
              <label className="block font-semibold text-slate-200 mb-1.5">1. Ориентир в кадре</label>
              <input
                type="text"
                required
                value={calLandmark}
                onChange={(e) => setCalLandmark(e.target.value)}
                className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-200 mb-1.5">2. Основание по ПДД РК</label>
              <input
                type="text"
                required
                value={calReason}
                onChange={(e) => setCalReason(e.target.value)}
                className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-200 mb-1.5">3. Короткое правило для камеры</label>
              <input
                type="text"
                required
                value={calShortRule}
                onChange={(e) => setCalShortRule(e.target.value)}
                className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={calSaving}
              className="h-10 px-5 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-xs shadow-sm"
            >
              {calSaving ? 'Сохранение…' : 'Сохранить в базу исключений камеры'}
            </button>
          </div>
        </form>
      )}

      {/* Learned Camera Calibration Rules ("База ошибок этой камеры") */}
      <div className="bento-card p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="w-5 h-5 text-emerald-500" />
            <h2 className="text-base font-bold text-slate-100">
              База законных исключений этой камеры ({calRules.length})
            </h2>
          </div>
          <span className="text-xs text-slate-400">
            В отмеченных зелёных зонах ИИ автоматически блокирует ложные тревоги
          </span>
        </div>

        {calRules.length === 0 ? (
          <div className="text-sm text-slate-400">
            Исключений пока нет. Если в кадре есть разрешённый парковочный карман, нажмите «Не нарушение (обучить ИИ)».
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            {calRules.map((r) => (
              <div
                key={r.id}
                className="flex items-start justify-between gap-3 p-4 rounded-xl bg-graphite-850 border border-emerald-500/25"
              >
                <div className="space-y-1">
                  <div className="text-sm font-semibold text-emerald-400">{r.short_rule}</div>
                  <div className="text-slate-200">Ориентир: {r.landmark}</div>
                  <div className="text-slate-400">Основание ПДД РК: {r.legal_reason}</div>
                </div>
                {isAdmin && (
                  <button
                    type="button"
                    onClick={() => void handleDeleteCalibrationRule(r.id)}
                    className="p-2 rounded-lg hover:bg-red-500/15 text-slate-400 hover:text-red-400"
                    title="Удалить правило"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
