import type {
  AlertItem,
  AnalyticsSummary,
  CameraCreatePayload,
  CameraItem,
  CameraSettings,
  CameraTelemetry,
  DetailedAnalytics,
  EvidenceReviewStatus,
  NotificationRecipient,
  PaginatedResponse,
  UserProfile,
  UserRole,
  ViolationCard,
  ViolationJournalItem,
  ViolationsFilterParams,
  ZoneCreateUpdatePayload,
  ZoneItem,
} from '../types/api';

/**
 * Generates a clean SVG data URI simulating an evidence or road camera frame
 * STRICTLY for the explicitly labeled Demo Mode.
 */
export function makeDemoRoadSvgDataUrl(label: string, plate: string, stageColor: string): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540" width="960" height="540">
    <rect width="960" height="540" fill="#14181F"/>
    <polygon points="0,540 280,170 680,170 960,540" fill="#1F2530"/>
    <line x1="210" y1="540" x2="365" y2="170" stroke="#FACC15" stroke-width="7"/>
    <line x1="750" y1="540" x2="595" y2="170" stroke="#FACC15" stroke-width="7"/>
    <line x1="480" y1="540" x2="480" y2="170" stroke="#64748B" stroke-width="3" stroke-dasharray="22,18"/>
    <rect x="0" y="0" width="960" height="40" fill="#0B0D10" opacity="0.88"/>
    <text x="18" y="25" fill="#FACC15" font-family="monospace" font-size="14" font-weight="bold">[DEMO MODE] ${label}</text>
    <rect x="560" y="275" width="210" height="125" rx="6" fill="#2A3342" stroke="${stageColor}" stroke-width="3"/>
    <rect x="588" y="292" width="154" height="46" rx="4" fill="#111418"/>
    <rect x="615" y="362" width="100" height="24" rx="2" fill="#F8FAFC"/>
    <text x="665" y="379" text-anchor="middle" fill="#0B0D10" font-family="monospace" font-size="13" font-weight="bold">${plate}</text>
  </svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

const DEFAULT_SETTINGS: CameraSettings = {
  detection_stationary_seconds: 120,
  confirmation_grace_seconds: 60,
  zone_anchor_method: 'bottom_center',
  smoothing_window_size: 5,
  stationary_max_displacement_norm: 0.015,
  stationary_min_samples: 2,
  exit_confirmation_frames: 1,
  max_missing_track_seconds: 5,
};

class DemoStore {
  users: UserProfile[] = [
    {
      id: 'usr-demo-admin',
      username: 'demo_admin',
      full_name: 'Администратор (Демо)',
      role: 'ADMIN',
      is_active: true,
      created_at: '2026-12-01T06:00:00Z',
      updated_at: '2026-12-01T06:00:00Z',
    },
    {
      id: 'usr-demo-op',
      username: 'demo_operator',
      full_name: 'Дежурный оператор ЦОУ (Демо)',
      role: 'OPERATOR',
      is_active: true,
      created_at: '2026-12-01T06:05:00Z',
      updated_at: '2026-12-01T06:05:00Z',
    },
    {
      id: 'usr-demo-ins',
      username: 'demo_inspector',
      full_name: 'Старший инспектор ДП (Демо)',
      role: 'INSPECTOR',
      is_active: true,
      created_at: '2026-12-01T06:10:00Z',
      updated_at: '2026-12-01T06:10:00Z',
    },
  ];

