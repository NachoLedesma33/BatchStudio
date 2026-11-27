import { request } from './client';

export interface AgentTool {
  name: string;
  method: string;
  endpoint: string;
  level: 'L0' | 'L1' | 'L2';
  scope: string;
  description: string;
}

export interface AgentResult {
  status: 'ok' | 'denied' | 'approval_required' | 'error';
  tool: string;
  data: unknown;
  error: string;
  approval_token: string;
  audit_seq: number;
}

export interface AgentEvent {
  seq: number;
  at: string;
  session_id: string;
  tool: string;
  scope: string;
  allowed: boolean;
  reason: string;
  approval_required: boolean;
  arguments: string;
  outcome: string;
  error: string;
}

export const agentApi = {
  tools: () => request<{ tools: AgentTool[]; scopes: string[] }>('/agent/tools'),
  execute: (tool: string, args: Record<string, unknown>, approvalToken?: string) =>
    request<AgentResult>('/agent/execute', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tool, arguments: args, approval_token: approvalToken ?? null }),
    }),
  audit: (limit = 50) => request<{ events: AgentEvent[] }>(`/agent/audit?limit=${limit}`),
  cancel: () => request<{ cancelled: number }>('/agent/cancel', { method: 'POST' }),
};
