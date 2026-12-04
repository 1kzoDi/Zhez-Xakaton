export type UserRole = 'ADMIN' | 'OPERATOR' | 'INSPECTOR';

export type SourceKind = 'rtsp' | 'mp4' | 'webcam';

export type AnchorMethod = 'bottom_center' | 'center' | 'bottom_footprint_majority';

export type ViolationStatus = 'DETECTED' | 'RESOLVED' | 'CONFIRMED';

export type EvidenceReviewStatus =
  | 'NOT_APPLICABLE'
  | 'PENDING_REVIEW'
  | 'NEEDS_MANUAL_REVIEW'
  | 'VERIFIED'
  | 'REJECTED';

export type NotificationChannel = 'telegram' | 'email' | 'webhook';

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface UserProfile {
  id: string;
  username: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface AuthSessionResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user: UserProfile;
}

export interface NormalizedPoint {
  x: number;
  y: number;
}

export interface ZoneItem {
  id: string;
  camera_id: string;
  name: string;
  polygon: NormalizedPoint[];
  enabled: boolean;
  zone_type: string;
}

export interface ZoneCreateUpdatePayload {
  id?: string;
  name: string;
  polygon: NormalizedPoint[];
  enabled: boolean;
  zone_type: string;
}

export interface CameraSettings {
  detection_stationary_seconds: number;
  confirmation_grace_seconds: number;
  zone_anchor_method: AnchorMethod;
  smoothing_window_size: number;
  stationary_max_displacement_norm: number;
  stationary_min_samples: number;
  exit_confirmation_frames: number;
  max_missing_track_seconds: number;
  yellow_line_violation_seconds?: number;
}

export interface CameraItem {
  id: string;
  name: string;
  display_source: string;
  has_credentials: boolean;
  source_kind: SourceKind;
  enabled: boolean;
  stream_url: string;
  zones: ZoneItem[];
  settings: CameraSettings;
  created_at: string;
  updated_at: string;
}

export interface CameraCreatePayload {
  id: string;
  name: string;
  source: string;
  rtsp_username?: string;
  rtsp_password?: string;
  source_kind: SourceKind;
  enabled: boolean;
  start_stream?: boolean;
}

export interface CalibrationRuleItem {
  id: string;
  camera_id: string;
  landmark: string;
  legal_reason: string;
  short_rule: string;
  polygon: NormalizedPoint[];
  enabled: boolean;
  created_by?: string | null;
  created_at: string;
}

export interface CalibrationRuleCreatePayload {
  landmark: string;
  legal_reason: string;
  short_rule: string;
  polygon: NormalizedPoint[];
  enabled?: boolean;
}

export interface LiveVehicleTelemetry {
  track_id: number;
  class_name: string;
  confidence: number;
  bbox: [number, number, number, number];
  plate_number: string | null;
  zone_id: string | null;
  dwell_seconds: number | null;
  stage: string | null;
  parking_state?: 'moving' | 'yielding' | 'stopping' | 'parking' | null;
  pdd_is_violation?: boolean;
  pdd_violation_type?: string | null;
  pdd_rule?: string | null;
  koap_article?: string | null;
  pdd_description?: string | null;
  pdd_auto_detected?: boolean;
  legal_status_note?: string | null;
  suppressed_by_rule_id?: string | null;
}

export interface CameraTelemetry {
  camera_id: string;
  stream_online: boolean;
  status: string;
  capture_fps: number;
  processing_fps: number;
  total_latency_ms: number;
  width: number;
  height: number;
  reconnect_count: number;
  device_active: string;
  last_error: string | null;
  vehicles: LiveVehicleTelemetry[];
}

export interface EvidenceItem {
  evidence_id: string;
  violation_id: string;
  stage: 'detected' | 'confirmed';
  captured_at_utc: string;
  timeline_seconds: number;
  bbox: [number, number, number, number];
  anchor_norm: NormalizedPoint;
  image_url: string;
}

export interface ViolationJournalItem {
  id: string;
  camera_id: string;
  camera_name: string;
  zone_id: string;
  zone_name: string;
  track_id: number;
  vehicle_class: string;
  violation_status: ViolationStatus;
  review_status: EvidenceReviewStatus;
  plate_number: string | null;
  plate_confidence: number | null;
  raw_ocr_text: string | null;
  is_plate_readable: boolean;
  appeared_at_utc: string;
  detected_at_utc: string;
  confirmed_at_utc: string | null;
  resolved_at_utc: string | null;
  departed_at_utc: string | null;
  dwell_duration_seconds: number;
  stationary_duration_seconds: number;
  unconfirmed_reason: string | null;
  reviewed_by_username: string | null;
  reviewed_at_utc: string | null;
  review_comment: string | null;
  evidence_count: number;
}

