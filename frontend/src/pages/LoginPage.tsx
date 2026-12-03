import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertCircle,
  Camera,
  CheckCircle2,
  Eye,
  Lock,
  Moon,
  Send,
  ShieldCheck,
  Sun,
  User,
  Zap,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useToast } from '../context/ToastContext';
import { ApiError } from '../services/apiClient';
import type { UserRole } from '../types/api';

export const LoginPage: React.FC = () => {
  const { login, enterDemoMode } = useAuth();
  const { theme, setTheme } = useTheme();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (username.trim().length < 3 || password.length < 8) {
      setErrorMsg('Введите служебный логин (от 3 символов) и пароль (от 8 символов).');
      return;
    }
    setSubmitting(true);
    try {
      await login(username.trim(), password);
      showToast('Добро пожаловать в ситуационный центр Yellow Line Guard');
      navigate('/');
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        if (err.status === 429) {
          setErrorMsg(
            `Слишком много попыток входа. Повторите через ${err.retryAfter || 'несколько'} сек.`,
          );
        } else if (err.status === 401) {
          setErrorMsg('Неверный логин или пароль. Проверьте раскладку клавиатуры.');
        } else {
          setErrorMsg(err.message);
        }
      } else {
        setErrorMsg('Не удалось связаться с сервером авторизации.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleStartDemo = (role: UserRole) => {
    enterDemoMode(role);
    showToast(`Открыт демонстрационный режим (${role})`, 'info');
    navigate(role === 'INSPECTOR' ? '/violations' : '/');
  };

  return (
    <div className="min-h-screen bg-graphite-950 flex flex-col">
      {/* Top Bar with Theme Toggle */}
      <div className="w-full max-w-6xl mx-auto px-6 pt-6 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div
            style={{ background: 'linear-gradient(135deg, #FACC15 0%, #F59E0B 100%)', color: '#0F172A' }}
            className="w-10 h-10 rounded-xl flex items-center justify-center font-mono font-extrabold text-sm shadow-sm"
          >
            YLG
          </div>
          <div>
            <div className="text-base font-bold text-slate-100 leading-tight">Yellow Line Guard</div>
            <div className="text-xs text-slate-400">Государственная система видеоаналитики ПДД РК</div>
          </div>
        </div>

        <div className="inline-flex items-center p-1 rounded-xl bg-graphite-900 border border-graphite-700 shadow-card">
          <button
            type="button"
            onClick={() => setTheme('light')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold ${
              theme === 'light'
                ? 'bg-gov text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-100'
            }`}
          >
            <Sun className="w-3.5 h-3.5" />
            Дневная
          </button>
          <button
            type="button"
            onClick={() => setTheme('dark')}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold ${
              theme === 'dark'
                ? 'bg-gov text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-100'
            }`}
          >
            <Moon className="w-3.5 h-3.5" />
            Ночная
          </button>
        </div>
      </div>

      {/* Main Split Grid */}
      <div className="flex-1 w-full max-w-6xl mx-auto px-6 py-10 grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
        {/* Left Visual Product Showcase (replaces cheesy stock photos) */}
        <div className="lg:col-span-7 space-y-6">
          <div className="space-y-3">
            <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-gov/12 text-gov border border-gov/25 text-xs font-semibold">
              <Zap className="w-3.5 h-3.5" />
              УЦТ области Ұлытау • Интеллектуальный контроль разметки 1.4 / 1.10
            </span>
            <h1 className="text-2xl sm:text-3xl font-bold text-slate-100 tracking-tight leading-snug">
              Прозрачный контроль остановки и стоянки строго по ПДД Казахстана
            </h1>
            <p className="text-sm sm:text-base text-slate-400 leading-relaxed max-w-2xl">
              Система автоматически отличает проезжающий поток и разрешённые парковочные карманы от реальных нарушений ст. 597 КоАП РК, формируя карточку из двух доказательных кадров для проверки инспектором.
            </p>
          </div>

          {/* Interactive-style Bento Preview instead of stock guard photos */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {/* Card 1: Day/Night Optical Specs */}
            <div className="bento-card p-5 space-y-3">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-gov">
                  <Camera className="w-4 h-4" />
                  ИИ-зрение День / Ночь
                </span>
                <span className="px-2 py-0.5 rounded-full bg-emerald-500/12 text-emerald-400 text-[11px] font-mono font-semibold">
                  30 кадров/с
                </span>
              </div>
              <div className="video-stage rounded-xl p-3.5 space-y-2 border border-white/10">
                <div className="flex items-center justify-between text-[11px] font-mono text-white/75">
                  <span>CAM-01 • Пр. Абая</span>
                  <span className="text-emerald-400">CUDA • 14 мс</span>
                </div>
                <div className="h-20 rounded-lg bg-gradient-to-r from-slate-900 via-slate-800 to-slate-900 relative overflow-hidden flex items-center justify-between px-4 border border-yellow-400/40">
                  <div className="space-y-1">
                    <div className="text-[10px] font-mono text-yellow-300">⚠ Разметка 1.4 • ПДД п. 12.4</div>
                    <div
                      style={{ backgroundColor: '#FFFFFF', color: '#0F172A' }}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded font-mono text-xs font-bold"
                    >
                      <span style={{ backgroundColor: '#1D4ED8', color: '#FFF' }} className="px-1 rounded text-[9px]">
                        KZ
                      </span>
                      777 KBM 20
                    </div>
                  </div>
                  <div className="text-right font-mono">
                    <div className="text-xs font-bold text-red-400">03:05</div>
                    <div className="text-[10px] text-white/60">2 кадра готовы</div>
                  </div>
                </div>
              </div>
              <p className="text-xs text-slate-400">
                Устойчивое удержание трека и чтение ГРНЗ РК в дневном и инфракрасном ночном режимах.
              </p>
            </div>

            {/* Card 2: Mobile Telegram Inspector Alert Mockup */}
            <div className="bento-card p-5 space-y-3">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-gov">
                  <Send className="w-4 h-4" />
                  Мгновенная карточка инспектору
                </span>
                <span className="text-[11px] font-mono text-slate-400">Telegram Bot</span>
              </div>
              <div className="rounded-xl bg-graphite-850 border border-graphite-700 p-3.5 space-y-2 text-xs">
                <div className="font-semibold text-slate-100">🚨 Фиксация остановки • Пост №1</div>
                <div className="text-slate-300 space-y-0.5 text-[11px]">
                  <div>• ГРНЗ: <strong className="font-mono">777 KBM 20</strong></div>
                  <div>• Норма: ПДД РК п. 12.4 (ст. 597 ч. 1)</div>
                  <div>• Стоянка: 03 мин 05 сек (2 фото)</div>
                </div>
                <div className="pt-1">
                  <span className="inline-block px-2.5 py-1 rounded-lg bg-gov/15 text-gov font-semibold text-[11px]">
                    Открыть защищённую карточку →
                  </span>
                </div>
              </div>
              <p className="text-xs text-slate-400">
                Если водитель уехал вовремя — статус «Устранено», уведомление на штраф не отправляется.
              </p>
            </div>
          </div>

          {/* 3-Step Legal Guarantee Strip */}
          <div className="bento-card p-4 grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold text-slate-100">0% ложных на поток</div>
                <div className="text-slate-400">Транзит и парковочные карманы отсекаются ИИ</div>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold text-slate-100">2 кадра по регламенту</div>
                <div className="text-slate-400">Фото начала остановки и фото подтверждения</div>
              </div>
            </div>
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold text-slate-100">Решение за человеком</div>
                <div className="text-slate-400">Финальная проверка уполномоченным сотрудником</div>
              </div>
            </div>
          </div>
        </div>

        {/* Right Auth Card */}
        <div className="lg:col-span-5">
          <div className="bento-card p-7 sm:p-8 space-y-6">
            <div>
              <h2 className="text-xl font-bold text-slate-100 tracking-tight">Вход для сотрудников</h2>
              <p className="text-sm text-slate-400 mt-1">
                Введите служебный логин и пароль для доступа к камерам и журналу
              </p>
            </div>

            {errorMsg && (
              <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/30 flex items-start gap-2.5 text-xs text-red-400">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span className="font-medium">{errorMsg}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-200 mb-1.5" htmlFor="username">
                  Служебный логин
                </label>
                <div className="relative">
                  <User className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    id="username"
                    type="text"
                    autoComplete="username"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="admin"
                    className="w-full h-11 pl-10 pr-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 focus:border-gov focus:ring-2 focus:ring-gov/20 focus:outline-none text-sm text-slate-100 placeholder:text-slate-500"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-200 mb-1.5" htmlFor="password">
                  Пароль
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    id="password"
                    type="password"
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••••••"
                    className="w-full h-11 pl-10 pr-3.5 rounded-xl bg-graphite-850 border border-graphite-600/80 focus:border-gov focus:ring-2 focus:ring-gov/20 focus:outline-none text-sm text-slate-100 placeholder:text-slate-500"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="w-full h-11 px-4 rounded-xl bg-gov hover:bg-gov-hover text-white font-semibold text-sm flex items-center justify-center gap-2 shadow-sm"
              >
                {submitting ? (
                  <>
                    <span className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />
                    <span>Проверка учётных данных…</span>
                  </>
                ) : (
                  <>
                    <ShieldCheck className="w-4 h-4" />
                    <span>Войти в ситуационный центр</span>
                  </>
                )}
              </button>
            </form>

            {/* Demo Quick Roles */}
            <div className="pt-5 border-t border-graphite-700/80 space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
                <Eye className="w-4 h-4 text-gov" />
                <span>Быстрый обзор возможностей (без пароля)</span>
              </div>
              <div className="grid grid-cols-3 gap-2">
                {(
                  [
                    ['ADMIN', 'Админ УЦТ'],
                    ['OPERATOR', 'Оператор'],
                    ['INSPECTOR', 'Инспектор'],
                  ] as [UserRole, string][]
                ).map(([role, label]) => (
                  <button
                    key={role}
                    type="button"
                    onClick={() => handleStartDemo(role)}
                    className="h-9 px-2 rounded-xl bg-graphite-850 hover:bg-graphite-800 border border-graphite-700 text-xs font-semibold text-slate-200"
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
