import React, { createContext, useContext, useEffect, useState } from 'react';
import {
  api,
  getAuthToken,
  isDemoModeActive,
  setAuthToken,
  setDemoModeState,
} from '../services/apiClient';
import { demoStore } from '../services/demoStore';
import type { UserProfile, UserRole } from '../types/api';

interface AuthContextValue {
  user: UserProfile | null;
  loading: boolean;
  isDemoMode: boolean;
  login: (username: string, password: string) => Promise<void>;
  enterDemoMode: (role?: UserRole) => void;
  switchDemoRole: (role: UserRole) => void;
  logout: () => Promise<void>;
  hasRole: (...roles: UserRole[]) => boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [isDemoMode, setIsDemoMode] = useState<boolean>(isDemoModeActive());

  useEffect(() => {
    let cancelled = false;
    async function restoreSession() {
      if (isDemoModeActive()) {
        const u = await api.getMe();
        if (!cancelled) {
          setUser(u);
          setIsDemoMode(true);
          setLoading(false);
        }
        return;
      }
      try {
        const u = await api.getMe();
        if (!cancelled) {
          if (u && typeof u === 'object' && typeof u.username === 'string' && typeof u.role === 'string') {
            setUser(u);
          } else {
            setAuthToken(null);
            setUser(null);
          }
        }
      } catch {
        if (!cancelled) {
          setAuthToken(null);
          setUser(null);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }
    void restoreSession();
    const onUnauth = () => {
      if (!cancelled) {
        setAuthToken(null);
        setIsDemoMode(false);
        setUser(null);
      }
    };
    window.addEventListener('ylg:unauthorized', onUnauth);
    return () => {
      cancelled = true;
      window.removeEventListener('ylg:unauthorized', onUnauth);
    };
  }, []);

  const login = async (username: string, password: string) => {
    const resp = await api.login(username, password);
    setIsDemoMode(false);
    setUser(resp.user);
  };

  const enterDemoMode = (role: UserRole = 'ADMIN') => {
    setAuthToken(null);
    setDemoModeState(true, role);
    setIsDemoMode(true);
    setUser(demoStore.getDemoUserByRole(role));
  };

  const switchDemoRole = (role: UserRole) => {
    if (!isDemoMode) return;
    setDemoModeState(true, role);
    setUser(demoStore.getDemoUserByRole(role));
  };

  const logout = async () => {
    await api.logout();
    setIsDemoMode(false);
    setUser(null);
  };

  const hasRole = (...roles: UserRole[]) => {
    if (!user) return false;
    return roles.includes(user.role);
  };

  // Expose whether token exists to avoid flash
  void getAuthToken;

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        isDemoMode,
        login,
        enterDemoMode,
        switchDemoRole,
        logout,
        hasRole,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