  cameras: CameraItem[] = [
    {
      id: 'cam-zhez-01',
      name: 'Пр. Алашахана — ул. Абая (Сектор А)',
      display_source: 'rtsp://[скрыто]',
      has_credentials: true,
      source_kind: 'rtsp',
      enabled: true,
      stream_url: '/api/v1/streams/cam-zhez-01/mjpeg',
      zones: [
        {
          id: 'zone-zhez-right',
          camera_id: 'cam-zhez-01',
          name: 'Правая жёлтая полоса',
          polygon: [
            { x: 0.56, y: 0.42 },
            { x: 0.78, y: 0.42 },
            { x: 0.88, y: 0.88 },
            { x: 0.54, y: 0.88 },
          ],
          enabled: true,
          zone_type: 'yellow_line',
        },
        {
          id: 'zone-zhez-left',
          camera_id: 'cam-zhez-01',
          name: 'Левая жёлтая полоса',
          polygon: [
            { x: 0.14, y: 0.44 },
            { x: 0.34, y: 0.44 },
            { x: 0.28, y: 0.88 },
            { x: 0.08, y: 0.88 },
          ],
          enabled: true,
          zone_type: 'yellow_line',
        },
      ],
      settings: { ...DEFAULT_SETTINGS },
      created_at: '2026-12-01T06:00:00Z',
      updated_at: '2026-12-01T08:00:00Z',
    },
    {
      id: 'cam-zhez-02',
      name: 'Бул. Гарышкерлер — Остановка ЦОН',
      display_source: 'rtsp://[скрыто]',
      has_credentials: true,
      source_kind: 'rtsp',
      enabled: true,
      stream_url: '/api/v1/streams/cam-zhez-02/mjpeg',
      zones: [
        {
          id: 'zone-tson-1',
          camera_id: 'cam-zhez-02',
          name: 'Въездной карман (жёлтая разметка)',
          polygon: [
            { x: 0.48, y: 0.48 },
            { x: 0.84, y: 0.48 },
            { x: 0.90, y: 0.90 },
            { x: 0.46, y: 0.90 },
          ],
          enabled: true,
          zone_type: 'yellow_line',
        },
      ],
      settings: { ...DEFAULT_SETTINGS },
      created_at: '2026-12-01T06:15:00Z',
      updated_at: '2026-12-01T08:10:00Z',
    },
  ];

