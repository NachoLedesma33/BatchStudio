import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { AgentPanel } from './AgentPanel';

const mocks = vi.hoisted(() => ({
  execute: vi.fn(),
  cancel: vi.fn(),
  tools: vi.fn(),
}));

vi.mock('@/lib/api/agent', () => ({
  agentApi: {
    tools: mocks.tools,
    execute: mocks.execute,
    cancel: mocks.cancel,
  },
}));

const tool = {
  name: 'documents.list',
  method: 'GET',
  endpoint: '/api/documents',
  level: 'L0',
  scope: 'agent:read',
  description: 'Lista',
};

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
  mocks.tools.mockResolvedValue({ tools: [tool], scopes: ['agent:read'] });
  mocks.execute.mockResolvedValue(okResult);
  mocks.cancel.mockResolvedValue({ cancelled: 1 });
});

describe('AgentPanel', () => {
  it('carga herramientas y ejecuta la seleccionada', async () => {
    const user = userEvent.setup();
    render(<AgentPanel announce={vi.fn()} />);

    expect(await screen.findByTestId('agent-panel')).toBeInTheDocument();
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    await user.click(screen.getByTestId('agent-send'));

    await waitFor(() => expect(mocks.execute).toHaveBeenCalledWith('documents.list', {}, undefined));
    expect(await screen.findByText(/Listo\./)).toBeInTheDocument();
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

  it('rechaza argumentos que no son un objeto JSON', async () => {
    const user = userEvent.setup();
    render(<AgentPanel announce={vi.fn()} />);
    await waitFor(() => expect(mocks.tools).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByTestId('agent-arguments'), { target: { value: '{bad' } });
    await user.click(screen.getByTestId('agent-send'));

    expect(await screen.findByText(/Argumentos inválidos/)).toBeInTheDocument();
    expect(mocks.execute).not.toHaveBeenCalled();
  });
});
