const TOKEN_KEY = 'ck_user_token';

export function getUserToken(): string {
  return sessionStorage.getItem(TOKEN_KEY) || '';
}

export function setUserToken(token: string) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export async function userApi<T = Record<string, unknown>>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getUserToken();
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

export function userRealtimeUrl(): string {
  return `/api/realtime/stream?token=${encodeURIComponent(getUserToken())}`;
}