  violations: ViolationCard[] = [
    {
      violation_id: 'viol-demo-101',
      camera_id: 'cam-zhez-01',
      camera_name: 'Пр. Алашахана — ул. Абая (Сектор А)',
      zone_id: 'zone-zhez-right',
      zone_name: 'Правая жёлтая полоса',
      track_id: 14,
      vehicle_class: 'car',
      violation_status: 'CONFIRMED',
      review_status: 'PENDING_REVIEW',
      plate_number: '777 KBM 20',
      plate_confidence: 0.94,
      raw_ocr_text: 'KZ 777 KBM 20',
      is_plate_readable: true,
      appeared_at_utc: '2026-12-01T16:10:00Z',
      detected_at_utc: '2026-12-01T16:12:00Z',
      confirmed_at_utc: '2026-12-01T16:13:00Z',
      departed_at_utc: '2026-12-01T16:15:20Z',
      dwell_duration_seconds: 320,
      detected_evidence: {
        evidence_id: 'ev-demo-101-a',
        violation_id: 'viol-demo-101',
        stage: 'detected',
        captured_at_utc: '2026-12-01T16:12:00Z',
        timeline_seconds: 120,
        bbox: [560, 275, 770, 400],
        anchor_norm: { x: 0.69, y: 0.74 },
        image_url: makeDemoRoadSvgDataUrl('КАДР №1 — ОБНАРУЖЕНИЕ (120с)', '777 KBM 20', '#FACC15'),
      },
      confirmed_evidence: {
        evidence_id: 'ev-demo-101-b',
        violation_id: 'viol-demo-101',
        stage: 'confirmed',
        captured_at_utc: '2026-12-01T16:13:00Z',
        timeline_seconds: 180,
        bbox: [560, 275, 770, 400],
        anchor_norm: { x: 0.69, y: 0.74 },
        image_url: makeDemoRoadSvgDataUrl('КАДР №2 — ФИКСАЦИЯ (180с)', '777 KBM 20', '#EF4444'),
      },
      reviewed_by_user_id: null,
      reviewed_by_username: null,
      reviewed_at_utc: null,
      review_comment: null,
    },
    {
      violation_id: 'viol-demo-102',
      camera_id: 'cam-zhez-02',
      camera_name: 'Бул. Гарышкерлер — Остановка ЦОН',
      zone_id: 'zone-tson-1',
      zone_name: 'Въездной карман (жёлтая разметка)',
      track_id: 29,
      vehicle_class: 'truck',
      violation_status: 'CONFIRMED',
      review_status: 'NEEDS_MANUAL_REVIEW',
      plate_number: null,
      plate_confidence: 0.31,
      raw_ocr_text: '',
      is_plate_readable: false,
      appeared_at_utc: '2026-12-01T15:40:00Z',
      detected_at_utc: '2026-12-01T15:42:00Z',
      confirmed_at_utc: '2026-12-01T15:43:00Z',
      departed_at_utc: null,
      dwell_duration_seconds: 215,
      detected_evidence: {
        evidence_id: 'ev-demo-102-a',
        violation_id: 'viol-demo-102',
        stage: 'detected',
        captured_at_utc: '2026-12-01T15:42:00Z',
        timeline_seconds: 120,
        bbox: [555, 270, 775, 405],
        anchor_norm: { x: 0.69, y: 0.75 },
        image_url: makeDemoRoadSvgDataUrl('КАДР №1 — ОБНАРУЖЕНИЕ (120с)', 'НЕ ЧИТАЕТСЯ', '#FACC15'),
      },
      confirmed_evidence: {
        evidence_id: 'ev-demo-102-b',
        violation_id: 'viol-demo-102',
        stage: 'confirmed',
        captured_at_utc: '2026-12-01T15:43:00Z',
        timeline_seconds: 180,
        bbox: [555, 270, 775, 405],
        anchor_norm: { x: 0.69, y: 0.75 },
        image_url: makeDemoRoadSvgDataUrl('КАДР №2 — ФИКСАЦИЯ (180с)', '045 ZXC 20 ?', '#EF4444'),
      },
      reviewed_by_user_id: null,
      reviewed_by_username: null,
      reviewed_at_utc: null,
      review_comment: null,
    },
    {
      violation_id: 'viol-demo-103',
      camera_id: 'cam-zhez-01',
      camera_name: 'Пр. Алашахана — ул. Абая (Сектор А)',
      zone_id: 'zone-zhez-left',
      zone_name: 'Левая жёлтая полоса',
      track_id: 8,
      vehicle_class: 'car',
      violation_status: 'RESOLVED',
      review_status: 'NOT_APPLICABLE',
      plate_number: '128 AB 20',
      plate_confidence: 0.91,
      raw_ocr_text: '128 AB 20',
      is_plate_readable: true,
      appeared_at_utc: '2026-12-01T14:20:00Z',
      detected_at_utc: '2026-12-01T14:22:00Z',
      confirmed_at_utc: null,
      departed_at_utc: '2026-12-01T14:22:38Z',
      dwell_duration_seconds: 158,
      detected_evidence: {
        evidence_id: 'ev-demo-103-a',
        violation_id: 'viol-demo-103',
        stage: 'detected',
        captured_at_utc: '2026-12-01T14:22:00Z',
        timeline_seconds: 120,
        bbox: [560, 275, 770, 400],
        anchor_norm: { x: 0.22, y: 0.72 },
        image_url: makeDemoRoadSvgDataUrl('КАДР №1 — ВЫЕХАЛ ДО ИСТЕЧЕНИЯ ТАЙМЕРА', '128 AB 20', '#22C55E'),
      },
      confirmed_evidence: null,
      reviewed_by_user_id: null,
      reviewed_by_username: null,
      reviewed_at_utc: null,
      review_comment: null,
    },
    {
      violation_id: 'viol-demo-104',
      camera_id: 'cam-zhez-01',
      camera_name: 'Пр. Алашахана — ул. Абая (Сектор А)',
      zone_id: 'zone-zhez-right',
      zone_name: 'Правая жёлтая полоса',
      track_id: 41,
      vehicle_class: 'bus',
      violation_status: 'DETECTED',
      review_status: 'NOT_APPLICABLE',
      plate_number: '502 KZ 09',
      plate_confidence: 0.89,
      raw_ocr_text: '502 KZ 09',
      is_plate_readable: true,
      appeared_at_utc: '2026-12-01T16:40:00Z',
      detected_at_utc: '2026-12-01T16:42:00Z',
      confirmed_at_utc: null,
      departed_at_utc: null,
      dwell_duration_seconds: 142,
      detected_evidence: {
        evidence_id: 'ev-demo-104-a',
        violation_id: 'viol-demo-104',
        stage: 'detected',
        captured_at_utc: '2026-12-01T16:42:00Z',
        timeline_seconds: 120,
        bbox: [560, 275, 770, 400],
        anchor_norm: { x: 0.68, y: 0.74 },
        image_url: makeDemoRoadSvgDataUrl('КАДР №1 — ОЖИДАНИЕ УСТРАНЕНИЯ (+60с)', '502 KZ 09', '#FACC15'),
      },
      confirmed_evidence: null,
      reviewed_by_user_id: null,
      reviewed_by_username: null,
      reviewed_at_utc: null,
      review_comment: null,
    },
  ];

