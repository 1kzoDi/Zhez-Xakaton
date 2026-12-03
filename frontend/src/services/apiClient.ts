import type {
  AlertItem,
  AnalyticsSummary,
  AuthSessionResponse,
  CalibrationRuleCreatePayload,
  CalibrationRuleItem,
  CameraCreatePayload,
  CameraItem,
  CameraSettings,
  CameraTelemetry,
  DetailedAnalytics,
  NotificationRecipient,
  PaginatedResponse,
  RtspProbePayload,
  RtspProbeResult,
  TelegramDeliveryResult,
  TelegramStatus,
  UserProfile,
  UserRole,
  ViolationCard,
  ViolationJournalItem,
  ViolationsFilterParams,
  ZoneCreateUpdatePayload,
  ZoneItem,
} from '../types/api';
import { demoStore, makeDemoRoadSvgDataUrl } from './demoStore';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

export class ApiError extends Error {
  status: number;
  retryAfter?: string | null;

  constructor(message: string, status: number, retryAfter?: string | null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

let activeToken: string | null = sessionStorage.getItem('ylg_access_token');
let demoModeEnabled: boolean = sessionStorage.getItem('ylg_demo_mode') === 'true';
let demoActiveRole: UserRole = (sessionStorage.getItem('ylg_demo_role') as UserRole) || 'ADMIN';

export function setAuthToken(token: string | null): void {
  activeToken = token;
  if (token) {
    sessionStorage.setItem('ylg_access_token', token);
  } else {
    sessionStorage.removeItem('ylg_access_token');
  }
}

export function getAuthToken(): string | null {
  return activeToken;
}

export function setDemoModeState(enabled: boolean, role: UserRole = 'ADMIN'): void {
  demoModeEnabled = enabled;
  demoActiveRole = role;
  if (enabled) {
    sessionStorage.setItem('ylg_demo_mode', 'true');
    sessionStorage.setItem('ylg_demo_role', role);
  } else {
    sessionStorage.removeItem('ylg_demo_mode');
    sessionStorage.removeItem('ylg_demo_role');
  }
}

export function isDemoModeActive(): boolean {
  return demoModeEnabled;
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (!headers.has('Content-Type') && init.body && !(init.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  if (activeToken) {
    headers.set('Authorization', `Bearer ${activeToken}`);
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      credentials: 'include',
    });
  } catch {
    throw new ApiError(
      'Нет связи с FastAPI сервером. Убедитесь, что backend запущен на порту 8000.',
      0,
    );
  }

  if (res.status === 204) {
    return undefined as T;
  }

  let data: unknown = null;
  const contentType = res.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    data = await res.json();
  } else {
    data = await res.text();
  }

  if (!res.ok) {
    if (
      res.status === 401 &&
      !path.includes('/api/v1/auth/login') &&
      !path.includes('/api/v1/auth/me')
    ) {
      setAuthToken(null);
      window.dispatchEvent(new Event('ylg:unauthorized'));
    }
    const detail =
      typeof data === 'object' && data !== null && 'detail' in data
        ? String((data as { detail: unknown }).detail)
        : `Ошибка HTTP ${res.status}`;
    throw new ApiError(detail, res.status, res.headers.get('Retry-After'));
  }

  if (!contentType.includes('application/json')) {
    throw new ApiError(
      'Сервер API не подключён (статический режим). Воспользуйтесь кнопкой «Войти в демо-режим».',
      503,
    );
  }

  return data as T;
}

export const api = {
  // --- Auth ---
  async login(username: string, password: string): Promise<AuthSessionResponse> {
    const resp = await requestJson<AuthSessionResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
    setDemoModeState(false);
    setAuthToken(resp.access_token);
    return resp;
  },

  async logout(): Promise<void> {
    if (demoModeEnabled) {
      setDemoModeState(false);
      return;
    }
    try {
      await requestJson<void>('/api/v1/auth/logout', { method: 'POST' });
    } finally {
      setAuthToken(null);
    }
  },

  async getMe(): Promise<UserProfile> {
    if (demoModeEnabled) {
      return demoStore.getDemoUserByRole(demoActiveRole);
    }
    return requestJson<UserProfile>('/api/v1/auth/me');
  },

  // --- Analytics & Alerts ---
  async getAnalyticsSummary(): Promise<AnalyticsSummary> {
    if (demoModeEnabled) return demoStore.getAnalytics();
    return requestJson<AnalyticsSummary>('/api/v1/analytics/summary');
  },

  async listAlerts(acknowledged?: boolean, page = 1, pageSize = 25): Promise<PaginatedResponse<AlertItem>> {
    if (demoModeEnabled) {
      const filtered =
        acknowledged === undefined
          ? demoStore.alerts
          : demoStore.alerts.filter((a) => a.acknowledged === acknowledged);
      return {
        items: filtered,
        total: filtered.length,
        page: 1,
        page_size: pageSize,
        total_pages: filtered.length ? 1 : 0,
      };
    }
    const qs = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (acknowledged !== undefined) qs.set('acknowledged', String(acknowledged));
    return requestJson<PaginatedResponse<AlertItem>>(`/api/v1/alerts?${qs.toString()}`);
  },

  async acknowledgeAlert(alertId: string): Promise<AlertItem> {
    if (demoModeEnabled) {
      const item = demoStore.alerts.find((a) => a.id === alertId);
      if (!item) throw new ApiError('Оповещение не найдено', 404);
      item.acknowledged = true;
      item.acknowledged_by = demoStore.getDemoUserByRole(demoActiveRole).username;
      item.acknowledged_at_utc = new Date().toISOString();
      return { ...item };
    }
    return requestJson<AlertItem>(`/api/v1/alerts/${encodeURIComponent(alertId)}/acknowledge`, {
      method: 'POST',
    });
  },

  async acknowledgeAllAlerts(): Promise<{ acknowledged_count: number }> {
    if (demoModeEnabled) {
      let count = 0;
      for (const a of demoStore.alerts) {
        if (!a.acknowledged) {
          a.acknowledged = true;
          a.acknowledged_by = demoStore.getDemoUserByRole(demoActiveRole).username;
          a.acknowledged_at_utc = new Date().toISOString();
          count += 1;
        }
      }
      return { acknowledged_count: count };
    }
    return requestJson<{ acknowledged_count: number }>('/api/v1/alerts/acknowledge-all', {
      method: 'POST',
    });
  },

  // --- Cameras, Streams, Telemetry & Zones ---
  async listCameras(): Promise<CameraItem[]> {
    if (demoModeEnabled) return [...demoStore.cameras];
    return requestJson<CameraItem[]>('/api/v1/cameras');
  },

  async syncRecordings(): Promise<CameraItem[]> {
    if (demoModeEnabled) return [...demoStore.cameras];
    return requestJson<CameraItem[]>('/api/v1/cameras/sync-recordings', { method: 'POST' });
  },

  async createCamera(payload: CameraCreatePayload): Promise<CameraItem> {
    if (demoModeEnabled) return demoStore.addCamera(payload);
    return requestJson<CameraItem>('/api/v1/cameras', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async deleteCamera(cameraId: string): Promise<void> {
    if (demoModeEnabled) {
      demoStore.cameras = demoStore.cameras.filter((c) => c.id !== cameraId);
      return;
    }
    return requestJson<void>(`/api/v1/cameras/${encodeURIComponent(cameraId)}`, {
      method: 'DELETE',
    });
  },

  async startStream(cameraId: string): Promise<void> {
    if (demoModeEnabled) return;
    await requestJson(`/api/v1/streams/${encodeURIComponent(cameraId)}/start`, { method: 'POST' });
  },

  async stopStream(cameraId: string): Promise<void> {
    if (demoModeEnabled) return;
    await requestJson(`/api/v1/streams/${encodeURIComponent(cameraId)}/stop`, { method: 'POST' });
  },

  async getCameraTelemetry(cameraId: string): Promise<CameraTelemetry> {
    if (demoModeEnabled) return demoStore.getTelemetry(cameraId);
    return requestJson<CameraTelemetry>(`/api/v1/streams/${encodeURIComponent(cameraId)}/telemetry`);
  },

  async createZone(cameraId: string, payload: ZoneCreateUpdatePayload): Promise<ZoneItem> {
    if (demoModeEnabled) return demoStore.saveZone(cameraId, null, payload);
    return requestJson<ZoneItem>(`/api/v1/cameras/${encodeURIComponent(cameraId)}/zones`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async updateZone(cameraId: string, zoneId: string, payload: ZoneCreateUpdatePayload): Promise<ZoneItem> {
    if (demoModeEnabled) return demoStore.saveZone(cameraId, zoneId, payload);
    return requestJson<ZoneItem>(
      `/api/v1/cameras/${encodeURIComponent(cameraId)}/zones/${encodeURIComponent(zoneId)}`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      },
    );
  },

  async deleteZone(cameraId: string, zoneId: string): Promise<void> {
    if (demoModeEnabled) {
      demoStore.deleteZone(cameraId, zoneId);
      return;
    }
    return requestJson<void>(
      `/api/v1/cameras/${encodeURIComponent(cameraId)}/zones/${encodeURIComponent(zoneId)}`,
      { method: 'DELETE' },
    );
  },

  async listCalibrationRules(cameraId: string): Promise<CalibrationRuleItem[]> {
    if (demoModeEnabled) return [];
    return requestJson<CalibrationRuleItem[]>(
      `/api/v1/cameras/${encodeURIComponent(cameraId)}/calibration-rules`,
    );
  },

  async createCalibrationRule(
    cameraId: string,
    payload: CalibrationRuleCreatePayload,
  ): Promise<CalibrationRuleItem> {
    if (demoModeEnabled) {
      return {
        id: `cal-demo-${Math.random().toString(36).slice(2, 7)}`,
        camera_id: cameraId,
        landmark: payload.landmark,
        legal_reason: payload.legal_reason,
        short_rule: payload.short_rule,
        polygon: payload.polygon,
        enabled: payload.enabled ?? true,
        created_at: new Date().toISOString(),
      };
    }
    return requestJson<CalibrationRuleItem>(
      `/api/v1/cameras/${encodeURIComponent(cameraId)}/calibration-rules`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    );
  },

  async deleteCalibrationRule(cameraId: string, ruleId: string): Promise<void> {
    if (demoModeEnabled) return;
    return requestJson<void>(
      `/api/v1/cameras/${encodeURIComponent(cameraId)}/calibration-rules/${encodeURIComponent(ruleId)}`,
      { method: 'DELETE' },
    );
  },

  async patchCameraSettings(
    cameraId: string,
    patch: Partial<CameraSettings>,
  ): Promise<CameraSettings> {
    if (demoModeEnabled) {
      const cam = demoStore.cameras.find((c) => c.id === cameraId);
      if (!cam) throw new ApiError('Камера не найдена', 404);
      cam.settings = { ...cam.settings, ...patch };
      return { ...cam.settings };
    }
    return requestJson<CameraSettings>(`/api/v1/cameras/${encodeURIComponent(cameraId)}/settings`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    });
  },

  // --- Violations & Cards ---
  async listViolations(params: ViolationsFilterParams): Promise<PaginatedResponse<ViolationJournalItem>> {
    if (demoModeEnabled) return demoStore.queryViolations(params);
    const qs = new URLSearchParams();
    if (params.plate) qs.set('plate', params.plate);
    if (params.camera_id) qs.set('camera_id', params.camera_id);
    if (params.violation_status) qs.set('violation_status', params.violation_status);
    if (params.review_status) qs.set('review_status', params.review_status);
    if (params.date_from) qs.set('date_from', params.date_from);
    if (params.date_to) qs.set('date_to', params.date_to);
    if (params.unreadable_only !== undefined) qs.set('unreadable_only', String(params.unreadable_only));
    qs.set('page', String(params.page || 1));
    qs.set('page_size', String(params.page_size || 15));
    return requestJson<PaginatedResponse<ViolationJournalItem>>(`/api/v1/violations?${qs.toString()}`);
  },

  async getViolationCard(violationId: string): Promise<ViolationCard> {
    if (demoModeEnabled) {
      const found = demoStore.violations.find((v) => v.violation_id === violationId);
      if (!found) throw new ApiError('Карточка нарушения не найдена', 404);
      return { ...found };
    }
    return requestJson<ViolationCard>(`/api/v1/violations/${encodeURIComponent(violationId)}/card`);
  },

  async reviewViolation(
    violationId: string,
    decision: 'VERIFIED' | 'REJECTED',
    correctedPlate?: string,
    comment?: string,
  ): Promise<ViolationCard> {
    if (demoModeEnabled) {
      return demoStore.reviewCard(
        violationId,
        demoStore.getDemoUserByRole(demoActiveRole),
        decision,
        correctedPlate,
        comment,
      );
    }
    return requestJson<ViolationCard>(`/api/v1/violations/${encodeURIComponent(violationId)}/review`, {
      method: 'POST',
      body: JSON.stringify({
        decision,
        corrected_plate_number: correctedPlate || null,
        comment: comment || null,
      }),
    });
  },

  /**
   * Fetch a protected image URL with Bearer/cookie credentials and return an Object URL.
   */
  async fetchProtectedImageObjectUrl(imageUrl: string): Promise<string> {
    if (imageUrl.startsWith('data:')) {
      return imageUrl;
    }
    const headers = new Headers();
    if (activeToken) headers.set('Authorization', `Bearer ${activeToken}`);
    const res = await fetch(`${API_BASE}${imageUrl}`, {
      headers,
      credentials: 'include',
    });
    if (!res.ok) {
      throw new ApiError(`Не удалось загрузить кадр (${res.status})`, res.status);
    }
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  },

  // --- Users & Notification Recipients ---
  async listUsers(): Promise<UserProfile[]> {
    if (demoModeEnabled) return [...demoStore.users];
    return requestJson<UserProfile[]>('/api/v1/users');
  },

  async createUser(payload: {
    username: string;
    full_name: string;
    password: string;
    role: UserRole;
    is_active: boolean;
  }): Promise<UserProfile> {
    if (demoModeEnabled) {
      const created: UserProfile = {
        id: `usr-demo-${Math.random().toString(36).slice(2, 7)}`,
        username: payload.username,
        full_name: payload.full_name,
        role: payload.role,
        is_active: payload.is_active,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      demoStore.users.push(created);
      return created;
    }
    return requestJson<UserProfile>('/api/v1/users', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async patchUser(
    userId: string,
    payload: { full_name?: string; role?: UserRole; is_active?: boolean; password?: string },
  ): Promise<UserProfile> {
    if (demoModeEnabled) {
      const u = demoStore.users.find((x) => x.id === userId);
      if (!u) throw new ApiError('Пользователь не найден', 404);
      Object.assign(u, payload, { updated_at: new Date().toISOString() });
      return { ...u };
    }
    return requestJson<UserProfile>(`/api/v1/users/${encodeURIComponent(userId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  async listRecipients(): Promise<NotificationRecipient[]> {
    if (demoModeEnabled) return [...demoStore.recipients];
    return requestJson<NotificationRecipient[]>('/api/v1/notification-recipients');
  },

  async createRecipient(payload: {
    name: string;
    department: string;
    channel: 'telegram' | 'email' | 'webhook';
    destination: string;
    enabled: boolean;
  }): Promise<NotificationRecipient> {
    if (demoModeEnabled) {
      const r: NotificationRecipient = {
        id: `rcp-demo-${Math.random().toString(36).slice(2, 7)}`,
        ...payload,
        created_at: new Date().toISOString(),
      };
      demoStore.recipients.push(r);
      return r;
    }
    return requestJson<NotificationRecipient>('/api/v1/notification-recipients', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async deleteRecipient(recipientId: string): Promise<void> {
    if (demoModeEnabled) {
      demoStore.recipients = demoStore.recipients.filter((r) => r.id !== recipientId);
      return;
    }
    return requestJson<void>(`/api/v1/notification-recipients/${encodeURIComponent(recipientId)}`, {
      method: 'DELETE',
    });
  },

  // --- Detailed Analytics, Excel Export & Telegram ---
  async getDetailedAnalytics(params?: {
    date_from?: string;
    date_to?: string;
    camera_id?: string;
  }): Promise<DetailedAnalytics> {
    if (demoModeEnabled) return demoStore.getDetailedAnalytics();
    const qs = new URLSearchParams();
    if (params?.date_from) qs.set('date_from', params.date_from);
    if (params?.date_to) qs.set('date_to', params.date_to);
    if (params?.camera_id) qs.set('camera_id', params.camera_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return requestJson<DetailedAnalytics>(`/api/v1/analytics/detailed${suffix}`);
  },

  async downloadPeriodReportXlsx(params?: ViolationsFilterParams): Promise<void> {
    if (demoModeEnabled) {
      throw new ApiError('Экспорт Excel (.xlsx) выполняется через реальный FastAPI backend.', 400);
    }
    const qs = new URLSearchParams();
    if (params?.plate) qs.set('plate', params.plate);
    if (params?.camera_id) qs.set('camera_id', params.camera_id);
    if (params?.violation_status) qs.set('violation_status', params.violation_status);
    if (params?.review_status) qs.set('review_status', params.review_status);
    if (params?.date_from) qs.set('date_from', params.date_from);
    if (params?.date_to) qs.set('date_to', params.date_to);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    await downloadBinaryFile(`/api/v1/export/report.xlsx${suffix}`, 'ylg_violations_report.xlsx');
  },

  async downloadViolationCardXlsx(violationId: string): Promise<void> {
    if (demoModeEnabled) {
      throw new ApiError('Экспорт карточки в Excel (.xlsx) выполняется через реальный FastAPI backend.', 400);
    }
    await downloadBinaryFile(
      `/api/v1/export/violations/${encodeURIComponent(violationId)}.xlsx`,
      `violation_${violationId}.xlsx`,
    );
  },

  async getTelegramStatus(): Promise<TelegramStatus> {
    if (demoModeEnabled) {
      return {
        bot_token_configured: false,
        send_customer_photos_enabled: false,
        active_telegram_recipients: demoStore.recipients.filter((r) => r.channel === 'telegram' && r.enabled).length,
        display_timezone: 'Asia/Almaty',
      };
    }
    return requestJson<TelegramStatus>('/api/v1/telegram/status');
  },

  async sendTelegramTest(recipientId?: string): Promise<TelegramDeliveryResult[]> {
    if (demoModeEnabled) {
      return [
        {
          recipient_id: recipientId || 'rcp-demo-1',
          destination: '@ulytau_traffic_duty',
          status: 'not_configured',
          attempts: 0,
          photo_attached: false,
          error: 'Демо-режим: реальная отправка Telegram выполняется при подключённом FastAPI и заданном YLG_TELEGRAM_BOT_TOKEN.',
        },
      ];
    }
    return requestJson<TelegramDeliveryResult[]>('/api/v1/telegram/test', {
      method: 'POST',
      body: JSON.stringify({
        recipient_id: recipientId || null,
        include_sample_photo: true,
      }),
    });
  },

  async probeRtsp(payload: RtspProbePayload): Promise<RtspProbeResult> {
    if (demoModeEnabled) {
      const target = payload.camera_id
        ? demoStore.cameras.find((c) => c.id === payload.camera_id)?.name || payload.camera_id
        : payload.url || 'rtsp://[скрыто]';
      const valid = Boolean(
        payload.camera_id ||
          (payload.url && /^rtsps?:\/\//i.test(payload.url.trim())),
      );
      if (!valid) {
        return {
          reachable: false,
          source_masked: 'rtsp://[скрыто]',
          transport: payload.transport || 'tcp',
          latency_ms: 42.0,
          width: 0,
          height: 0,
          fps: 0,
          backend: 'demo-simulator',
          snapshot_data_url: null,
          message: 'Укажите корректный RTSP-адрес, начинающийся с rtsp:// или rtsps://',
        };
      }
      return {
        reachable: true,
        source_masked: 'rtsp://[скрыто]',
        transport: payload.transport || 'tcp',
        latency_ms: 148.5,
        width: 1920,
        height: 1080,
        fps: 25.0,
        backend: 'demo-simulator',
        snapshot_data_url: makeDemoRoadSvgDataUrl(`RTSP Тест • ${target}`, '777 KBM 20', '#22C55E'),
        message: 'Демо-проверка: RTSP-поток доступен (1920×1080 @ 25 FPS). Для реальных камер запустите локальный сервер.',
      };
    }
    return requestJson<RtspProbeResult>('/api/v1/rtsp/probe', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
};

async function downloadBinaryFile(path: string, filename: string): Promise<void> {
  const headers = new Headers();
  if (activeToken) headers.set('Authorization', `Bearer ${activeToken}`);
  const res = await fetch(`${API_BASE}${path}`, {
    headers,
    credentials: 'include',
  });
  if (!res.ok) {
    throw new ApiError(`Ошибка экспорта файла (${res.status})`, res.status);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
