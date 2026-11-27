const RAW_BASE = import.meta.env.VITE_API_BASE || '/api';
const BASE = RAW_BASE.replace(/\/+$/, '') || '/api';

/** Cloud = API remota con token por usuario; local = token por proceso. */
export const CLOUD_MODE = import.meta.env.VITE_MODE === 'cloud';

const LOCAL_TOKEN_KEY = 'pdfbs_token';
const CLOUD_TOKEN_KEY = 'pdfbs_cloud_token';
const tokenKey = () => (CLOUD_MODE ? CLOUD_TOKEN_KEY : LOCAL_TOKEN_KEY);

function tokenStorage(): Storage | null {
  if (typeof window === 'undefined') return null;
  try {
    return CLOUD_MODE ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

export class ApiClientError extends Error {
  code: string;
  hint: string | null;

  constructor(message: string, code = 'API_ERROR', hint: string | null = null) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.hint = hint;
  }
}

/** El token llega en `#token=…`, se guarda y se limpia de la URL. */
export function readToken(): string | null {
  if (typeof window === 'undefined') return null;
  const hash = window.location.hash;
  if (hash.startsWith('#token=')) {
    const token = decodeURIComponent(hash.slice('#token='.length));
    try {
      tokenStorage()?.setItem(tokenKey(), token);
    } catch {
      /* storage bloqueado; el token queda en memoria */
    }
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
    return token;
  }
  try {
    return tokenStorage()?.getItem(tokenKey()) ?? null;
  } catch {
    return null;
  }
}

let memoryToken = readToken();
let claimInFlight: Promise<void> | null = null;

export function getToken(): string | null {
  return memoryToken;
}

export function setToken(token: string | null): void {
  memoryToken = token;
  try {
    const store = tokenStorage();
    if (!store) return;
    if (token) store.setItem(tokenKey(), token);
    else store.removeItem(tokenKey());
  } catch {
    /* noop */
  }
}

/** En cloud, reclama un par sesión/token anónimo la primera vez. */
export async function ensureCloudToken(force = false): Promise<void> {
  if (!CLOUD_MODE || (memoryToken && !force)) return;
  if (!claimInFlight) {
    claimInFlight = (async () => {
      const res = await fetch(`${BASE}/auth/claim`, { method: 'POST' });
      if (!res.ok) throw await parseError(res);
      const data = (await res.json()) as { token?: string };
      if (!data.token) throw new ApiClientError('El servidor no devolvió un token.', 'TOKEN_MISSING');
      setToken(data.token);
    })().finally(() => {
      claimInFlight = null;
    });
  }
  await claimInFlight;
}

export function authHeaders(extra?: HeadersInit): Headers {
  const headers = new Headers(extra);
  if (memoryToken) headers.set('X-PDFBS-Token', memoryToken);
  return headers;
}

export async function parseError(res: Response): Promise<ApiClientError> {
  const text = await res.text();
  try {
    const payload = JSON.parse(text) as { detail?: { code?: string; message?: string; hint?: string | null } };
    const detail = payload.detail;
    if (detail && typeof detail === 'object') {
      return new ApiClientError(detail.message || res.statusText, detail.code, detail.hint ?? null);
    }
  } catch {
    /* respuesta no JSON */
  }
  return new ApiClientError(text || res.statusText, `HTTP_${res.status}`);
}

async function rawRequest(path: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(BASE + path, {
    ...init,
    headers: authHeaders(init?.headers),
  });
  if (!res.ok) throw await parseError(res);
  return res;
}

export async function request<T>(path: string, init?: RequestInit, retry = true): Promise<T> {
  if (CLOUD_MODE) await ensureCloudToken();
  try {
    const res = await rawRequest(path, init);
    return (await res.json()) as T;
  } catch (error) {
    const retryable =
      CLOUD_MODE &&
      retry &&
      error instanceof ApiClientError &&
      error.code === 'TOKEN_REQUIRED';
    if (!retryable) throw error;
    setToken(null);
    await ensureCloudToken(true);
    return request<T>(path, init, false);
  }
}

export async function requestBinary(path: string, init?: RequestInit): Promise<Blob> {
  if (CLOUD_MODE) await ensureCloudToken();
  const res = await rawRequest(path, init);
  return res.blob();
}

/** URL para <img>: el token va por query porque el navegador no envía headers. */
export function previewUrl(path: string): string {
  const token = getToken();
  if (!token) return BASE + path;
  const separator = path.includes('?') ? '&' : '?';
  return `${BASE}${path}${separator}token=${encodeURIComponent(token)}`;
}

export interface EventStream {
  close(): void;
}

/** SSE con headers en cloud; EventSource en local. */
export function openEventStream(
  path: string,
  handlers: {
    onmessage?: (event: MessageEvent<string>) => void;
    onerror?: (event: Event) => void;
  },
): EventStream {
  if (!CLOUD_MODE) {
    const source = new EventSource(BASE + path);
    if (handlers.onmessage) source.onmessage = handlers.onmessage;
    if (handlers.onerror) source.onerror = handlers.onerror;
    return source;
  }

  const controller = new AbortController();
  void (async () => {
    try {
      await ensureCloudToken();
      const res = await fetch(BASE + path, {
        headers: authHeaders(),
        signal: controller.signal,
      });
      if (!res.ok) throw await parseError(res);
      if (!res.body) throw new ApiClientError('El servidor no inició el flujo de eventos.');
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split('\n\n');
        buffer = frames.pop() ?? '';
        for (const frame of frames) {
          const line = frame.split('\n').find((item) => item.startsWith('data:'));
          if (line) handlers.onmessage?.({ data: line.slice(5).trimStart() } as MessageEvent<string>);
        }
      }
    } catch (error) {
      if (!controller.signal.aborted) handlers.onerror?.(error as Event);
    }
  })();
  return { close: () => controller.abort() };
}

export function apiBase(): string {
  return BASE;
}