  alerts: AlertItem[] = [
    {
      id: 'alt-demo-1',
      violation_id: 'viol-demo-101',
      camera_id: 'cam-zhez-01',
      camera_name: 'Пр. Алашахана — ул. Абая (Сектор А)',
      zone_id: 'zone-zhez-right',
      zone_name: 'Правая жёлтая полоса',
      plate_number: '777 KBM 20',
      review_status: 'PENDING_REVIEW',
      acknowledged: false,
      acknowledged_by: null,
      acknowledged_at_utc: null,
      created_at_utc: '2026-12-01T16:13:00Z',
    },
    {
      id: 'alt-demo-2',
      violation_id: 'viol-demo-102',
      camera_id: 'cam-zhez-02',
      camera_name: 'Бул. Гарышкерлер — Остановка ЦОН',
      zone_id: 'zone-tson-1',
      zone_name: 'Въездной карман (жёлтая разметка)',
      plate_number: null,
      review_status: 'NEEDS_MANUAL_REVIEW',
      acknowledged: false,
      acknowledged_by: null,
      acknowledged_at_utc: null,
      created_at_utc: '2026-12-01T15:43:00Z',
    },
  ];

  recipients: NotificationRecipient[] = [
    {
      id: 'rcp-demo-1',
      name: 'Дежурная часть УП г. Жезказган',
      department: 'ЦОУ ДП области Ұлытау',
      channel: 'telegram',
      destination: '@ulytau_traffic_duty',
      enabled: true,
      created_at: '2026-12-01T06:00:00Z',
    },
  ];

  getAnalytics(): AnalyticsSummary {
    const byV: Record<string, number> = {};
    const byR: Record<string, number> = {};
    const byCam: Record<string, number> = {};
    let unread = 0;
    let dwellSum = 0;

    for (const v of this.violations) {
      byV[v.violation_status] = (byV[v.violation_status] || 0) + 1;
      byR[v.review_status] = (byR[v.review_status] || 0) + 1;
      byCam[v.camera_id] = (byCam[v.camera_id] || 0) + 1;
      if (!v.is_plate_readable) unread += 1;
      dwellSum += v.dwell_duration_seconds;
    }

    return {
      total_violations: this.violations.length,
      by_violation_status: byV,
      by_review_status: byR,
      by_camera: byCam,
      unreadable_plate_count: unread,
      average_dwell_seconds: this.violations.length ? Math.round(dwellSum / this.violations.length) : 0,
      daily_series: [
        { date: '2026-11-27', total: 5, detected: 1, resolved: 3, confirmed: 1 },
        { date: '2026-11-28', total: 7, detected: 1, resolved: 4, confirmed: 2 },
        { date: '2026-11-29', total: 4, detected: 0, resolved: 3, confirmed: 1 },
        { date: '2026-11-30', total: 6, detected: 1, resolved: 3, confirmed: 2 },
        {
          date: '2026-12-01',
          total: this.violations.length,
          detected: byV.DETECTED || 0,
          resolved: byV.RESOLVED || 0,
          confirmed: byV.CONFIRMED || 0,
        },
      ],
    };
  }

