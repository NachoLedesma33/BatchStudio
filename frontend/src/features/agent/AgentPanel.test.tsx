import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { AgentPanel } from './AgentPanel';

const mocks = vi.hoisted(() => ({
  execute: vi.fn(),
  cancel: vi.fn(),
  tools: vi.fn(),
  rebuild: vi.fn(),
  request: vi.fn(),
}));

vi.mock('@/lib/api/client', () => ({ request: mocks.request }));

vi.mock('@/lib/api/agent', () => ({
  agentApi: {
    tools: mocks.tools,
    execute: mocks.execute,
    cancel: mocks.cancel,
  },
}));

vi.mock('@/lib/api', () => ({
  api: {
    rebuildSearchIndex: mocks.rebuild,
  },
}));

const makeTool = (name: string, scope = 'agent:read') => ({
  name,
  method: 'GET',
  endpoint: `/api/${name}`,
  level: 'L0',
  scope,
  description: name,
});

const okResult = {
  status: 'ok',
  tool: 'documents.list',
  data: { documents: [] },
  error: '',
  approval_token: '',
  audit_seq: 1,
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.tools.mockResolvedValue({
    tools: [
      makeTool('documents.list'),
      makeTool('search.query'),
      makeTool('search.status'),
      makeTool('history.list'),
      makeTool('operation.preview.merge', 'agent:plan'),
      makeTool('operation.run.merge', 'agent:run'),
    ],
    scopes: ['agent:read', 'agent:plan'],
  });
  mocks.execute.mockResolvedValue(okResult);
  mocks.cancel.mockResolvedValue({ cancelled: 1 });
  mocks.rebuild.mockResolvedValue({ indexed: 1, total: 10 });
});

