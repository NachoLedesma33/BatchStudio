import { fireEvent, render, screen } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import AppShell from './AppShell';

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count }: { count: number }) => ({
    getTotalSize: () => count * 64,
    getVirtualItems: () =>
      Array.from({ length: count }, (_, index) => ({ index, start: index * 64, size: 64, key: index })),
    scrollToIndex: vi.fn(),
  }),
}));

vi.mock('@/lib/api/agent', () => ({
  agentApi: {
    tools: vi.fn().mockResolvedValue({ tools: [], scopes: [] }),
    execute: vi.fn().mockResolvedValue({ status: 'ok', data: {}, error: '', approval_token: '', audit_seq: 0 }),
    audit: vi.fn().mockResolvedValue({ events: [] }),
    cancel: vi.fn().mockResolvedValue({ cancelled: 0 }),
  },
}));

const server = setupServer(
  http.get('*/api/documents', () => HttpResponse.json({ documents: [] })),
  http.post('*/api/sessions/autorestore', () => HttpResponse.json({ restored: false, documents: [] })),
  http.post('*/api/sessions/autosave', () => HttpResponse.json({ path: '/tmp/autosave.json' })),
);

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('AppShell', () => {
  it('conserva los textos y la estructura de la unión', async () => {
    render(<AppShell />);

    expect(screen.getByRole('heading', { name: 'Unir documentos PDF' })).toBeInTheDocument();
    expect(await screen.findByText('Arrastrá tus PDF aquí')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Agregar PDF' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Atajos de teclado' })).toBeInTheDocument();
    expect(screen.getByText('archivos')).toBeInTheDocument();
    expect(screen.getByText('páginas')).toBeInTheDocument();
  });

  it('muestra documentos y permite excluirlos del lote', async () => {
    server.use(
      http.get('*/api/documents', () =>
        HttpResponse.json({
          documents: [
            {
              id: 'doc-1',
              path: 'C:/docs/a.pdf',
              name: 'a.pdf',
              size_bytes: 2048,
              page_count: 3,
              sha256: 'hash',
              status: 'ready',
              error_message: null,
              included: true,
              order_index: 0,
              metadata: {},
            },
          ],
        }),
      ),
    );

    render(<AppShell />);

    expect(await screen.findByText('a.pdf')).toBeInTheDocument();
    expect(screen.getByText('3 págs')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Excluir del lote' })).toBeInTheDocument();
  });

  it('mantiene el layout responsive y el panel del asistente scrolleable', async () => {
    const { container } = render(<AppShell />);
    fireEvent.click(screen.getByRole('button', { name: 'Asistente' }));

    expect(container.firstChild).toHaveClass('min-h-screen', 'md:h-screen');
    const wrapper = screen.getByTestId('agent-panel').parentElement as HTMLElement;
    expect(wrapper.className).toContain('overflow-y-auto');
    expect(screen.queryByText('Plantilla de nombre')).not.toBeInTheDocument();
  });
});
