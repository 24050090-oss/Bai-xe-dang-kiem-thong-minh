const TOKEN_KEY = 'ck_admin_token';

export function getStoredToken(): string {
  return sessionStorage.getItem(TOKEN_KEY) || '';
}

export function setStoredToken(token: string) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export async function apiFetch<T = Record<string, unknown>>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string> | undefined),
  };
  if (options.body && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  const resp = await fetch(path, {
    ...options,
    headers,
    credentials: 'include',
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.error || data.reason || `Lỗi HTTP ${resp.status}`);
  }
  return data as T;
}

export function cameraFrameUrl(camId: string, bust: number): string {
  const tok = encodeURIComponent(getStoredToken());
  return `/api/camera/${camId}/frame.jpg?token=${tok}&t=${bust}`;
}

export function realtimeStreamUrl(): string {
  const tok = encodeURIComponent(getStoredToken());
  return `/api/realtime/stream?token=${tok}`;
}