describe('AgentPanel', () => {
  it('carga herramientas y ejecuta la accion guiada por defecto', async () => {
    const user = userEvent.setup();
    render(<AgentPanel announce={vi.fn()} />);

    expect(await screen.findByTestId('agent-panel')).toBeInTheDocument();
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    await user.click(screen.getByTestId('agent-send'));

    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('documents.list', {}, undefined));
    expect(await screen.findByText(/No hay PDFs en el lote/)).toBeInTheDocument();
  });

  it('explica capabilities en lenguaje de usuario sin volcar el JSON', async () => {
    const user = userEvent.setup();
    mocks.tools.mockResolvedValue({
      tools: [makeTool('capabilities.get'), makeTool('documents.list')],
      scopes: ['agent:read'],
    });
    mocks.execute.mockResolvedValue({
      ...okResult,
      tool: 'capabilities.get',
      data: {
        checked_at: '2026-11-27T21:36:02.485902+00:00',
        platform: { system: 'Windows', release: '11', python: '3.12.10' },
        pdf_engine: { name: 'PyMuPDF', available: true, version: '2.1' },
        tools: {
          tesseract: { available: false, path: null, version: null },
          libreoffice: { available: false, path: null, version: null },
          qpdf: { available: false, path: null, version: null },
          ghostscript: { available: false, path: null, version: null },
        },
      },
    });
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    expect(screen.getByTestId('agent-intent-capabilities')).toBeInTheDocument();
    await user.click(screen.getByTestId('agent-intent-capabilities'));
    await user.click(screen.getByTestId('agent-send'));

    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('capabilities.get', {}, undefined));
    expect(await screen.findByText(/Tu equipo puede unir, dividir, rotar, comprimir y extraer texto de PDFs/)).toBeInTheDocument();
    expect(await screen.findByText(/OCR \(leer texto de imágenes\)/)).toBeInTheDocument();
    expect(screen.queryByText(/Windows 11/)).not.toBeInTheDocument();
    expect(screen.queryByText(/3\.12\.10/)).not.toBeInTheDocument();
    expect(screen.queryByText(/"platform"/)).not.toBeInTheDocument();
  });

  it('compone los argumentos de busqueda y prepara el indice si falta', async () => {
    const user = userEvent.setup();
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    await user.click(screen.getByTestId('agent-intent-search'));
    fireEvent.change(screen.getByTestId('agent-field-query'), { target: { value: 'factura' } });
    await user.click(screen.getByTestId('agent-send'));

    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('search.status', {}));
    await waitFor(() => expect(mocks.rebuild).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('search.query', { query: 'factura', limit: 50 }, undefined));
    expect(await screen.findByText(/Preparé el índice/)).toBeInTheDocument();
  });

  it('explica busquedas sin coincidencias en lugar de mostrar JSON vacio', async () => {
    const user = userEvent.setup();
    mocks.execute.mockImplementation((tool: string) => Promise.resolve({
      ...okResult,
      tool,
      data: tool === 'search.status' ? { indexed: 191 } : { results: [] },
    }));
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    await user.click(screen.getByTestId('agent-intent-search'));
    fireEvent.change(screen.getByTestId('agent-field-query'), { target: { value: 'factura' } });
    await user.click(screen.getByTestId('agent-send'));

    expect(await screen.findByText(/No encontré «factura» en el lote/)).toBeInTheDocument();
    expect(mocks.rebuild).not.toHaveBeenCalled();
  });

  it('no muestra acciones sin el scope configurado', async () => {
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    expect(screen.getByTestId('agent-intent-preview-merge')).toBeInTheDocument();
    expect(screen.queryByTestId('agent-intent-run-merge')).not.toBeInTheDocument();
  });

  it('planifica una union sin exponer JSON', async () => {
    const user = userEvent.setup();
    mocks.execute.mockImplementation((tool: string) => Promise.resolve({
      ...okResult,
      tool,
      data: {
        kind: 'merge',
        summary: { total_files: 1, total_pages: 2, total_bytes_estimate: 4216 },
        items: [],
        warnings: [],
        errors: [],
      },
    }));
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    await user.click(screen.getByTestId('agent-intent-preview-merge'));
    await user.click(screen.getByTestId('agent-send'));

    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('operation.preview.merge', { kind: 'merge', params: {} }, undefined));
    expect(await screen.findByText(/Plan de unión: 1 archivo, 2 páginas, 4 KB estimados/)).toBeInTheDocument();
    expect(screen.queryByTestId('agent-arguments')).not.toBeVisible();
  });

  it('pide confirmacion y reenvia el token de aprobacion', async () => {
    const user = userEvent.setup();
    mocks.execute
      .mockResolvedValueOnce({ ...okResult, status: 'approval_required', approval_token: 'tok-1' })
      .mockResolvedValueOnce(okResult);
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    await user.click(screen.getByTestId('agent-send'));
    expect(await screen.findByTestId('agent-approval')).toBeInTheDocument();

    await user.click(screen.getByTestId('agent-approve'));
    await waitFor(() => expect(mocks.execute).toHaveBeenCalledTimes(2));
    expect(mocks.execute).toHaveBeenLastCalledWith('documents.list', {}, 'tok-1');
    expect(screen.queryByTestId('agent-approval')).not.toBeInTheDocument();
  });

  it('cancela la aprobacion pendiente sin ejecutar', async () => {
    const user = userEvent.setup();
    mocks.execute.mockResolvedValueOnce({ ...okResult, status: 'approval_required', approval_token: 'tok-2' });
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    await user.click(screen.getByTestId('agent-send'));
    const cancelButton = await screen.findByTestId('agent-cancel');
    await user.click(cancelButton);

    expect(mocks.cancel).toHaveBeenCalledTimes(1);
    expect(mocks.execute).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/Confirmación cancelada/)).toBeInTheDocument();
  });

  it('consulta el LLM local y ejecuta la propuesta solo tras confirmacion', async () => {
    const user = userEvent.setup();
    mocks.tools.mockResolvedValue({
      tools: [makeTool('documents.list')],
      scopes: ['agent:read'],
      llm: { enabled: true, mode: 'ollama-local', model: 'qwen3:4b' },
    });
    mocks.request.mockResolvedValue({
      status: 'ok',
      text: 'Propuse una acción. Revisala antes de ejecutarla.',
      tool: 'documents.list',
      arguments: {},
      approval_required: false,
    });
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    expect(screen.getByText(/LLM local · qwen3:4b/)).toBeInTheDocument();
    await user.type(screen.getByTestId('agent-prompt'), 'listá los documentos');
    await user.click(screen.getByTestId('agent-ask'));

    await waitFor(() => expect(mocks.request).toHaveBeenCalledWith(
      '/agent/ask',
      expect.objectContaining({ method: 'POST' }),
    ));
    expect(await screen.findByTestId('agent-proposal')).toBeInTheDocument();
    expect(mocks.execute).not.toHaveBeenCalled();

    await user.click(screen.getByTestId('agent-proposal-run'));
    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('documents.list', {}, undefined));
  });

  it('rechaza argumentos invalidos solo en modo avanzado', async () => {
    const user = userEvent.setup();
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    const advanced = screen.getByTestId('agent-advanced') as HTMLDetailsElement;
    advanced.open = true;
    fireEvent.change(screen.getByTestId('agent-arguments'), { target: { value: '{bad' } });
    await user.click(screen.getByTestId('agent-send'));

    expect(await screen.findByText(/Argumentos inválidos/)).toBeInTheDocument();
    expect(mocks.execute).not.toHaveBeenCalled();
  });
});
