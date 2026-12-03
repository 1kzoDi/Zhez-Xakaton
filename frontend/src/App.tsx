import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/AppLayout';
import { LoadingState } from './components/StateViews';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ThemeProvider } from './context/ThemeContext';
import { ToastProvider } from './context/ToastContext';
import { AlertsPage } from './pages/AlertsPage';
import { DashboardPage } from './pages/DashboardPage';
import { LoginPage } from './pages/LoginPage';
import { MonitoringPage } from './pages/MonitoringPage';
import { RtspCheckPage } from './pages/RtspCheckPage';
import { SettingsPage } from './pages/SettingsPage';
import { TelegramPage } from './pages/TelegramPage';
import { ViolationCardPage } from './pages/ViolationCardPage';
import { ViolationsPage } from './pages/ViolationsPage';
import { ZoneEditorPage } from './pages/ZoneEditorPage';
import type { UserRole } from './types/api';

const RequireAuth: React.FC<{ roles?: UserRole[]; children: React.ReactNode }> = ({
  roles,
  children,
}) => {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="min-h-screen bg-graphite-950 flex items-center justify-center p-6">
        <LoadingState label="Проверка служебной сессии…" />
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  if (roles && !roles.includes(user.role)) {
    return <Navigate to={user.role === 'INSPECTOR' ? '/violations' : '/'} replace />;
  }
  return <>{children}</>;
};

export const App: React.FC = () => (
  <ThemeProvider>
    <ToastProvider>
      <AuthProvider>
        <BrowserRouter basename={import.meta.env.BASE_URL}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              element={
                <RequireAuth>
                  <AppLayout />
                </RequireAuth>
              }
            >
              <Route
                index
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR']}>
                    <DashboardPage />
                  </RequireAuth>
                }
              />
              <Route
                path="monitoring"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR']}>
                    <MonitoringPage />
                  </RequireAuth>
                }
              />
              <Route
                path="rtsp"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR']}>
                    <RtspCheckPage />
                  </RequireAuth>
                }
              />
              <Route
                path="violations"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR', 'INSPECTOR']}>
                    <ViolationsPage />
                  </RequireAuth>
                }
              />
              <Route
                path="violations/:id"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR', 'INSPECTOR']}>
                    <ViolationCardPage />
                  </RequireAuth>
                }
              />
              <Route
                path="zones"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR']}>
                    <ZoneEditorPage />
                  </RequireAuth>
                }
              />
              <Route
                path="alerts"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR']}>
                    <AlertsPage />
                  </RequireAuth>
                }
              />
              <Route
                path="telegram"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR']}>
                    <TelegramPage />
                  </RequireAuth>
                }
              />
              <Route
                path="settings"
                element={
                  <RequireAuth roles={['ADMIN', 'OPERATOR']}>
                    <SettingsPage />
                  </RequireAuth>
                }
              />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ToastProvider>
  </ThemeProvider>
);
