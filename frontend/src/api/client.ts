// REST client with bearer auth + one-shot refresh on 401.

const BASE = '/api';
const ACCESS_KEY = 'gantry.access';
const REFRESH_KEY = 'gantry.refresh';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export const tokens = {
  get access() {
    return localStorage.getItem(ACCESS_KEY);
  },
  get refresh() {
    return localStorage.getItem(REFRESH_KEY);
  },
  set(access: string, refresh: string) {
    localStorage.setItem(ACCESS_KEY, access);
    localStorage.setItem(REFRESH_KEY, refresh);
  },
  clear() {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

async function parseError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === 'string') return body.detail;
    if (Array.isArray(body.detail) && body.detail[0]?.msg) return body.detail[0].msg;
    return JSON.stringify(body.detail ?? body);
  } catch {
    return `请求失败 (${res.status})`;
  }
}

async function tryRefresh(): Promise<boolean> {
  const refresh = tokens.refresh;
  if (!refresh) return false;
  const res = await fetch(`${BASE}/auth/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: refresh }),
  });
  if (!res.ok) return false;
  const pair = await res.json();
  tokens.set(pair.access_token, pair.refresh_token);
  return true;
}

/** Authenticated fetch with one-shot refresh on 401; shared by api/download. */
async function request(path: string, options: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(options.headers);
  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has('Content-Type')
  ) {
    headers.set('Content-Type', 'application/json');
  }
  if (tokens.access) headers.set('Authorization', `Bearer ${tokens.access}`);

  const res = await fetch(`${BASE}${path}`, { ...options, headers });
  if (res.status === 401 && retry && (await tryRefresh())) {
    return request(path, options, false);
  }
  if (!res.ok) {
    if (res.status === 401) {
      tokens.clear();
      window.dispatchEvent(new Event('gantry:unauthorized'));
    }
    throw new ApiError(res.status, await parseError(res));
  }
  return res;
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await request(path, options);
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Authenticated blob fetch for inline previews (images, PDFs, text). */
export async function fetchBlob(path: string): Promise<Blob> {
  const res = await request(path);
  return res.blob();
}

/** Authenticated file download: fetch as blob, then save via an object URL. */
export async function download(path: string, filename: string): Promise<void> {
  const res = await request(path);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}