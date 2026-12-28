export interface UserInfo {
  user_id: string;
  username: string;
  full_name: string;
  phone: string;
  email: string;
  role: 'ADMIN' | 'USER';
  notify_enabled: boolean;
}

export interface UserVehicle {
  vehicle_id: string;
  plate_canonical: string;
  plate_display: string;
  owner_name: string;
  owner_phone: string;
  brand: string;
  model: string;
  color: string;
  seats: number;
  vehicle_type: 'GASOLINE' | 'DIESEL' | 'ELECTRIC' | 'UNKNOWN';
  inspection_date: string;
  inspection_expiry: string;
  registration_status: 'PENDING' | 'ACTIVE' | 'REJECTED' | 'NEEDS_INFO' | 'LOCKED';
  verification_note: string;
  document_note: string;
  created_at: string;
}

export interface AnonSlot {
  slot_id: string;
  allowed_types: string[];
  status: 'AVAILABLE' | 'RESERVED' | 'OCCUPIED' | 'WARNING' | 'OUT_OF_SERVICE';
  is_mine: boolean;
  my_plate: string;
  sensor_status: string;
  updated_at: string;
}

export interface UserSession {
  session_id: string;
  slot_id: string;
  entry_time: string;
  exit_time: string;
  session_status: string;
  plate_canonical: string;
  plate_display: string;
}

export interface UserQueuePosition {
  queue_id: string;
  plate_canonical: string;
  vehicle_group: 'FUEL' | 'ELECTRIC';
  position: number;
  total_in_group: number;
  queue_status: string;
  queued_at: string;
}

export interface UserNotification {
  notif_id: string;
  title: string;
  message: string;
  category: string;
  is_read: number;
  created_at: string;
}

export interface UserSnapshot {
  version: number;
  vehicles: UserVehicle[];
  slots: AnonSlot[];
  sessions: UserSession[];
  queue_positions: UserQueuePosition[];
  notifications: UserNotification[];
  unread_count: number;
}