  queryViolations(params: ViolationsFilterParams): PaginatedResponse<ViolationJournalItem> {
    let list = this.violations.map((v): ViolationJournalItem => ({
      id: v.violation_id,
      camera_id: v.camera_id,
      camera_name: v.camera_name,
      zone_id: v.zone_id,
      zone_name: v.zone_name,
      track_id: v.track_id,
      vehicle_class: v.vehicle_class,
      violation_status: v.violation_status,
      review_status: v.review_status,
      plate_number: v.plate_number,
      plate_confidence: v.plate_confidence,
      raw_ocr_text: v.raw_ocr_text,
      is_plate_readable: v.is_plate_readable,
      appeared_at_utc: v.appeared_at_utc,
      detected_at_utc: v.detected_at_utc,
      confirmed_at_utc: v.confirmed_at_utc,
      resolved_at_utc: v.violation_status === 'RESOLVED' ? v.departed_at_utc : null,
      departed_at_utc: v.departed_at_utc,
      dwell_duration_seconds: v.dwell_duration_seconds,
      stationary_duration_seconds: v.dwell_duration_seconds,
      unconfirmed_reason: null,
      reviewed_by_username: v.reviewed_by_username,
      reviewed_at_utc: v.reviewed_at_utc,
      review_comment: v.review_comment,
      evidence_count: (v.detected_evidence ? 1 : 0) + (v.confirmed_evidence ? 1 : 0),
    }));

    if (params.plate) {
      const q = params.plate.replace(/\s+/g, '').toUpperCase();
      list = list.filter((i) => (i.plate_number || '').replace(/\s+/g, '').toUpperCase().includes(q));
    }
    if (params.camera_id) {
      list = list.filter((i) => i.camera_id === params.camera_id);
    }
    if (params.violation_status) {
      list = list.filter((i) => i.violation_status === params.violation_status);
    }
    if (params.review_status) {
      list = list.filter((i) => i.review_status === params.review_status);
    }
    if (params.unreadable_only) {
      list = list.filter((i) => !i.is_plate_readable);
    }

    const page = params.page || 1;
    const pageSize = params.page_size || 20;
    const start = (page - 1) * pageSize;
    return {
      items: list.slice(start, start + pageSize),
      total: list.length,
      page,
      page_size: pageSize,
      total_pages: list.length ? Math.ceil(list.length / pageSize) : 0,
    };
  }

  getTelemetry(cameraId: string): CameraTelemetry {
    return {
      camera_id: cameraId,
      stream_online: true,
      status: 'running',
      capture_fps: 25.0,
      processing_fps: 24.4,
      total_latency_ms: 19.6,
      width: 960,
      height: 540,
      reconnect_count: 0,
      device_active: 'cpu',
      last_error: null,
      vehicles: [
        {
          track_id: 14,
          class_name: 'car',
          confidence: 0.94,
          bbox: [560, 275, 770, 400],
          plate_number: '777 KBM 20',
          zone_id: 'zone-zhez-right',
          dwell_seconds: 142,
          stage: 'DETECTED',
        },
        {
          track_id: 22,
          class_name: 'car',
          confidence: 0.88,
          bbox: [350, 210, 455, 290],
          plate_number: '310 AB 20',
          zone_id: null,
          dwell_seconds: null,
          stage: null,
        },
      ],
    };
  }

  reviewCard(
    violationId: string,
    reviewer: UserProfile,
    decision: 'VERIFIED' | 'REJECTED',
    correctedPlate?: string,
    comment?: string,
  ): ViolationCard {
    const card = this.violations.find((v) => v.violation_id === violationId);
    if (!card) throw new Error('Карточка не найдена');
    const finalPlate = correctedPlate?.trim() ? correctedPlate.trim().toUpperCase() : card.plate_number;
    if (decision === 'VERIFIED' && !finalPlate) {
      throw new Error('Укажите распознанный вручную ГРНЗ перед подтверждением доказательств.');
    }
    card.review_status = decision as EvidenceReviewStatus;
    card.plate_number = finalPlate;
    card.is_plate_readable = Boolean(finalPlate);
    card.reviewed_by_user_id = reviewer.id;
    card.reviewed_by_username = reviewer.username;
    card.reviewed_at_utc = new Date().toISOString();
    card.review_comment = comment || null;
    return { ...card };
  }

