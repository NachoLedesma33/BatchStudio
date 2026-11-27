import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiClientError, readToken, request, setToken } from './client';

beforeEach(() => {
  setToken(null);
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.history.replaceState(null, '', '/');
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('readToken', () => {
  it('lee el token del fragmento, lo guarda y limpia la URL', () => {
    window.location.hash = '#token=abc123';
    expect(readToken()).toBe('abc123');
    expect(window.sessionStorage.getItem('pdfbs_token')).toBe('abc123');
    expect(window.location.hash).toBe('');
  });

  it('reutiliza el token guardado en sessionStorage', () => {
    window.sessionStorage.setItem('pdfbs_token', 'guardado');
    expect(readToken()).toBe('guardado');
  });
});

describe('request', () => {
  it('agrega el token local a cada llamada', async () => {
    setToken('tok');
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const result = await request<{ status: string }>('/health');
    expect(result.status).toBe('ok');

    const call = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(call[0]).toBe('/api/health');
    const headers = new Headers(call[1].headers);
    expect(headers.get('X-PDFBS-Token')).toBe('tok');
  });

  it('convierte el envelope de error en ApiClientError', async () => {
    vi.stubGlobal('fetch', vi.fn(async () =>
      new Response(
        JSON.stringify({
          detail: {
            code: 'NO_DOCUMENTS',
            message: 'No hay documentos incluidos en el lote.',
            hint: 'Agregá al menos un PDF.',
          },
        }),
        { status: 400, headers: { 'Content-Type': 'application/json' } },
      ),
    ));

    await expect(request('/merge-jobs')).rejects.toMatchObject({
      name: 'ApiClientError',
      code: 'NO_DOCUMENTS',
      message: 'No hay documentos incluidos en el lote.',
      hint: 'Agregá al menos un PDF.',
    });
    await expect(request('/merge-jobs')).rejects.toBeInstanceOf(ApiClientError);
  });

  it('usa un código HTTP cuando la respuesta no es JSON', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('caído', { status: 503 })));
    await expect(request('/documents')).rejects.toMatchObject({
      code: 'HTTP_503',
      message: 'caído',
    });
  });
});

describe('cloud', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.stubEnv('VITE_MODE', 'cloud');
    vi.stubEnv('VITE_API_BASE', 'https://api.example/api/');
  });

  it('reclama token una vez y usa la base remota', async () => {
    const client = await import('./client');
    const fetchMock = vi.fn(async (url: string | URL | Request) => {
      const target = String(url);
      if (target.endsWith('/auth/claim')) {
        return new Response(JSON.stringify({ token: 'cloud-token' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    vi.stubGlobal('fetch', fetchMock);

    await client.request<{ status: string }>('/health');
    await client.request<{ status: string }>('/health');

    expect(fetchMock).toHaveBeenCalledTimes(3);
    const first = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(first[0]).toBe('https://api.example/api/auth/claim');
    const second = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(second[0]).toBe('https://api.example/api/health');
    expect(new Headers(second[1].headers).get('X-PDFBS-Token')).toBe('cloud-token');
    expect(window.localStorage.getItem('pdfbs_cloud_token')).toBe('cloud-token');
  });

  it('agrega el token a las URLs de preview', async () => {
    const client = await import('./client');
    client.setToken('tok-cloud');
    expect(client.previewUrl('/documents/abc/preview/1')).toBe(
      'https://api.example/api/documents/abc/preview/1?token=tok-cloud',
    );
  });
});
