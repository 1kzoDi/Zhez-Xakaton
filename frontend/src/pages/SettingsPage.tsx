import React, { useCallback, useEffect, useState } from 'react';
import { FolderSync, Plus, Save, Send, Trash2 } from 'lucide-react';
import { ApiErrorState, LoadingState } from '../components/StateViews';
import { RoleBadge } from '../components/StatusBadges';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import type {
  AnchorMethod,
  CameraItem,
  NotificationChannel,
  NotificationRecipient,
  SourceKind,
  TelegramStatus,
  UserProfile,
  UserRole,
} from '../types/api';

type SettingsTab = 'cameras' | 'thresholds' | 'recipients' | 'users';

export const SettingsPage: React.FC = () => {
  const { hasRole } = useAuth();
  const { showToast } = useToast();
  const isAdmin = hasRole('ADMIN');

  const [tab, setTab] = useState<SettingsTab>('cameras');
  const [cameras, setCameras] = useState<CameraItem[]>([]);
  const [recipients, setRecipients] = useState<NotificationRecipient[]>([]);
  const [telegramStatus, setTelegramStatus] = useState<TelegramStatus | null>(null);
  const [testingTelegram, setTestingTelegram] = useState(false);
  const [users, setUsers] = useState<UserProfile[]>([]);

  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Camera create state
  const [camId, setCamId] = useState('');
  const [camName, setCamName] = useState('');
  const [camSource, setCamSource] = useState('');
  const [camKind, setCamKind] = useState<SourceKind>('rtsp');
  const [camUser, setCamUser] = useState('');
  const [camPass, setCamPass] = useState('');

  // Thresholds form state
  const [threshCamId, setThreshCamId] = useState('');
  const threshCamIdRef = React.useRef('');
  threshCamIdRef.current = threshCamId;
  const [detSeconds, setDetSeconds] = useState(120);
  const [graceSeconds, setGraceSeconds] = useState(60);
  const [yellowSeconds, setYellowSeconds] = useState(5);
  const [dispNorm, setDispNorm] = useState(0.015);
  const [smoothWin, setSmoothWin] = useState(5);
  const [anchorMethod, setAnchorMethod] = useState<AnchorMethod>('bottom_center');

  // Recipient form state
  const [rcpName, setRcpName] = useState('');
  const [rcpDept, setRcpDept] = useState('');
  const [rcpChannel, setRcpChannel] = useState<NotificationChannel>('telegram');
  const [rcpDest, setRcpDest] = useState('');

  // User form state
  const [newUsername, setNewUsername] = useState('');
  const [newFullName, setNewFullName] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<UserRole>('OPERATOR');

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [cams, rcps, tgStat] = await Promise.all([
        api.listCameras(),
        api.listRecipients(),
        api.getTelegramStatus().catch(() => null),
      ]);
      setCameras(cams);
      setRecipients(rcps);
      setTelegramStatus(tgStat);
      if (cams.length > 0) {
        const current = threshCamIdRef.current;
        const target = cams.find((c) => c.id === current) || cams[0];
        setThreshCamId(target.id);
        setDetSeconds(target.settings.detection_stationary_seconds);
        setGraceSeconds(target.settings.confirmation_grace_seconds);
        setYellowSeconds(target.settings.yellow_line_violation_seconds ?? 5);
        setDispNorm(target.settings.stationary_max_displacement_norm);
        setSmoothWin(target.settings.smoothing_window_size);
        setAnchorMethod(target.settings.zone_anchor_method);
      }
      if (isAdmin) {
        const us = await api.listUsers();
        setUsers(us);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Ошибка загрузки настроек');
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSelectThresholdCam = (cid: string) => {
    setThreshCamId(cid);
    const cam = cameras.find((c) => c.id === cid);
    if (cam) {
      setDetSeconds(cam.settings.detection_stationary_seconds);
      setGraceSeconds(cam.settings.confirmation_grace_seconds);
      setYellowSeconds(cam.settings.yellow_line_violation_seconds ?? 5);
      setDispNorm(cam.settings.stationary_max_displacement_norm);
      setSmoothWin(cam.settings.smoothing_window_size);
      setAnchorMethod(cam.settings.zone_anchor_method);
    }
  };

  const handleAddCamera = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin) return;
    setBusyAction('add-cam');
    try {
      await api.createCamera({
        id: camId.trim(),
        name: camName.trim(),
        source: camSource.trim(),
        source_kind: camKind,
        rtsp_username: camUser.trim() || undefined,
        rtsp_password: camPass || undefined,
        enabled: true,
      });
      setCamId('');
      setCamName('');
      setCamSource('');
      setCamUser('');
      setCamPass('');
      showToast('Камера успешно зарегистрирована');
      await loadAll();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось добавить камеру', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteCamera = async (cid: string) => {
    if (!isAdmin) return;
    setBusyAction(`del-cam-${cid}`);
    try {
      await api.deleteCamera(cid);
      showToast(`Камера ${cid} удалена`, 'info');
      await loadAll();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка удаления камеры', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleSyncRecordings = async () => {
    setBusyAction('sync-rec');
    try {
      const list = await api.syncRecordings();
      setCameras(list);
      showToast(`Синхронизация завершена • камер: ${list.length}`);
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка чтения папки recordings', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveThresholds = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin || !threshCamId) return;
    setBusyAction('save-thresh');
    try {
      await api.patchCameraSettings(threshCamId, {
        detection_stationary_seconds: Number(detSeconds),
        confirmation_grace_seconds: Number(graceSeconds),
        yellow_line_violation_seconds: Number(yellowSeconds),
        stationary_max_displacement_norm: Number(dispNorm),
        smoothing_window_size: Number(smoothWin),
        zone_anchor_method: anchorMethod,
      });
      showToast(`Таймеры и пороги камеры ${threshCamId} сохранены`);
      await loadAll();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка сохранения настроек', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleAddRecipient = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin) return;
    setBusyAction('add-rcp');
    try {
      await api.createRecipient({
        name: rcpName.trim(),
        department: rcpDept.trim(),
        channel: rcpChannel,
        destination: rcpDest.trim(),
        enabled: true,
      });
      setRcpName('');
      setRcpDept('');
      setRcpDest('');
      showToast('Получатель уведомлений сохранён');
      await loadAll();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка добавления получателя', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteRecipient = async (rid: string) => {
    if (!isAdmin) return;
    setBusyAction(`del-rcp-${rid}`);
    try {
      await api.deleteRecipient(rid);
      showToast('Получатель удалён', 'info');
      await loadAll();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка удаления получателя', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin) return;
    setBusyAction('add-user');
    try {
      await api.createUser({
        username: newUsername.trim(),
        full_name: newFullName.trim(),
        password: newPassword,
        role: newRole,
        is_active: true,
      });
      setNewUsername('');
      setNewFullName('');
      setNewPassword('');
      showToast('Учётная запись сотрудника создана');
      await loadAll();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка создания сотрудника', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handlePatchUser = async (
    uid: string,
    patch: { role?: UserRole; is_active?: boolean },
    msg: string,
  ) => {
    if (!isAdmin) return;
    setBusyAction(`usr-${uid}`);
    try {
      await api.patchUser(uid, patch);
      showToast(msg);
      await loadAll();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Не удалось обновить сотрудника', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleSendTelegramTest = async (recipientId?: string) => {
    if (!isAdmin) return;
    setTestingTelegram(true);
    try {
      const results = await api.sendTelegramTest(recipientId);
      if (results.length === 0) {
        showToast('Сначала добавьте хотя бы одного получателя Telegram', 'error');
      } else {
        const sent = results.filter((r) => r.status === 'sent').length;
        const firstErr = results.find((r) => r.error)?.error;
        if (sent > 0) {
          showToast(`Тестовое сообщение отправлено (${sent}/${results.length})`);
        } else {
          showToast(firstErr || 'Тестовое уведомление не отправлено', 'error');
        }
      }
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка тестовой отправки Telegram', 'error');
    } finally {
      setTestingTelegram(false);
    }
  };

  if (loading) return <LoadingState label="Загрузка параметров управления…" />;

  const visibleTabs: [SettingsTab, string][] = [
    ['cameras', 'Камеры и записи'],
    ['thresholds', 'Таймеры остановки'],
    ['recipients', 'Telegram и уведомления'],
    ...(isAdmin ? ([['users', 'Сотрудники и доступ']] as [SettingsTab, string][]) : []),
  ];

  return (
    <div className="space-y-6">
      <div className="bento-card p-5 sm:p-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold text-slate-100 tracking-tight">
            Управление системой и параметрами
          </h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Подключение камер, настройка времени фиксации по ПДД РК, оповещения в Telegram и права сотрудников
          </p>
        </div>

        <button
          type="button"
          disabled={busyAction !== null}
          onClick={() => void handleSyncRecordings()}
          className="h-10 inline-flex items-center gap-2 px-4 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
        >
          <FolderSync className={`w-4 h-4 text-gov ${busyAction === 'sync-rec' ? 'animate-spin' : ''}`} />
          Проверить папку recordings
        </button>
      </div>

      {/* Modern Pill Tabs */}
      <div className="flex flex-wrap items-center gap-2">
        {visibleTabs.map(([key, label]) => (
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
      </div>

      {error && <ApiErrorState message={error} onRetry={loadAll} />}

      {/* TAB 1: CAMERAS */}
      {tab === 'cameras' && (
        <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
          <div className="xl:col-span-2 bento-card divide-y divide-graphite-700 overflow-hidden">
            <div className="px-6 py-4 font-bold text-base text-slate-100">
              Подключённые источники ({cameras.length})
            </div>
            {cameras.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-400">Список камер пока пуст</div>
            ) : (
              cameras.map((c) => (
                <div key={c.id} className="px-6 py-4 flex items-center justify-between gap-4">
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-slate-100">
                      {c.name}{' '}
                      <span className="text-xs font-mono text-slate-400">({c.id})</span>
                    </div>
                    <div className="text-xs font-mono text-slate-400 truncate mt-1">
                      {c.display_source} • Размечено зон: {c.zones.length}
                    </div>
                  </div>
                  {isAdmin && (
                    <button
                      type="button"
                      disabled={busyAction === `del-cam-${c.id}`}
                      onClick={() => void handleDeleteCamera(c.id)}
                      className="p-2 rounded-xl hover:bg-red-500/12 text-slate-400 hover:text-red-400"
                      title="Удалить камеру"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  )}
                </div>
              ))
            )}
          </div>

          {isAdmin && (
            <form onSubmit={handleAddCamera} className="bento-card p-6 space-y-4">
              <h2 className="text-base font-bold text-slate-100">Подключить новую камеру</h2>
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                  Код поста (латиницей)
                </label>
                <input
                  required
                  value={camId}
                  onChange={(e) => setCamId(e.target.value)}
                  placeholder="cam-zhez-03"
                  className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-mono text-slate-100 focus:border-gov focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                  Адрес / название участка
                </label>
                <input
                  required
                  value={camName}
                  onChange={(e) => setCamName(e.target.value)}
                  placeholder="Пр. Сатпаева — Акимат"
                  className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                  Тип видеоисточника
                </label>
                <select
                  value={camKind}
                  onChange={(e) => setCamKind(e.target.value as SourceKind)}
                  className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100 focus:border-gov focus:outline-none"
                >
                  <option value="rtsp">Сетевая IP-камера (RTSP)</option>
                  <option value="mp4">Локальный видеофайл (MP4 / MKV)</option>
                  <option value="webcam">USB / встроенная камера</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                  Ссылка потока или путь к файлу
                </label>
                <input
                  required
                  value={camSource}
                  onChange={(e) => setCamSource(e.target.value)}
                  placeholder="rtsp://10.0.0.15:554/stream1"
                  className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-mono text-slate-100 focus:border-gov focus:outline-none"
                />
              </div>
              {camKind === 'rtsp' && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1.5">Логин RTSP</label>
                    <input
                      value={camUser}
                      onChange={(e) => setCamUser(e.target.value)}
                      className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1.5">Пароль RTSP</label>
                    <input
                      type="password"
                      value={camPass}
                      onChange={(e) => setCamPass(e.target.value)}
                      className="w-full h-10 px-3 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100"
                    />
                  </div>
                </div>
              )}
              <button
                type="submit"
                disabled={busyAction === 'add-cam'}
                className="w-full h-11 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-sm inline-flex items-center justify-center gap-2 shadow-sm"
              >
                <Plus className="w-4 h-4" />
                {busyAction === 'add-cam' ? 'Подключение…' : 'Подключить камеру'}
              </button>
            </form>
          )}
        </div>
      )}

      {/* TAB 2: THRESHOLDS */}
      {tab === 'thresholds' && (
        <form onSubmit={handleSaveThresholds} className="max-w-2xl bento-card p-6 sm:p-7 space-y-5">
          <div>
            <h2 className="text-base font-bold text-slate-100">
              Регламентные таймеры остановки и фиксации
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Настройте время, через которое система делает первый и второй доказательные кадры
            </p>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-300 mb-1.5">Пост камеры</label>
            <select
              value={threshCamId}
              onChange={(e) => handleSelectThresholdCam(e.target.value)}
              className="w-full h-11 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
            >
              {cameras.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.id})
                </option>
              ))}
            </select>
          </div>

          <div className="p-4 rounded-xl bg-graphite-850 border border-yellow-500/30 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="block text-xs font-bold text-yellow-400">
                Время для определения нарушения в жёлтой разметке (сек)
              </label>
              <div className="flex flex-wrap gap-1.5">
                {[3, 5, 10, 30, 60].map((sec) => (
                  <button
                    key={sec}
                    type="button"
                    disabled={!isAdmin}
                    onClick={() => setYellowSeconds(sec)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-mono font-bold border ${
                      Number(yellowSeconds) === sec
                        ? 'bg-gov text-white border-gov'
                        : 'bg-graphite-900 text-slate-300 border-graphite-700 hover:border-gov/50'
                    }`}
                  >
                    {sec}с
                  </button>
                ))}
              </div>
            </div>
            <input
              type="number"
              min={1}
              max={600}
              disabled={!isAdmin}
              value={yellowSeconds}
              onChange={(e) => setYellowSeconds(Number(e.target.value))}
              className="w-full h-11 px-3.5 rounded-xl bg-graphite-900 border border-graphite-600/80 text-sm font-mono text-slate-100 tabular-nums"
            />
            <span className="text-xs text-slate-400 block">
              Через сколько секунд неподвижной остановки на жёлтой линии ИИ сразу срабатывает красным сигналом и отправляет фото в Telegram и Оповещения (по умолчанию: 5 секунд).
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Время до Кадра №1 (сек)
              </label>
              <input
                type="number"
                min={5}
                max={3600}
                disabled={!isAdmin}
                value={detSeconds}
                onChange={(e) => setDetSeconds(Number(e.target.value))}
                className="w-full h-11 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm font-mono text-slate-100 tabular-nums"
              />
              <span className="text-xs text-slate-400 mt-1 block">По умолчанию: 120 секунд</span>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Доп. время на выезд до Кадра №2 (сек)
              </label>
              <input
                type="number"
                min={5}
                max={3600}
                disabled={!isAdmin}
                value={graceSeconds}
                onChange={(e) => setGraceSeconds(Number(e.target.value))}
                className="w-full h-11 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm font-mono text-slate-100 tabular-nums"
              />
              <span className="text-xs text-slate-400 mt-1 block">По умолчанию: +60 секунд</span>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Чувствительность неподвижности
              </label>
              <input
                type="number"
                step="0.005"
                min={0.002}
                max={0.2}
                disabled={!isAdmin}
                value={dispNorm}
                onChange={(e) => setDispNorm(Number(e.target.value))}
                className="w-full h-11 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm font-mono text-slate-100 tabular-nums"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Контрольная точка автомобиля
              </label>
              <select
                disabled={!isAdmin}
                value={anchorMethod}
                onChange={(e) => setAnchorMethod(e.target.value as AnchorMethod)}
                className="w-full h-11 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100"
              >
                <option value="bottom_center">По линии колёс (нижний центр — стандарт)</option>
                <option value="center">По геометрическому центру кузова</option>
                <option value="bottom_footprint_majority">По контуру колёсной базы (2 из 3 точек)</option>
              </select>
            </div>
          </div>

          {isAdmin && (
            <button
              type="submit"
              disabled={!threshCamId || busyAction === 'save-thresh'}
              className="h-11 px-6 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-sm inline-flex items-center gap-2 shadow-sm"
            >
              <Save className="w-4 h-4" />
              {busyAction === 'save-thresh' ? 'Сохранение…' : 'Сохранить параметры'}
            </button>
          )}
        </form>
      )}

      {/* TAB 3: RECIPIENTS */}
      {tab === 'recipients' && (
        <div className="space-y-5">
          {telegramStatus && (
            <div className="bento-card px-6 py-4 flex flex-wrap items-center justify-between gap-4 text-sm">
              <div className="flex flex-wrap items-center gap-5 text-xs">
                <span>
                  Токен Telegram-бота:{' '}
                  <strong
                    className={
                      telegramStatus.bot_token_configured ? 'text-emerald-400' : 'text-amber-300'
                    }
                  >
                    {telegramStatus.bot_token_configured ? 'Подключён' : 'Не задан в .env'}
                  </strong>
                </span>
                <span className="text-slate-400">
                  Пересылка кадров камер:{' '}
                  <strong className="text-slate-200">
                    {telegramStatus.send_customer_photos_enabled
                      ? 'Включена'
                      : 'Отключена (защита данных)'}
                  </strong>
                </span>
              </div>
              {isAdmin && (
                <button
                  type="button"
                  disabled={testingTelegram}
                  onClick={() => void handleSendTelegramTest()}
                  className="h-10 inline-flex items-center gap-2 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-xs shadow-sm"
                >
                  <Send className="w-4 h-4" />
                  {testingTelegram ? 'Отправка…' : 'Проверить отправку всем'}
                </button>
              )}
            </div>
          )}

          <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
            <div className="xl:col-span-2 bento-card divide-y divide-graphite-700 overflow-hidden">
              <div className="px-6 py-4 font-bold text-base text-slate-100">
                Получатели оперативных оповещений ({recipients.length})
              </div>
              {recipients.length === 0 ? (
                <div className="p-8 text-center text-sm text-slate-400">
                  Получатели ещё не добавлены
                </div>
              ) : (
                recipients.map((r) => (
                  <div key={r.id} className="px-6 py-4 flex items-center justify-between gap-4">
                    <div>
                      <div className="text-sm font-semibold text-slate-100">
                        {r.name}{' '}
                        {r.department && <span className="text-xs text-slate-400">• {r.department}</span>}
                      </div>
                      <div className="text-xs font-mono text-gov mt-1">
                        [{r.channel.toUpperCase()}] {r.destination}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {isAdmin && r.channel === 'telegram' && (
                        <button
                          type="button"
                          disabled={testingTelegram}
                          onClick={() => void handleSendTelegramTest(r.id)}
                          className="h-9 inline-flex items-center gap-1.5 px-3 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                        >
                          <Send className="w-3.5 h-3.5 text-gov" />
                          Тест
                        </button>
                      )}
                      {isAdmin && (
                        <button
                          type="button"
                          disabled={busyAction === `del-rcp-${r.id}`}
                          onClick={() => void handleDeleteRecipient(r.id)}
                          className="p-2 rounded-xl hover:bg-red-500/12 text-slate-400 hover:text-red-400"
                          title="Удалить получателя"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>

            {isAdmin && (
              <form onSubmit={handleAddRecipient} className="bento-card p-6 space-y-4">
                <h2 className="text-base font-bold text-slate-100">Добавить получателя</h2>
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                    Ф.И.О. / Дежурный пост
                  </label>
                  <input
                    required
                    value={rcpName}
                    onChange={(e) => setRcpName(e.target.value)}
                    placeholder="Старший смены ЦОУ"
                    className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                    Ведомство / Отдел
                  </label>
                  <input
                    value={rcpDept}
                    onChange={(e) => setRcpDept(e.target.value)}
                    placeholder="ДП области Ұлытау"
                    className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                    Канал связи
                  </label>
                  <select
                    value={rcpChannel}
                    onChange={(e) => setRcpChannel(e.target.value as NotificationChannel)}
                    className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100"
                  >
                    <option value="telegram">Мессенджер Telegram</option>
                    <option value="email">Электронная почта</option>
                    <option value="webhook">Внешний сервис (Webhook)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                    Chat ID / Почта / Адрес
                  </label>
                  <input
                    required
                    value={rcpDest}
                    onChange={(e) => setRcpDest(e.target.value)}
                    placeholder="123456789 или duty@gov.kz"
                    className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-mono text-slate-100 focus:border-gov focus:outline-none"
                  />
                </div>
                <button
                  type="submit"
                  disabled={busyAction === 'add-rcp'}
                  className="w-full h-11 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-sm shadow-sm"
                >
                  {busyAction === 'add-rcp' ? 'Сохранение…' : 'Сохранить получателя'}
                </button>
              </form>
            )}
          </div>
        </div>
      )}

      {/* TAB 4: USERS & RBAC */}
      {tab === 'users' && isAdmin && (
        <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
          <div className="xl:col-span-2 bento-card divide-y divide-graphite-700 overflow-hidden">
            <div className="px-6 py-4 font-bold text-base text-slate-100">
              Сотрудники и права доступа ({users.length})
            </div>
            {users.map((u) => (
              <div key={u.id} className="px-6 py-4 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="text-sm font-semibold text-slate-100">
                    {u.full_name}{' '}
                    <span className="text-xs font-mono text-slate-400">@{u.username}</span>
                  </div>
                  <div className="mt-1.5 flex items-center gap-2.5">
                    <RoleBadge role={u.role} />
                    <span
                      className={`text-xs font-semibold ${
                        u.is_active ? 'text-emerald-400' : 'text-red-400'
                      }`}
                    >
                      {u.is_active ? 'Активен' : 'Доступ закрыт'}
                    </span>
                  </div>
                </div>

                <div className="flex items-center gap-2.5">
                  <select
                    disabled={busyAction === `usr-${u.id}`}
                    value={u.role}
                    onChange={(e) =>
                      void handlePatchUser(
                        u.id,
                        { role: e.target.value as UserRole },
                        `Роль сотрудника @${u.username} обновлена`,
                      )
                    }
                    className="h-9 px-3 rounded-xl bg-graphite-850 border border-graphite-700 text-xs font-semibold text-slate-200"
                  >
                    <option value="ADMIN">Администратор</option>
                    <option value="OPERATOR">Оператор</option>
                    <option value="INSPECTOR">Инспектор</option>
                  </select>
                  <button
                    type="button"
                    disabled={busyAction === `usr-${u.id}`}
                    onClick={() =>
                      void handlePatchUser(
                        u.id,
                        { is_active: !u.is_active },
                        u.is_active
                          ? `Доступ @${u.username} приостановлен`
                          : `Доступ @${u.username} активирован`,
                      )
                    }
                    className="h-9 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                  >
                    {u.is_active ? 'Отключить' : 'Включить'}
                  </button>
                </div>
              </div>
            ))}
          </div>

          <form onSubmit={handleCreateUser} className="bento-card p-6 space-y-4">
            <h2 className="text-base font-bold text-slate-100">Добавить сотрудника</h2>
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Служебный логин (от 3 символов)
              </label>
              <input
                required
                minLength={3}
                value={newUsername}
                onChange={(e) => setNewUsername(e.target.value)}
                placeholder="inspector_02"
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs font-mono text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Ф.И.О. и должность
              </label>
              <input
                required
                value={newFullName}
                onChange={(e) => setNewFullName(e.target.value)}
                placeholder="Касымов Ерлан Серикович"
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Временный пароль (от 8 символов)
              </label>
              <input
                required
                type="password"
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm text-slate-100 focus:border-gov focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                Уровень полномочий
              </label>
              <select
                value={newRole}
                onChange={(e) => setNewRole(e.target.value as UserRole)}
                className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-xs text-slate-100"
              >
                <option value="OPERATOR">Оператор (мониторинг и отчёты)</option>
                <option value="INSPECTOR">Инспектор ДП (проверка карточек)</option>
                <option value="ADMIN">Администратор УЦТ (полный доступ)</option>
              </select>
            </div>
            <button
              type="submit"
              disabled={busyAction === 'add-user'}
              className="w-full h-11 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-sm shadow-sm"
            >
              {busyAction === 'add-user' ? 'Создание…' : 'Создать учётную запись'}
            </button>
          </form>
        </div>
      )}
    </div>
  );
};
