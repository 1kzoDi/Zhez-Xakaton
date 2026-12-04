import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Eye,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  Upload,
} from 'lucide-react';
import { ApiErrorState, EmptyState, LoadingState } from '../components/StateViews';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import { makeDemoRoadSvgDataUrl } from '../services/demoStore';
import type { CameraItem, NormalizedPoint, ZoneItem } from '../types/api';

function clamp01(n: number): number {
  return Math.max(0, Math.min(1, Number(n.toFixed(4))));
}

export const ZoneEditorPage: React.FC = () => {
  const { hasRole, isDemoMode } = useAuth();
  const { showToast } = useToast();
  const canEdit = hasRole('ADMIN');

  const [cameras, setCameras] = useState<CameraItem[]>([]);
  const [selectedCamId, setSelectedCamId] = useState<string>('');
  const selectedCamIdRef = useRef<string>('');
  selectedCamIdRef.current = selectedCamId;
  const [zones, setZones] = useState<ZoneItem[]>([]);
  const [activeZoneId, setActiveZoneId] = useState<string | null>(null);

  const [isCreatingNew, setIsCreatingNew] = useState(false);
  const [draftName, setDraftName] = useState('Жёлтая линия 1.4');
  const [draftPoints, setDraftPoints] = useState<NormalizedPoint[]>([]);
  const [draftEnabled, setDraftEnabled] = useState(true);
  const [previewMode, setPreviewMode] = useState(false);

  const [bgFrameUrl, setBgFrameUrl] = useState<string | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(false);
  const [snapshotOfflineNote, setSnapshotOfflineNote] = useState<string | null>(null);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const [dragIndex, setDragIndex] = useState<number | null>(null);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadCameras = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listCameras();
      setCameras(list);
      if (list.length > 0) {
        const current = selectedCamIdRef.current;
        const target = list.find((c) => c.id === current) || list[0];
        setSelectedCamId(target.id);
        setZones(target.zones);
        if (target.zones.length > 0) {
          const z0 = target.zones[0];
          setActiveZoneId(z0.id);
          setDraftName(z0.name);
          setDraftPoints(z0.polygon);
          setDraftEnabled(z0.enabled);
          setIsCreatingNew(false);
        } else {
          setActiveZoneId(null);
          setDraftPoints([]);
        }
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка загрузки камер');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCameras();
  }, [loadCameras]);

  const fetchSnapshot = useCallback(
    async (camId: string, notify = false) => {
      if (!camId) return;
      if (isDemoMode) {
        setBgFrameUrl(makeDemoRoadSvgDataUrl(`КАДР КАМЕРЫ ${camId}`, '777 KBM 20', '#FACC15'));
        setSnapshotOfflineNote(null);
        return;
      }
      setSnapshotLoading(true);
      try {
        const objUrl = await api.fetchProtectedImageObjectUrl(
          `/api/v1/streams/${encodeURIComponent(camId)}/snapshot`,
        );
        setBgFrameUrl(objUrl);
        setSnapshotOfflineNote(null);
        if (notify) showToast('Актуальный стоп-кадр загружен с камеры');
      } catch {
        setBgFrameUrl(null);
        setSnapshotOfflineNote(
          'Поток камеры сейчас не запущен — разметка ведётся по сетке (или загрузите локальное фото участка).',
        );
        if (notify) showToast('Поток камеры остановлен — показана калибровочная сетка', 'info');
      } finally {
        setSnapshotLoading(false);
      }
    },
    [isDemoMode, showToast],
  );

  useEffect(() => {
    if (selectedCamId) void fetchSnapshot(selectedCamId, false);
  }, [selectedCamId, fetchSnapshot]);

  const selectZone = (z: ZoneItem) => {
    setIsCreatingNew(false);
    setActiveZoneId(z.id);
    setDraftName(z.name);
    setDraftPoints(z.polygon.map((p) => ({ ...p })));
    setDraftEnabled(z.enabled);
  };

  const startNewZone = () => {
    setIsCreatingNew(true);
    setActiveZoneId(null);
    setDraftName(`Жёлтая линия #${zones.length + 1}`);
    setDraftPoints([]);
    setDraftEnabled(true);
    setPreviewMode(false);
    showToast('Кликните минимум 3 точки на кадре, чтобы обозначить зону', 'info');
  };

  const getRelativePoint = (clientX: number, clientY: number): NormalizedPoint | null => {
    const svg = svgRef.current;
    if (!svg) return null;
    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    return {
      x: clamp01((clientX - rect.left) / rect.width),
      y: clamp01((clientY - rect.top) / rect.height),
    };
  };

  const handleCanvasClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!canEdit || previewMode || dragIndex !== null) return;
    if (!isCreatingNew && !activeZoneId) {
      setIsCreatingNew(true);
      setDraftName(`Жёлтая линия #${zones.length + 1}`);
    }
    const pt = getRelativePoint(e.clientX, e.clientY);
    if (!pt) return;
    setDraftPoints((prev) => [...prev, pt]);
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (dragIndex === null || !canEdit || previewMode) return;
    const pt = getRelativePoint(e.clientX, e.clientY);
    if (!pt) return;
    setDraftPoints((prev) => prev.map((item, idx) => (idx === dragIndex ? pt : item)));
  };

  const handlePointerUp = () => {
    if (dragIndex !== null) setDragIndex(null);
  };

  const handleRemoveVertex = (idx: number) => {
    setDraftPoints((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSaveZone = async () => {
    if (!selectedCamId || !canEdit) return;
    if (draftPoints.length < 3) {
      showToast('Укажите минимум 3 точки на кадре для сохранения зоны', 'error');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const payload = {
        name: draftName.trim() || 'Зона запрета',
        polygon: draftPoints,
        enabled: draftEnabled,
        zone_type: 'yellow_line',
      };
      let saved: ZoneItem;
      if (isCreatingNew || !activeZoneId) {
        saved = await api.createZone(selectedCamId, payload);
      } else {
        saved = await api.updateZone(selectedCamId, activeZoneId, payload);
      }
      await loadCameras();
      setIsCreatingNew(false);
      setActiveZoneId(saved.id);
      showToast(`Зона «${saved.name}» успешно сохранена`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка сохранения зоны', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteZone = async (zoneId: string) => {
    if (!selectedCamId || !canEdit) return;
    setSaving(true);
    try {
      await api.deleteZone(selectedCamId, zoneId);
      setActiveZoneId(null);
      setDraftPoints([]);
      await loadCameras();
      showToast('Зона удалена', 'info');
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось удалить зону', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleLocalImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const url = URL.createObjectURL(file);
    setBgFrameUrl(url);
    setSnapshotOfflineNote(null);
    showToast('Локальное изображение загружено для разметки');
  };

  if (loading) return <LoadingState label="Загрузка редактора зон…" />;

  if (cameras.length === 0) {
    return (
      <EmptyState
        title="Нет доступных камер для разметки"
        description="Сначала подключите камеру или видеозапись в разделе «Управление»."
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
            Разметка участков жёлтой линии
          </h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Кликайте по кадру для расстановки углов зоны и перетаскивайте точки мышью для точной подгонки
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={selectedCamId}
            onChange={(e) => {
              const cid = e.target.value;
              setSelectedCamId(cid);
              const cam = cameras.find((c) => c.id === cid);
              const zs = cam?.zones || [];
              setZones(zs);
              if (zs[0]) selectZone(zs[0]);
              else {
                setActiveZoneId(null);
                setDraftPoints([]);
              }
            }}
            className="h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-semibold text-slate-100 focus:border-gov focus:outline-none"
          >
            {cameras.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setPreviewMode((p) => !p)}
            className={`h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl border text-xs font-semibold ${
              previewMode
                ? 'bg-gov text-white border-gov shadow-sm'
                : 'bg-graphite-850 text-slate-200 border-graphite-700 hover:bg-graphite-800'
            }`}
          >
            <Eye className="w-4 h-4" />
            {previewMode ? 'Режим правки' : 'Предпросмотр'}
          </button>

          <button
            type="button"
            disabled={snapshotLoading}
            onClick={() => void fetchSnapshot(selectedCamId, true)}
            className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
          >
            <RefreshCw className={`w-4 h-4 ${snapshotLoading ? 'animate-spin text-gov' : ''}`} />
            Обновить стоп-кадр
          </button>

          <label className="h-10 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200 cursor-pointer">
            <Upload className="w-4 h-4 text-gov" />
            Своё фото
            <input type="file" accept="image/*" onChange={handleLocalImageUpload} className="hidden" />
          </label>
        </div>
      </div>

      {error && <ApiErrorState message={error} onRetry={() => setError(null)} />}

      {snapshotOfflineNote && (
        <div className="bento-card px-5 py-3.5 text-xs text-slate-400">{snapshotOfflineNote}</div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Interactive Canvas */}
        <div className="xl:col-span-2 bento-card p-4 sm:p-5">
          <div className="video-stage relative w-full aspect-video rounded-xl overflow-hidden border border-slate-800 select-none">
            {bgFrameUrl ? (
              <img
                src={bgFrameUrl}
                alt="Стоп-кадр камеры"
                className="w-full h-full object-fill pointer-events-none"
              />
            ) : (
              <div
                className="w-full h-full"
                style={{
                  backgroundImage:
                    'linear-gradient(to right, rgba(148,163,184,0.14) 1px, transparent 1px), linear-gradient(to bottom, rgba(148,163,184,0.14) 1px, transparent 1px)',
                  backgroundSize: '10% 10%',
                }}
              />
            )}

            <svg
              ref={svgRef}
              viewBox="0 0 1000 1000"
              preserveAspectRatio="none"
              onClick={handleCanvasClick}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerLeave={handlePointerUp}
              className={`absolute inset-0 w-full h-full ${
                canEdit && !previewMode ? 'cursor-crosshair' : 'cursor-default'
              }`}
            >
              {zones
                .filter((z) => z.id !== activeZoneId && (!previewMode || z.enabled))
                .map((z) => {
                  const pts = z.polygon.map((p) => `${p.x * 1000},${p.y * 1000}`).join(' ');
                  const first = z.polygon[0];
                  return (
                    <g key={z.id} opacity={z.enabled ? 0.85 : 0.35}>
                      <polygon
                        points={pts}
                        fill="rgba(250, 204, 21, 0.14)"
                        stroke="#EAB308"
                        strokeWidth={2}
                        strokeDasharray="6 4"
                      />
                      {first && (
                        <text
                          x={first.x * 1000 + 8}
                          y={first.y * 1000 + 22}
                          fill="#FACC15"
                          fontSize={18}
                          fontFamily="monospace"
                        >
                          {z.name}
                        </text>
                      )}
                    </g>
                  );
                })}

              {draftPoints.length > 0 && (
                <g>
                  {draftPoints.length >= 3 ? (
                    <polygon
                      points={draftPoints.map((p) => `${p.x * 1000},${p.y * 1000}`).join(' ')}
                      fill="rgba(250, 204, 21, 0.26)"
                      stroke="#FACC15"
                      strokeWidth={3}
                    />
                  ) : (
                    <polyline
                      points={draftPoints.map((p) => `${p.x * 1000},${p.y * 1000}`).join(' ')}
                      fill="none"
                      stroke="#FACC15"
                      strokeWidth={3}
                    />
                  )}

                  {!previewMode &&
                    draftPoints.map((pt, idx) => (
                      <g key={idx}>
                        <circle
                          cx={pt.x * 1000}
                          cy={pt.y * 1000}
                          r={10}
                          fill="#FACC15"
                          stroke="#0F172A"
                          strokeWidth={3}
                          onPointerDown={(ev) => {
                            if (!canEdit) return;
                            ev.stopPropagation();
                            setDragIndex(idx);
                          }}
                          onClick={(ev) => ev.stopPropagation()}
                          className={canEdit ? 'cursor-grab active:cursor-grabbing' : ''}
                        />
                        <text
                          x={pt.x * 1000 + 13}
                          y={pt.y * 1000 - 10}
                          fill="#FFFFFF"
                          fontSize={16}
                          fontFamily="monospace"
                          fontWeight="bold"
                        >
                          {idx + 1}
                        </text>
                      </g>
                    ))}
                </g>
              )}
            </svg>
          </div>
        </div>

        {/* Right Controls */}
        <div className="space-y-5">
          <div className="bento-card p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-slate-100">Участки контроля ({zones.length})</h2>
              {canEdit && (
                <button
                  type="button"
                  onClick={startNewZone}
                  className="h-9 inline-flex items-center gap-1.5 px-3 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-xs shadow-sm"
                >
                  <Plus className="w-4 h-4" />
                  Добавить зону
                </button>
              )}
            </div>

            {zones.length === 0 && !isCreatingNew ? (
              <p className="text-sm text-slate-400 py-2">
                На этой камере ещё не размечено ни одной зоны.
              </p>
            ) : (
              <div className="space-y-2">
                {zones.map((z) => (
                  <div
                    key={z.id}
                    onClick={() => selectZone(z)}
                    className={`px-3.5 py-2.5 rounded-xl border text-xs flex items-center justify-between cursor-pointer transition-all ${
                      activeZoneId === z.id && !isCreatingNew
                        ? 'bg-gov/12 border-gov/40 text-gov font-semibold'
                        : 'bg-graphite-850 border-graphite-700 text-slate-200 hover:bg-graphite-800'
                    }`}
                  >
                    <div className="truncate">
                      <span>{z.name}</span>
                      <span className="ml-2 text-[11px] font-mono text-slate-400">
                        ({z.polygon.length} точ.)
                      </span>
                    </div>
                    {canEdit && (
                      <button
                        type="button"
                        disabled={saving}
                        onClick={(ev) => {
                          ev.stopPropagation();
                          void handleDeleteZone(z.id);
                        }}
                        className="p-1.5 rounded-lg text-slate-400 hover:text-red-400 hover:bg-red-500/10"
                        title="Удалить зону"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="bento-card p-5 space-y-4">
            <h3 className="text-base font-bold text-slate-100">
              {isCreatingNew ? 'Новая зона контроля' : 'Настройки выбранной зоны'}
            </h3>

            <div>
              <label className="block text-xs font-semibold text-slate-200 mb-1.5">
                Название и тип по ПДД РК
              </label>
              <input
                type="text"
                disabled={!canEdit}
                value={draftName}
                onChange={(e) => setDraftName(e.target.value)}
                placeholder="Например: Жёлтая линия 1.4 / Место для инвалидов"
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none disabled:opacity-60"
              />
              <p className="text-[11px] text-slate-400 mt-1">
                Подсказка: укажите «1.4», «1.10», «инвалид», «тротуар» или «проезд» для точной статьи КоАП РК.
              </p>
            </div>

            <label className="flex items-center gap-2.5 text-sm text-slate-200 cursor-pointer">
              <input
                type="checkbox"
                disabled={!canEdit}
                checked={draftEnabled}
                onChange={(e) => setDraftEnabled(e.target.checked)}
                className="w-4 h-4 accent-blue-600 rounded"
              />
              <span>Зона включена в мониторинг</span>
            </label>

            <div>
              <div className="flex items-center justify-between text-xs font-medium text-slate-400 mb-2">
                <span>Точки контура ({draftPoints.length})</span>
                {canEdit && draftPoints.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setDraftPoints([])}
                    className="text-xs font-semibold text-red-400 hover:underline"
                  >
                    Сбросить точки
                  </button>
                )}
              </div>

              <div className="max-h-40 overflow-y-auto space-y-1.5 pr-1">
                {draftPoints.map((pt, idx) => (
                  <div
                    key={idx}
                    className="flex items-center justify-between px-3 py-1.5 rounded-lg bg-graphite-850 text-xs font-mono text-slate-300 tabular-nums"
                  >
                    <span>
                      Точка {idx + 1}: x={pt.x.toFixed(3)}, y={pt.y.toFixed(3)}
                    </span>
                    {canEdit && (
                      <button
                        type="button"
                        onClick={() => handleRemoveVertex(idx)}
                        className="px-1.5 text-slate-400 hover:text-red-400 font-bold"
                        title="Удалить точку"
                      >
                        ×
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {canEdit ? (
              <button
                type="button"
                disabled={saving || draftPoints.length < 3}
                onClick={handleSaveZone}
                className="w-full h-11 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-sm inline-flex items-center justify-center gap-2 shadow-sm"
              >
                <Save className="w-4 h-4" />
                {saving ? 'Сохранение…' : 'Сохранить зону'}
              </button>
            ) : (
              <p className="text-xs text-slate-400">
                Режим просмотра: изменение геометрии зон доступно администратору УЦТ.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
