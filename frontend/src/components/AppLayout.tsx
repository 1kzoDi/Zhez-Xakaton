import React, { useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Bell,
  FileWarning,
  LayoutDashboard,
  LogOut,
  Menu,
  MonitorPlay,
  Moon,
  PenTool,
  Radio,
  Send,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sun,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import type { UserRole } from '../types/api';
import { RoleBadge } from './StatusBadges';

interface NavItem {
  to: string;
  label: string;
  subtitle: string;
  icon: React.FC<{ className?: string }>;
  roles: UserRole[];
}

const NAV_ITEMS: NavItem[] = [
  {
    to: '/',
    label: 'Сводка центра',
    subtitle: 'Оперативные показатели и аналитика',
    icon: LayoutDashboard,
    roles: ['ADMIN', 'OPERATOR'],
  },
  {
    to: '/monitoring',
    label: 'Видеомониторинг',
    subtitle: 'Потоки камер 30 FPS и контроль ПДД РК',
    icon: MonitorPlay,
    roles: ['ADMIN', 'OPERATOR'],
  },
  {
    to: '/rtsp',
    label: 'RTSP-потоки',
    subtitle: 'Проверка IP-камер, тестовый кадр и подключение',
    icon: Radio,
    roles: ['ADMIN', 'OPERATOR'],
  },
  {
    to: '/violations',
    label: 'Журнал событий',
    subtitle: 'Реестр фиксаций и выгрузка отчётов Excel',
    icon: FileWarning,
    roles: ['ADMIN', 'OPERATOR', 'INSPECTOR'],
  },
  {
    to: '/zones',
    label: 'Разметка зон',
    subtitle: 'Настройка участков жёлтой линии на камерах',
    icon: PenTool,
    roles: ['ADMIN', 'OPERATOR'],
  },
  {
    to: '/alerts',
    label: 'Оповещения',
    subtitle: 'События, требующие внимания дежурного',
    icon: Bell,
    roles: ['ADMIN', 'OPERATOR'],
  },
  {
    to: '/telegram',
    label: 'Telegram',
    subtitle: 'Мгновенная отправка фото нарушений в Telegram-бот',
    icon: Send,
    roles: ['ADMIN', 'OPERATOR'],
  },
  {
    to: '/settings',
    label: 'Управление',
    subtitle: 'Камеры, таймеры, уведомления и сотрудники',
    icon: Settings,
    roles: ['ADMIN', 'OPERATOR'],
  },
];

export const AppLayout: React.FC = () => {
  const { user, isDemoMode, switchDemoRole, logout } = useAuth();
  const { theme, setTheme } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);

  if (!user) return null;

  const visibleNav = NAV_ITEMS.filter((item) => item.roles.includes(user.role));
  const currentNav =
    visibleNav.find((item) =>
      item.to === '/' ? location.pathname === '/' : location.pathname.startsWith(item.to),
    ) || visibleNav[0];

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  return (
    <div className="min-h-screen flex flex-col bg-graphite-950 text-slate-100">
      {/* Demo Mode Banner */}
      {isDemoMode && (
        <div
          style={{ backgroundColor: '#FEF3C7', color: '#78350F', borderColor: '#F59E0B' }}
          className="no-print px-5 py-2 text-xs font-medium flex flex-wrap items-center justify-between gap-2 border-b"
        >
          <div className="flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 shrink-0" />
            <span>
              <strong>Демонстрационный режим:</strong> показаны учебные примеры без записи в рабочую базу данных.
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-[11px] font-semibold mr-1">Просмотр от лица:</span>
            {(['ADMIN', 'OPERATOR', 'INSPECTOR'] as UserRole[]).map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => {
                  switchDemoRole(r);
                  if (r === 'INSPECTOR') navigate('/violations');
                }}
                style={
                  user.role === r
                    ? { backgroundColor: '#78350F', color: '#FFFFFF' }
                    : { backgroundColor: '#FDE68A', color: '#78350F' }
                }
                className="px-2.5 py-1 rounded-lg text-[11px] font-mono font-bold"
              >
                {r}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="flex-1 flex min-h-0">
        {/* Spacious Modern Sidebar */}
        <aside className="no-print hidden lg:flex lg:flex-col lg:w-72 bg-graphite-900 border-r border-graphite-700/80 shrink-0">
          <div className="h-20 px-6 flex items-center gap-3.5 border-b border-graphite-700/70">
            <div
              style={{ background: 'linear-gradient(135deg, #FACC15 0%, #F59E0B 100%)', color: '#0F172A' }}
              className="w-10 h-10 rounded-xl flex items-center justify-center font-mono font-extrabold text-sm shadow-sm shrink-0"
            >
              YLG
            </div>
            <div>
              <div className="text-base font-bold tracking-tight text-slate-100 leading-tight">
                Yellow Line Guard
              </div>
              <div className="text-xs text-slate-400 leading-tight mt-0.5">
                Цифровой контроль УЦТ
              </div>
            </div>
          </div>

          <nav className="flex-1 px-4 py-5 space-y-1.5">
            {visibleNav.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === '/'}
                  className={({ isActive }) =>
                    `flex items-center gap-3.5 px-3.5 py-3 rounded-xl text-sm font-medium transition-all ${
                      isActive
                        ? 'bg-gov text-white shadow-sm font-semibold'
                        : 'text-slate-300 hover:bg-graphite-850 hover:text-slate-100'
                    }`
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <span>{item.label}</span>
                </NavLink>
              );
            })}
          </nav>

          {/* Clean User Card */}
          <div className="p-4 m-4 rounded-2xl bg-graphite-850 border border-graphite-700/70 space-y-3">
            <div className="space-y-1">
              <div className="text-sm font-semibold text-slate-100 truncate">{user.full_name}</div>
              <div className="text-xs font-mono text-slate-400 truncate">@{user.username}</div>
              <div className="pt-1">
                <RoleBadge role={user.role} />
              </div>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              className="w-full h-10 inline-flex items-center justify-center gap-2 px-3 rounded-xl bg-graphite-900 hover:bg-graphite-800 border border-graphite-600/80 text-xs font-semibold text-slate-200"
            >
              <LogOut className="w-4 h-4 text-slate-400" />
              Выйти из системы
            </button>
          </div>
        </aside>

        {/* Right Content Area + Top Header with Light/Dark Switcher */}
        <div className="flex-1 flex flex-col min-w-0">
          <header className="no-print h-16 sm:h-20 px-4 sm:px-8 bg-graphite-900/85 backdrop-blur-md border-b border-graphite-700/70 flex items-center justify-between gap-4 sticky top-0 z-30">
            <div className="flex items-center gap-3 min-w-0">
              <button
                type="button"
                onClick={() => setMobileOpen(!mobileOpen)}
                className="lg:hidden p-2 rounded-xl bg-graphite-850 border border-graphite-700 text-slate-200"
                aria-label="Открыть меню"
              >
                {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
              </button>
              <div className="min-w-0">
                <div className="text-sm sm:text-base font-bold text-slate-100 truncate">
                  {currentNav?.label || 'Ситуационный центр'}
                </div>
                <div className="hidden sm:block text-xs text-slate-400 truncate">
                  {currentNav?.subtitle || 'Интеллектуальный видеомониторинг ПДД РК'}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-3 shrink-0">
              <div className="hidden md:inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-emerald-500/10 border border-emerald-500/25 text-xs font-medium text-emerald-400">
                <ShieldCheck className="w-3.5 h-3.5" />
                <span>ПДД РК • Без автоштрафов</span>
              </div>

              {/* Segmented Theme Switcher: Daylight vs Smart Night */}
              <div
                role="group"
                aria-label="Тема оформления"
                className="inline-flex items-center p-1 rounded-xl bg-graphite-850 border border-graphite-700/80"
              >
                <button
                  type="button"
                  onClick={() => setTheme('light')}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                    theme === 'light'
                      ? 'bg-graphite-900 text-gov shadow-sm'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Sun className="w-3.5 h-3.5" />
                  <span>Дневная</span>
                </button>
                <button
                  type="button"
                  onClick={() => setTheme('dark')}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                    theme === 'dark'
                      ? 'bg-graphite-900 text-gov shadow-sm'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Moon className="w-3.5 h-3.5" />
                  <span>Ночная</span>
                </button>
              </div>
            </div>
          </header>

          {mobileOpen && (
            <div className="no-print lg:hidden bg-graphite-900 border-b border-graphite-700 px-4 py-4 space-y-1.5 shadow-elevated">
              {visibleNav.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.to === '/'}
                    onClick={() => setMobileOpen(false)}
                    className={({ isActive }) =>
                      `flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium ${
                        isActive
                          ? 'bg-gov text-white font-semibold'
                          : 'text-slate-300 hover:bg-graphite-850'
                      }`
                    }
                  >
                    <Icon className="w-4 h-4" />
                    <span>{item.label}</span>
                  </NavLink>
                );
              })}
              <div className="pt-3 mt-2 border-t border-graphite-700 flex items-center justify-between">
                <RoleBadge role={user.role} />
                <button
                  type="button"
                  onClick={handleLogout}
                  className="px-3 py-1.5 rounded-lg bg-red-500/10 text-xs font-semibold text-red-400 inline-flex items-center gap-1.5"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  Выйти
                </button>
              </div>
            </div>
          )}

          {/* Spacious Main Workspace */}
          <main className="flex-1 p-5 sm:p-8 max-w-[1600px] w-full mx-auto overflow-y-auto">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  );
};
