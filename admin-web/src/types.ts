export type Role = 'ADMIN' | 'USER';

export interface UserInfo {
  user_id: string;
  username: string;
  full_name: string;
  phone: string;
  email: string;
  role: Role;
  notify_enabled: boolean;
}

export interface SlotInfo {
  slot_id: string;
  allowed_types: string[];
  status: 'AVAILABLE' | 'RESERVED' | 'OCCUPIED' | 'WARNING' | 'OUT_OF_SERVICE';
  current_plate: string;
  sensor_status: string;
  updated_at: string;
}

export interface VehicleInfo {
  vehicle_id: string;
  plate_canonical: string;
  plate_display: string;
  owner_name: string;
  owner_user_id: string;
  owner_phone: string;
  brand: string;
  model: string;
  color: string;
  seats: number;
  vehicle_type: 'GASOLINE' | 'DIESEL' | 'ELECTRIC' | 'UNKNOWN';
  inspection_date: string;
  inspection_expiry: string;
  inspection_fee: number;
  registration_status: 'PENDING' | 'ACTIVE' | 'REJECTED' | 'NEEDS_INFO' | 'LOCKED';
  verification_note: string;
  document_note: string;
  created_at: string;
}

export interface SessionInfo {
  session_id: string;
  vehicle_id: string;
  slot_id: string;
  entry_time: string;
  exit_time: string;
  session_status: 'RESERVED' | 'ACTIVE' | 'COMPLETED' | 'CANCELLED' | 'WRONG_SLOT';
  plate_canonical: string;
  plate_display: string;
  vehicle_type: string;
  owner_name: string;
}

export interface QueueItem {
  queue_id: string;
  plate_canonical: string;
  vehicle_group: 'FUEL' | 'ELECTRIC';
  queued_at: string;
  queue_status: string;
}

export interface SafetyEvent {
  event_id: string;
  slot_id: string;
  incident_type: string;
  sensor_data: string;
  alert_level: string;
  detected_at: string;
  resolution_status: 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED';
  resolution_note?: string;
  plate_canonical: string;
}

export interface DetectionEvent {
  event_id: string;
  camera_id: string;
  track_id: number;
  raw_ocr: string;
  plate_canonical: string;
  confidence: number;
  detected_at: string;
}

export interface Esp32Status {
  connected: boolean;
  last_heartbeat_ts: number;
  gate_system_healthy: boolean;
  relay_health: Record<string, boolean>;
  ev_charger_enabled: boolean;
  buzzer_active: boolean;
  lcd_line1: string;
  lcd_line2: string;
  ip_address: string;
  wifi_connected: boolean;
  mqtt_connected: boolean;
  firmware_version: string;
  co_calibrated: boolean;
  last_telemetry: Record<string, unknown>;
}

export interface CameraStatus {
  camera_id: string;
  title: string;
  connected: boolean;
  source: string;
  last_frame_ts: number;
  error: string;
  last_detections: {
    tracks?: Array<{
      track_id: number;
      plate_canonical: string;
      plate_display: string;
      occluded: boolean;
      slot_id: string;
      confidence: number;
    }> | number[];
    decisions?: Array<Record<string, unknown>>;
    slot_states?: Record<string, unknown>;
  };
}

export interface AnalyticsData {
  today_entries: number;
  today_exits: number;
  daily_traffic: Array<{ day: string; entries: number; exits: number }>;
  hourly_traffic: Array<{ hour: string; count: number }>;
  vehicle_type_breakdown: Array<{ vehicle_type: string; count: number }>;
  avg_duration_minutes: number;
  total_safety_events: number;
  detection_total: number;
  detection_success_rate: number;
}

export interface AdminSnapshot {
  version: number;
  settings?: Record<string, number>;
  slots: SlotInfo[];
  active_sessions: SessionInfo[];
  recent_sessions: SessionInfo[];
  waiting_queue: QueueItem[];
  safety_events: SafetyEvent[];
  open_safety_count: number;
  detection_events: DetectionEvent[];
  vehicles: VehicleInfo[];
  inspection_history: Array<{
    history_id: string;
    vehicle_id: string;
    plate_display?: string;
    owner_name?: string;
    inspection_date: string;
    inspection_expiry: string;
    fee: number;
    note: string;
    created_at: string;
  }>;
  audit_logs: Array<{
    log_id: string;
    actor_username: string;
    actor_role: string;
    action: string;
    target: string;
    detail: string;
    created_at: string;
  }>;
  analytics: AnalyticsData;
  esp32: Esp32Status;
  cameras: Record<string, CameraStatus>;
  db_healthy: boolean;
}
