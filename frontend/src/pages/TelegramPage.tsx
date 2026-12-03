import React, { useCallback, useEffect, useState } from 'react';
import {
  Camera,
  CheckCircle2,
  ExternalLink,
  HelpCircle,
  Send,
  ShieldCheck,
  Trash2,
  UserPlus,
} from 'lucide-react';
import { ApiErrorState, LoadingState } from '../components/StateViews';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { api } from '../services/apiClient';
import type { NotificationRecipient, TelegramStatus } from '../types/api';

export const TelegramPage: React.FC = () => {
  const { hasRole } = useAuth();
  const { showToast } = useToast();
  const isAdmin = hasRole('ADMIN');

  const [recipients, setRecipients] = useState<NotificationRecipient[]>([]);
  const [telegramStatus, setTelegramStatus] = useState<TelegramStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const [rcpName, setRcpName] = useState('');
  const [rcpDept, setRcpDept] = useState('');
  const [rcpDest, setRcpDest] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [rcps, tgStat] = await Promise.all([
        api.listRecipients(),
        api.getTelegramStatus().catch(() => null),
      ]);
      setRecipients(rcps.filter((r) => r.channel === 'telegram'));
      setTelegramStatus(tgStat);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Не удалось загрузить настройки Telegram');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleAddRecipient = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isAdmin) return;
    setBusyAction('add-rcp');
    try {
      await api.createRecipient({
        name: rcpName.trim(),
        department: rcpDept.trim(),
        channel: 'telegram',
        destination: rcpDest.trim(),
        enabled: true,
      });
      setRcpName('');
      setRcpDept('');
      setRcpDest('');
      showToast('Получатель Telegram успешно добавлен');
      await loadData();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка добавления получателя', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteRecipient = async (id: string) => {
    if (!isAdmin) return;
    setBusyAction(`del-${id}`);
    try {
      await api.deleteRecipient(id);
      showToast('Получатель удалён', 'info');
      await loadData();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка удаления получателя', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleSendTest = async (recipientId?: string) => {
    if (!isAdmin) return;
    setTestingId(recipientId ?? '__all__');
    try {
      const res = await api.sendTelegramTest(recipientId);
      const sentCount = res.filter((r) => r.status === 'sent').length;
      if (sentCount > 0) {
        showToast(`Тестовое сообщение с фото доставлено (${sentCount})`, 'success');
      } else {
        const firstErr = res[0]?.error || 'Нет активных получателей Telegram';
        showToast(`Не удалось отправить: ${firstErr}`, 'error');
      }
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Ошибка отправки теста в Telegram', 'error');
    } finally {
      setTestingId(null);
    }
  };

  if (loading) return <LoadingState label="Загрузка параметров Telegram-бота…" />;
  if (error) return <ApiErrorState message={error} onRetry={loadData} />;

  const botReady = Boolean(telegramStatus?.bot_token_configured);
  const photosEnabled = Boolean(telegramStatus?.send_customer_photos_enabled);

  return (
    <div className="space-y-6">
      {/* Status Bento Strip */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        <div className="bento-card p-5 flex items-center gap-4">
          <div
            className={`w-11 h-11 rounded-2xl flex items-center justify-center shrink-0 ${
              botReady ? 'bg-emerald-500/15 text-emerald-400' : 'bg-amber-500/15 text-amber-400'
            }`}
          >
            <Send className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <div className="text-xs text-slate-400 font-medium">Telegram-бот</div>
            <div className={`text-base font-bold mt-0.5 ${botReady ? 'text-emerald-400' : 'text-amber-400'}`}>
              {botReady ? 'Подключён и активен' : 'Токен не задан'}
            </div>
            <a
              href="https://t.me/Zhez_camera_bot"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-xs text-gov hover:underline mt-0.5"
            >
              @Zhez_camera_bot
              <ExternalLink className="w-3 h-3" />
            </a>
          </div>
        </div>

        <div className="bento-card p-5 flex items-center gap-4">
          <div
            className={`w-11 h-11 rounded-2xl flex items-center justify-center shrink-0 ${
              photosEnabled ? 'bg-gov/15 text-gov' : 'bg-slate-500/15 text-slate-400'
            }`}
          >
            <Camera className="w-5 h-5" />
          </div>
          <div>
            <div className="text-xs text-slate-400 font-medium">Фото нарушений</div>
            <div className="text-base font-bold text-slate-100 mt-0.5">
              {photosEnabled ? 'Отправляются сразу' : 'Только текст и ссылка'}
            </div>
            <div className="text-xs text-slate-400 mt-0.5">
              {photosEnabled ? 'С красной рамкой и статьёй ПДД РК' : 'Включите YLG_TELEGRAM_SEND_PHOTOS'}
            </div>
          </div>
        </div>

        <div className="bento-card p-5 flex items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="w-11 h-11 rounded-2xl bg-emerald-500/15 text-emerald-400 flex items-center justify-center shrink-0">
              <ShieldCheck className="w-5 h-5" />
            </div>
            <div>
              <div className="text-xs text-slate-400 font-medium">Активных получателей</div>
              <div className="text-2xl font-bold font-mono text-slate-100 mt-0.5">
                {recipients.filter((r) => r.enabled).length}
              </div>
            </div>
          </div>
          {isAdmin && (
            <button
              type="button"
              disabled={testingId !== null || recipients.length === 0}
              onClick={() => void handleSendTest()}
              className="h-10 px-4 rounded-xl bg-gov hover:bg-gov-hover disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-2 shadow-sm shrink-0"
            >
              <Send className="w-3.5 h-3.5" />
              {testingId === '__all__' ? 'Отправка…' : 'Тест всем'}
            </button>
          )}
        </div>
      </div>

      {/* Main Grid: Recipients + Add Form */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div className="xl:col-span-2 space-y-6">
          <div className="bento-card divide-y divide-graphite-700 overflow-hidden">
            <div className="px-6 py-4 flex items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-bold text-slate-100">
                  Получатели в Telegram ({recipients.length})
                </h2>
                <p className="text-xs text-slate-400 mt-0.5">
                  При фиксации нарушения бот мгновенно отправит фото с камеры и карточку ПДД РК этим сотрудникам
                </p>
              </div>
            </div>

            {recipients.length === 0 ? (
              <div className="p-10 text-center space-y-2">
                <div className="text-sm font-semibold text-slate-200">
                  Получатели Telegram ещё не добавлены
                </div>
                <p className="text-xs text-slate-400 max-w-md mx-auto">
                  Нажмите <strong>/start</strong> в боте <strong>@Zhez_camera_bot</strong>, узнайте свой
                  числовой Chat ID через <strong>@userinfobot</strong> и добавьте его в форме справа.
                </p>
              </div>
            ) : (
              recipients.map((r) => (
                <div key={r.id} className="px-6 py-4 flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <div className="text-sm font-semibold text-slate-100 flex items-center gap-2">
                      <span>{r.name}</span>
                      {r.department && (
                        <span className="text-xs font-normal text-slate-400">• {r.department}</span>
                      )}
                    </div>
                    <div className="text-xs font-mono text-gov mt-1">Chat ID: {r.destination}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    {isAdmin && (
                      <button
                        type="button"
                        disabled={testingId !== null}
                        onClick={() => void handleSendTest(r.id)}
                        className="h-9 inline-flex items-center gap-1.5 px-3.5 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                      >
                        <Send className="w-3.5 h-3.5 text-gov" />
                        {testingId === r.id ? 'Отправка…' : 'Тест'}
                      </button>
                    )}
                    {isAdmin && (
                      <button
                        type="button"
                        disabled={busyAction === `del-${r.id}`}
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

          {/* Preview of what the Telegram alert contains */}
          <div className="bento-card p-6 space-y-4">
            <div className="flex items-center gap-2.5">
              <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
              <h3 className="text-sm font-bold text-slate-100">
                Формат мгновенного уведомления в Telegram
              </h3>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs text-slate-300">
              <div className="p-3.5 rounded-xl bg-graphite-850 border border-graphite-700/70">
                <div className="font-semibold text-slate-100 mb-1">1. Фотография нарушения сразу</div>
                К сообщению прикрепляется стоп-кадр с камеры с красной рамкой вокруг автомобиля-нарушителя и штампом даты/времени.
              </div>
              <div className="p-3.5 rounded-xl bg-graphite-850 border border-graphite-700/70">
                <div className="font-semibold text-slate-100 mb-1">2. Юридическая карточка ПДД РК</div>
                В подписи под фото указаны камера, госномер (ГРНЗ), пункт ПДД РК (п. 12.4 / 12.5), статья КоАП РК ст. 597, длительность стоянки и ссылка.
              </div>
            </div>
          </div>
        </div>

        {/* Right column: Add Telegram Recipient + Quick Guide */}
        <div className="space-y-5">
          {isAdmin && (
            <form onSubmit={handleAddRecipient} className="bento-card p-6 space-y-4">
              <div className="flex items-center gap-2">
                <UserPlus className="w-4 h-4 text-gov" />
                <h2 className="text-base font-bold text-slate-100">Подключить получателя</h2>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                  Ф.И.О. / Дежурный пост
                </label>
                <input
                  required
                  value={rcpName}
                  onChange={(e) => setRcpName(e.target.value)}
                  placeholder="Дежурный инспектор ЦОУ"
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
                  Числовой Chat ID в Telegram
                </label>
                <input
                  required
                  value={rcpDest}
                  onChange={(e) => setRcpDest(e.target.value)}
                  placeholder="Например: 482910384"
                  className="w-full h-10 px-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 text-sm font-mono text-slate-100 focus:border-gov focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={busyAction === 'add-rcp'}
                className="w-full h-11 px-4 rounded-xl bg-gov hover:bg-gov-hover disabled:opacity-50 text-white font-semibold text-sm shadow-sm"
              >
                {busyAction === 'add-rcp' ? 'Сохранение…' : 'Сохранить получателя'}
              </button>
            </form>
          )}

          <div className="bento-card p-5 space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-100">
              <HelpCircle className="w-4 h-4 text-gov" />
              Как быстро подключить сотрудника
            </div>
            <ol className="text-xs text-slate-300 space-y-2 list-decimal list-inside">
              <li>
                Откройте бота{' '}
                <a
                  href="https://t.me/Zhez_camera_bot"
                  target="_blank"
                  rel="noreferrer"
                  className="text-gov font-semibold hover:underline"
                >
                  @Zhez_camera_bot
                </a>{' '}
                и нажмите <strong>/start</strong>.
              </li>
              <li>
                Узнайте числовой ID через{' '}
                <a
                  href="https://t.me/userinfobot"
                  target="_blank"
                  rel="noreferrer"
                  className="text-gov font-semibold hover:underline"
                >
                  @userinfobot
                </a>
                .
              </li>
              <li>Вставьте цифры в поле Chat ID, сохраните и нажмите «Тест».</li>
            </ol>
          </div>
        </div>
      </div>
    </div>
  );
};