export interface ViolationCard {
  violation_id: string;
  camera_id: string;
  camera_name: string;
  zone_id: string;
  zone_name: string;
  track_id: number;
  vehicle_class: string;
  violation_status: ViolationStatus;
  review_status: EvidenceReviewStatus;
  plate_number: string | null;
  plate_confidence: number | null;
  raw_ocr_text: string | null;
  is_plate_readable: boolean;
  appeared_at_utc: string;
  detected_at_utc: string;
  confirmed_at_utc: string | null;
  departed_at_utc: string | null;
  dwell_duration_seconds: number;
  detected_evidence: EvidenceItem | null;
  confirmed_evidence: EvidenceItem | null;
  reviewed_by_user_id: string | null;
  reviewed_by_username: string | null;
  reviewed_at_utc: string | null;
  review_comment: string | null;
}

export interface AnalyticsBucket {
  date: string;
  total: number;
  detected: number;
  resolved: number;
  confirmed: number;
}

export interface AnalyticsSummary {
  total_violations: number;
  by_violation_status: Record<string, number>;
  by_review_status: Record<string, number>;
  by_camera: Record<string, number>;
  unreadable_plate_count: number;
  average_dwell_seconds: number;
  daily_series: AnalyticsBucket[];
}

export interface AlertItem {
  id: string;
  violation_id: string;
  camera_id: string;
  camera_name: string;
  zone_id: string;
  zone_name: string;
  plate_number: string | null;
  review_status: EvidenceReviewStatus;
  acknowledged: boolean;
  acknowledged_by: string | null;
  acknowledged_at_utc: string | null;
  created_at_utc: string;
  pdd_rule?: string | null;
  koap_article?: string | null;
  description?: string | null;
  dwell_seconds?: number | null;
  photo_url?: string | null;
  has_violation_card?: boolean;
}

export interface NotificationRecipient {
  id: string;
  name: string;
  department: string;
  channel: NotificationChannel;
  destination: string;
  enabled: boolean;
  created_at: string;
}

export interface ViolationsFilterParams {
  plate?: string;
  camera_id?: string;
  violation_status?: ViolationStatus | '';
  review_status?: EvidenceReviewStatus | '';
  date_from?: string;
  date_to?: string;
  unreadable_only?: boolean;
  page?: number;
  page_size?: number;
}

export interface PeriodCounts {
  total: number;
  detected: number;
  resolved: number;
  confirmed: number;
}

export interface CameraBreakdownItem {
  camera_id: string;
  camera_name: string;
  total: number;
  detected: number;
  resolved: number;
  confirmed: number;
}

export interface HourlyBreakdownItem {
  hour: number;
  count: number;
}

export interface DayPartBreakdownItem {
  key: string;
  label: string;
  count: number;
}

export interface RepeatOffenderItem {
  plate_number: string;
  plate_compact: string;
  total_incidents: number;
  confirmed_count: number;
  resolved_count: number;
  cameras: string[];
  last_seen_local: string;
}

export interface DetailedAnalytics {
  timezone: string;
  generated_at_local: string;
  day: PeriodCounts;
  week: PeriodCounts;
  month: PeriodCounts;
  filtered_period: PeriodCounts;
  resolution_rate_percent: number;
  unreadable_plate_count: number;
  average_dwell_seconds: number;
  by_camera: CameraBreakdownItem[];
  by_hour: HourlyBreakdownItem[];
  by_day_part: DayPartBreakdownItem[];
  repeat_offenders: RepeatOffenderItem[];
  formulas: Record<string, string>;
}

export interface TelegramStatus {
  bot_token_configured: boolean;
  send_customer_photos_enabled: boolean;
  active_telegram_recipients: number;
  display_timezone: string;
}

export interface TelegramDeliveryResult {
  recipient_id: string;
  destination: string;
  status: string;
  attempts: number;
  photo_attached: boolean;
  error: string | null;
}

export interface RtspProbePayload {
  url?: string;
  rtsp_username?: string;
  rtsp_password?: string;
  camera_id?: string;
  transport?: 'tcp' | 'udp';
  timeout_seconds?: number;
}

export interface RtspProbeResult {
  reachable: boolean;
  source_masked: string;
  transport: string;
  latency_ms: number;
  width: number;
  height: number;
  fps: number;
  backend: string;
  snapshot_data_url: string | null;
  message: string;
}