  addCamera(payload: CameraCreatePayload): CameraItem {
    const cam: CameraItem = {
      id: payload.id,
      name: payload.name,
      display_source: payload.source.startsWith('rtsp') ? 'rtsp://[скрыто]' : `media://${payload.source}`,
      has_credentials: Boolean(payload.rtsp_password),
      source_kind: payload.source_kind,
      enabled: payload.enabled,
      stream_url: `/api/v1/streams/${payload.id}/mjpeg`,
      zones: [],
      settings: { ...DEFAULT_SETTINGS },
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    this.cameras.push(cam);
    return cam;
  }

  saveZone(cameraId: string, zoneId: string | null, payload: ZoneCreateUpdatePayload): ZoneItem {
    const cam = this.cameras.find((c) => c.id === cameraId);
    if (!cam) throw new Error('Камера не найдена');
    if (zoneId) {
      const idx = cam.zones.findIndex((z) => z.id === zoneId);
      if (idx >= 0) {
        cam.zones[idx] = { ...cam.zones[idx], ...payload, id: zoneId, camera_id: cameraId };
        return cam.zones[idx];
      }
    }
    const created: ZoneItem = {
      id: payload.id || `zone-demo-${Math.random().toString(36).slice(2, 8)}`,
      camera_id: cameraId,
      name: payload.name,
      polygon: payload.polygon,
      enabled: payload.enabled,
      zone_type: payload.zone_type,
    };
    cam.zones.push(created);
    return created;
  }

  deleteZone(cameraId: string, zoneId: string): void {
    const cam = this.cameras.find((c) => c.id === cameraId);
    if (cam) cam.zones = cam.zones.filter((z) => z.id !== zoneId);
  }

  getDemoUserByRole(role: UserRole): UserProfile {
    return this.users.find((u) => u.role === role) || this.users[0];
  }

  getDetailedAnalytics(): DetailedAnalytics {
    const base = this.getAnalytics();
    const res = base.by_violation_status.RESOLVED || 0;
    const cnf = base.by_violation_status.CONFIRMED || 0;
    const det = base.by_violation_status.DETECTED || 0;
    const rate = res + cnf > 0 ? Math.round((res / (res + cnf)) * 10000) / 100 : 0;

    return {
      timezone: 'Asia/Almaty',
      generated_at_local: new Date().toLocaleString('ru-RU', { timeZone: 'Asia/Almaty' }),
      day: { total: base.total_violations, detected: det, resolved: res, confirmed: cnf },
      week: { total: 22, detected: 3, resolved: 13, confirmed: 6 },
      month: { total: 64, detected: 5, resolved: 41, confirmed: 18 },
      filtered_period: { total: base.total_violations, detected: det, resolved: res, confirmed: cnf },
      resolution_rate_percent: rate,
      unreadable_plate_count: base.unreadable_plate_count,
      average_dwell_seconds: base.average_dwell_seconds,
      by_camera: this.cameras.map((c) => {
        const rows = this.violations.filter((v) => v.camera_id === c.id);
        return {
          camera_id: c.id,
          camera_name: c.name,
          total: rows.length,
          detected: rows.filter((r) => r.violation_status === 'DETECTED').length,
          resolved: rows.filter((r) => r.violation_status === 'RESOLVED').length,
          confirmed: rows.filter((r) => r.violation_status === 'CONFIRMED').length,
        };
      }),
      by_hour: Array.from({ length: 24 }, (_, h) => ({
        hour: h,
        count: h === 19 ? 1 : h === 20 ? 1 : h === 21 ? 2 : 0,
      })),
      by_day_part: [
        { key: 'night', label: 'Ночь (00:00–05:59)', count: 0 },
        { key: 'morning', label: 'Утро (06:00–11:59)', count: 0 },
        { key: 'afternoon', label: 'День (12:00–17:59)', count: 0 },
        { key: 'evening', label: 'Вечер (18:00–23:59)', count: base.total_violations },
      ],
      repeat_offenders: [
        {
          plate_number: '777 KBM 20',
          plate_compact: '777KBM20',
          total_incidents: 3,
          confirmed_count: 2,
          resolved_count: 1,
          cameras: ['Пр. Алашахана — ул. Абая (Сектор А)'],
          last_seen_local: '01.12.2026 21:12:00 (Asia/Almaty)',
        },
      ],
      formulas: {
        resolution_rate_percent: 'RESOLVED / (RESOLVED + CONFIRMED) * 100%',
        repeat_offenders: 'Группировка по нормализованному ГРНЗ (неизвестные номера исключены)',
      },
    };
  }
}

export const demoStore = new DemoStore();
