import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Activity,
  Camera,
  CheckCircle2,
  Clock,
  ExternalLink,
  Play,
  Plus,
  Radio,
  RefreshCw,
  ShieldCheck,
  Square,
  Trash2,
  Wifi,
  WifiOff,
} from 'lucide-react';
import { ApiErrorState, LoadingState } from '../components/StateViews';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import type { CameraItem, RtspProbeResult } from '../types/api';

const RTSP_PRESETS = [
  {
    vendor: 'Hikvision',
    template: 'rtsp://192.168.1.64:554/Streaming/Channels/101',
    note: 'Основной поток (102 — субпоток)',
  },
  {
    vendor: 'Dahua',
    template: 'rtsp://192.168.1.108:554/cam/realmonitor?channel=1&subtype=0',
    note: 'subtype=0 — HD, subtype=1 — субпоток',
  },
  {
    vendor: 'Uniview / ONVIF',
    template: 'rtsp://192.168.1.13:554/unicast/c1/s0/live',
    note: 'Стандартный RTSP-поток H.264',
  },
];

export const RtspCheckPage: React.FC = () => {
  const { hasRole } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const isAdmin = hasRole('ADMIN');

  const [cameras, setCameras] = useState<CameraItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Probe form
  const [rtspUrl, setRtspUrl] = useState('rtsp://192.168.1.64:554/Streaming/Channels/101');
  const [rtspUser, setRtspUser] = useState('');
  const [rtspPass, setRtspPass] = useState('');
  const [transport, setTransport] = useState<'tcp' | 'udp'>('tcp');
  const [timeoutSec, setTimeoutSec] = useState(6);
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<RtspProbeResult | null>(null);

  // Quick-save verified RTSP camera form
  const [saveCamId, setSaveCamId] = useState('');
  const [saveCamName, setSaveCamName] = useState('');
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const generateUniqueRtspSlot = useCallback(
    (camList: CameraItem[]) => {
      const existing = new Set(camList.map((c) => c.id));
      let idx = camList.filter((c) => c.source_kind === 'rtsp').length + 1;
      while (existing.has(`rtsp-cam-${idx}`)) {
        idx += 1;
      }
      return {
        id: `rtsp-cam-${idx}`,
        name: `RTSP Камера #${idx}`,
      };
    },
    [],
  );

  const handleRtspUrlChange = (nextUrl: string) => {
    setRtspUrl(nextUrl);
    // Immediately clear previous camera's test snapshot so stale stream never lingers
    setProbeResult(null);
    const slot = generateUniqueRtspSlot(cameras);
    setSaveCamId(slot.id);
    setSaveCamName(slot.name);
  };

  const loadCameras = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listCameras();
      setCameras(list);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка загрузки списка камер');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCameras();
  }, [loadCameras]);

  const rtspCameras = cameras.filter((c) => c.source_kind === 'rtsp');

  const handleProbeUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rtspUrl.trim()) return;
    setProbing(true);
    setProbeResult(null);
    try {
      const res = await api.probeRtsp({
        url: rtspUrl.trim(),
        rtsp_username: rtspUser.trim() || undefined,
        rtsp_password: rtspPass || undefined,
        transport,
        timeout_seconds: timeoutSec,
      });
      setProbeResult(res);
      if (res.reachable) {
        showToast(`RTSP-поток доступен (${res.width}×${res.height}, ${res.latency_ms} мс)`, 'success');
        const slot = generateUniqueRtspSlot(cameras);
        setSaveCamId(slot.id);
        setSaveCamName(slot.name);
      } else {
        showToast(res.message, 'error');
      }
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка проверки RTSP-потока', 'error');
    } finally {
      setProbing(false);
    }
  };

  const handleProbeSavedCamera = async (cam: CameraItem) => {
    setBusyAction(`probe-${cam.id}`);
    setProbeResult(null);
    try {
      const res = await api.probeRtsp({
        camera_id: cam.id,
        transport,
        timeout_seconds: timeoutSec,
      });
      setProbeResult(res);
      if (res.reachable) {
        showToast(`Камера «${cam.name}» отвечает (${res.width}×${res.height})`, 'success');
      } else {
        showToast(`Камера «${cam.name}»: ${res.message}`, 'error');
      }
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка проверки камеры', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveAndStartCamera = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin || !rtspUrl.trim()) return;
    const slot = generateUniqueRtspSlot(cameras);
    const finalId = saveCamId.trim() || slot.id;
    const finalName = saveCamName.trim() || slot.name;
    setBusyAction('save-rtsp');
    try {
      const created = await api.createCamera({
        id: finalId,
        name: finalName,
        source: rtspUrl.trim(),
        source_kind: 'rtsp',
        rtsp_username: rtspUser.trim() || undefined,
        rtsp_password: rtspPass || undefined,
        enabled: true,
      });
      await api.startStream(created.id).catch(() => {});
      showToast(`Камера «${created.name}» добавлена как отдельная камера и запущена!`);
      setProbeResult(null);
      setSaveCamId('');
      setSaveCamName('');
      await loadCameras();
      navigate(`/monitoring?camera=${encodeURIComponent(created.id)}`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось сохранить RTSP-камеру', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleQuickAddSeparateCamera = async () => {
    if (!isAdmin || !rtspUrl.trim()) return;
    if (!/^rtsps?:\/\//i.test(rtspUrl.trim())) {
      showToast('Адрес должен начинаться с rtsp:// или rtsps://', 'error');
      return;
    }
    const slot = generateUniqueRtspSlot(cameras);
    const finalId = saveCamId.trim() && !cameras.some((c) => c.id === saveCamId.trim()) ? saveCamId.trim() : slot.id;
    const finalName = saveCamName.trim() || slot.name;
    setBusyAction('quick-add-rtsp');
    try {
      const created = await api.createCamera({
        id: finalId,
        name: finalName,
        source: rtspUrl.trim(),
        source_kind: 'rtsp',
        rtsp_username: rtspUser.trim() || undefined,
        rtsp_password: rtspPass || undefined,
        enabled: true,
      });
      await api.startStream(created.id).catch(() => {});
      showToast(`Добавлена отдельная камера «${created.name}» (${created.id}). Можно добавить следующую!`);
      setProbeResult(null);
      setRtspUrl('');
      setRtspUser('');
      setRtspPass('');
      setSaveCamId('');
      setSaveCamName('');
      await loadCameras();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка добавления камеры', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleStreamAction = async (camId: string, action: 'start' | 'stop') => {
    if (!isAdmin) return;
    setBusyAction(`${action}-${camId}`);
    try {
      if (action === 'start') {
        await api.startStream(camId);
        showToast('RTSP-поток запущен');
      } else {
        await api.stopStream(camId);
        showToast('RTSP-поток остановлен', 'info');
      }
      await loadCameras();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка управления потоком', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteCamera = async (camId: string) => {
    if (!isAdmin) return;
    setBusyAction(`del-${camId}`);
    try {
      await api.deleteCamera(camId);
      showToast(`Камера ${camId} удалена`, 'info');
      await loadCameras();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка удаления камеры', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  if (loading) return <LoadingState label="Загрузка списка RTSP-камер…" />;
  if (error) return <ApiErrorState message={error} onRetry={loadCameras} />;

  return (
    <div className="space-y-6">
      {/* Header Bento Banner */}
      <div className="bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-start gap-3.5">
          <div className="w-11 h-11 rounded-2xl bg-gov/15 text-gov flex items-center justify-center shrink-0">
            <Radio className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
              Проверка и подключение RTSP-потоков
            </h1>
            <p className="text-sm text-slate-400 mt-0.5">
              Диагностика IP-камер ЦОУ и УЦТ: проверка доступности, получение тестового кадра, разрешения и задержки
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-xs font-medium text-emerald-400 bg-emerald-500/10 border border-emerald-500/25 px-3.5 py-2 rounded-xl">
          <ShieldCheck className="w-4 h-4 shrink-0" />
          Пароли RTSP шифруются и скрываются в API
        </div>
      </div>

      {/* Main Split: Probe Form (Left) + Live Diagnostic Preview (Right) */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
        <form onSubmit={handleProbeUrl} className="xl:col-span-5 bento-card p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold text-slate-100">Тест нового RTSP-потока</h2>
            <span className="text-[11px] font-mono text-slate-400">H.264 / H.265</span>
          </div>

          {/* Quick Vendor Presets */}
          <div className="space-y-1.5">
            <div className="text-xs font-semibold text-slate-400">Быстрые шаблоны камер:</div>
            <div className="flex flex-wrap gap-2">
              {RTSP_PRESETS.map((p) => (
                <button
                  key={p.vendor}
                  type="button"
                  onClick={() => handleRtspUrlChange(p.template)}
                  title={p.note}
                  className="px-2.5 py-1 rounded-lg bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                >
                  {p.vendor}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-300 mb-1.5">
              Адрес RTSP-потока
            </label>
            <input
              required
              value={rtspUrl}
              onChange={(e) => handleRtspUrlChange(e.target.value)}
              placeholder="rtsp://192.168.1.64:554/Streaming/Channels/101"
              className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-mono text-slate-100 focus:border-gov focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Логин камеры (опц.)
              </label>
              <input
                value={rtspUser}
                onChange={(e) => setRtspUser(e.target.value)}
                placeholder="admin"
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Пароль камеры (опц.)
              </label>
              <input
                type="password"
                value={rtspPass}
                onChange={(e) => setRtspPass(e.target.value)}
                placeholder="••••••••"
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Транспорт RTSP
              </label>
              <select
                value={transport}
                onChange={(e) => setTransport(e.target.value as 'tcp' | 'udp')}
                className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-semibold text-slate-100"
              >
                <option value="tcp">TCP (надёжнее)</option>
                <option value="udp">UDP (минимальная задержка)</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Таймаут (сек.)
              </label>
              <input
                type="number"
                min={2}
                max={20}
                value={timeoutSec}
                onChange={(e) => setTimeoutSec(Number(e.target.value) || 6)}
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm font-mono text-slate-100"
              />
            </div>
          </div>

          <div className="flex flex-col sm:flex-row gap-2.5">
            <button
              type="submit"
              disabled={probing || busyAction !== null}
              className="flex-1 h-11 px-4 rounded-xl bg-gov hover:bg-gov-hover disabled:opacity-50 text-white font-semibold text-sm inline-flex items-center justify-center gap-2 shadow-sm"
            >
              <RefreshCw className={`w-4 h-4 ${probing ? 'animate-spin' : ''}`} />
              {probing ? 'Подключение…' : 'Проверить поток'}
            </button>
            {isAdmin && (
              <button
                type="button"
                disabled={probing || busyAction !== null || !rtspUrl.trim()}
                onClick={() => void handleQuickAddSeparateCamera()}
                className="flex-1 h-11 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-semibold text-sm inline-flex items-center justify-center gap-2 shadow-sm"
                title="Сохранить эту RTSP-ссылку как отдельную камеру и запустить поток"
              >
                <Plus className="w-4 h-4" />
                {busyAction === 'quick-add-rtsp' ? 'Добавление…' : 'Добавить камеру'}
              </button>
            )}
          </div>
        </form>

        {/* Right: Probe Result + Snapshot + Quick Register */}
        <div className="xl:col-span-7 bento-card p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-bold text-slate-100">Результат диагностики и тестовый кадр</h2>
            {probeResult && (
              <span
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border ${
                  probeResult.reachable
                    ? 'bg-emerald-500/12 text-emerald-400 border-emerald-500/30'
                    : 'bg-red-500/12 text-red-400 border-red-500/30'
                }`}
              >
                {probeResult.reachable ? (
                  <>
                    <Wifi className="w-3.5 h-3.5" /> Поток доступен
                  </>
                ) : (
                  <>
                    <WifiOff className="w-3.5 h-3.5" /> Нет соединения
                  </>
                )}
              </span>
            )}
          </div>

          {!probeResult ? (
            <div className="video-stage aspect-video rounded-xl border border-graphite-700/80 flex flex-col items-center justify-center p-6 text-center space-y-2">
              <Camera className="w-10 h-10 text-slate-500" />
              <div className="text-sm font-semibold text-slate-200">
                Введите адрес камеры слева и нажмите «Проверить RTSP-поток»
              </div>
              <p className="text-xs text-slate-400 max-w-md">
                Система подключится по RTSP, проверит видеопоток, измерит отклик и покажет свежий контрольный кадр.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {/* Metrics Row */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3 rounded-xl bg-graphite-850 border border-graphite-700/70">
                  <div className="text-[11px] text-slate-400">Разрешение</div>
                  <div className="text-sm font-bold font-mono text-slate-100 mt-0.5">
                    {probeResult.reachable ? `${probeResult.width}×${probeResult.height}` : '—'}
                  </div>
                </div>
                <div className="p-3 rounded-xl bg-graphite-850 border border-graphite-700/70">
                  <div className="text-[11px] text-slate-400 flex items-center gap-1">
                    <Activity className="w-3 h-3 text-gov" /> Частота кадров
                  </div>
                  <div className="text-sm font-bold font-mono text-slate-100 mt-0.5">
                    {probeResult.reachable ? `${probeResult.fps} FPS` : '—'}
                  </div>
                </div>
                <div className="p-3 rounded-xl bg-graphite-850 border border-graphite-700/70">
                  <div className="text-[11px] text-slate-400 flex items-center gap-1">
                    <Clock className="w-3 h-3 text-gov" /> Отклик
                  </div>
                  <div className="text-sm font-bold font-mono text-slate-100 mt-0.5">
                    {probeResult.latency_ms} мс
                  </div>
                </div>
                <div className="p-3 rounded-xl bg-graphite-850 border border-graphite-700/70">
                  <div className="text-[11px] text-slate-400">Транспорт</div>
                  <div className="text-sm font-bold font-mono uppercase text-slate-100 mt-0.5">
                    {probeResult.transport}
                  </div>
                </div>
              </div>

              <div
                className={`px-4 py-3 rounded-xl text-xs font-medium border ${
                  probeResult.reachable
                    ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
                    : 'bg-red-500/10 border-red-500/25 text-red-300'
                }`}
              >
                {probeResult.message}
              </div>

              {probeResult.snapshot_data_url && (
                <div className="video-stage relative aspect-video rounded-xl overflow-hidden border border-emerald-500/40">
                  <img
                    src={probeResult.snapshot_data_url}
                    alt="Тестовый кадр RTSP"
                    className="w-full h-full object-contain bg-black"
                  />
                  <div className="absolute top-3 left-3 px-2.5 py-1 rounded-lg bg-black/75 border border-white/15 text-[11px] font-mono text-emerald-400 flex items-center gap-1.5">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    {probeResult.source_masked} • {probeResult.width}×{probeResult.height}
                  </div>
                </div>
              )}

              {/* Quick Save to System if reachable */}
              {probeResult.reachable && isAdmin && (
                <form
                  onSubmit={handleSaveAndStartCamera}
                  className="p-4 rounded-xl bg-graphite-850 border border-graphite-700 space-y-3"
                >
                  <div className="text-xs font-bold text-slate-100">
                    Подключить проверенную камеру в Видеомониторинг
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                    <input
                      required
                      value={saveCamId}
                      onChange={(e) => setSaveCamId(e.target.value)}
                      placeholder="ID (напр. cam-abay-01)"
                      className="h-10 px-3 rounded-xl bg-graphite-900 border border-graphite-600/80 text-xs font-mono text-slate-100"
                    />
                    <input
                      required
                      value={saveCamName}
                      onChange={(e) => setSaveCamName(e.target.value)}
                      placeholder="Название поста / улицы"
                      className="h-10 px-3 rounded-xl bg-graphite-900 border border-graphite-600/80 text-xs text-slate-100"
                    />
                    <button
                      type="submit"
                      disabled={busyAction === 'save-rtsp'}
                      className="h-10 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center justify-center gap-1.5 shadow-sm"
                    >
                      <Plus className="w-4 h-4" />
                      {busyAction === 'save-rtsp' ? 'Сохранение…' : 'Сохранить и запустить'}
                    </button>
                  </div>
                </form>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Saved RTSP Cameras List */}
      <div className="bento-card divide-y divide-graphite-700 overflow-hidden">
        <div className="px-6 py-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-slate-100">
              Зарегистрированные RTSP-камеры ({rtspCameras.length})
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Проверка связи выполняется по сохранённым учётным данным без повторного ввода пароля
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Link
              to="/monitoring?view=grid"
              className="h-9 px-3.5 rounded-xl bg-gov hover:bg-gov-hover text-white inline-flex items-center gap-1.5 text-xs font-semibold shadow-sm"
            >
              Смотреть все камеры сразу <ExternalLink className="w-3.5 h-3.5" />
            </Link>
          </div>
        </div>

        {rtspCameras.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-400">
            RTSP-камеры ещё не добавлены. Проверьте любой поток в форме выше и сохраните его в 1 клик.
          </div>
        ) : (
          rtspCameras.map((cam) => (
            <div key={cam.id} className="px-6 py-4 flex flex-wrap items-center justify-between gap-4">
              <div>
                <div className="text-sm font-semibold text-slate-100">
                  {cam.name}{' '}
                  <span className="text-xs font-mono text-slate-400">({cam.id})</span>
                </div>
                <div className="text-xs font-mono text-gov mt-1">
                  {cam.display_source} • зон контроля: {cam.zones.length}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Link
                  to={`/monitoring?camera=${encodeURIComponent(cam.id)}`}
                  className="h-9 inline-flex items-center gap-1.5 px-3 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-slate-100 text-xs font-semibold"
                >
                  Смотреть <ExternalLink className="w-3.5 h-3.5 text-gov" />
                </Link>
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => void handleProbeSavedCamera(cam)}
                  className="h-9 inline-flex items-center gap-1.5 px-3 rounded-xl bg-gov/12 hover:bg-gov/20 border border-gov/30 text-gov text-xs font-semibold"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${busyAction === `probe-${cam.id}` ? 'animate-spin' : ''}`} />
                  Проверить связь
                </button>
                {isAdmin && (
                  <>
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() => void handleStreamAction(cam.id, 'start')}
                      className="h-9 inline-flex items-center gap-1 px-3 rounded-xl bg-emerald-500/12 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 text-xs font-semibold"
                    >
                      <Play className="w-3.5 h-3.5" /> Старт
                    </button>
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() => void handleStreamAction(cam.id, 'stop')}
                      className="h-9 inline-flex items-center gap-1 px-3 rounded-xl bg-red-500/12 hover:bg-red-500/20 border border-red-500/30 text-red-400 text-xs font-semibold"
                    >
                      <Square className="w-3.5 h-3.5" /> Стоп
                    </button>
                    <button
                      type="button"
                      disabled={busyAction !== null}
                      onClick={() => void handleDeleteCamera(cam.id)}
                      className="p-2 rounded-xl hover:bg-red-500/12 text-slate-400 hover:text-red-400"
                      title="Удалить камеру"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </>
                )}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
