import { useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { agentApi, type AgentTool } from '@/lib/api/agent';

interface Message {
  id: number;
  role: 'user' | 'assistant';
  text: string;
}

interface PendingApproval {
  token: string;
  tool: string;
  args: Record<string, unknown>;
}

interface AgentPanelProps {
  announce: (message: string) => void;
}

const formatData = (value: unknown): string => {
  const text = JSON.stringify(value, null, 2) ?? 'sin datos';
  return text.length > 2000 ? `${text.slice(0, 2000)}\n…[recortado]` : text;
};

export function AgentPanel({ announce }: AgentPanelProps) {
  const [tools, setTools] = useState<AgentTool[]>([]);
  const [selected, setSelected] = useState('');
  const [argumentsText, setArgumentsText] = useState('{}');
  const [messages, setMessages] = useState<Message[]>([]);
  const [pending, setPending] = useState<PendingApproval | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState('');

  useEffect(() => {
    let alive = true;
    agentApi
      .tools()
      .then((r) => {
        if (!alive) return;
        setTools(r.tools);
        setSelected((current) => current || r.tools[0]?.name || '');
      })
      .catch((e: Error) => { if (alive) setLoadError(e.message); });
    return () => { alive = false; };
  }, []);

  const append = (role: Message['role'], text: string) =>
    setMessages((current) => [...current, { id: Date.now() + current.length, role, text }]);

  const run = async (tool: string, args: Record<string, unknown>, approvalToken?: string) => {
    setBusy(true);
    try {
      const result = await agentApi.execute(tool, args, approvalToken);
      if (result.status === 'ok') {
        append('assistant', `Listo. ${formatData(result.data)}`);
        announce(`Agente: ${tool} completado.`);
      } else if (result.status === 'approval_required') {
        setPending({ token: result.approval_token, tool, args });
        append('assistant', `«${tool}» necesita tu confirmación antes de ejecutarse.`);
        announce(`Agente: ${tool} espera confirmación.`);
      } else if (result.status === 'denied') {
        append('assistant', `Bloqueado: ${result.error || 'sin permiso'}.`);
        announce(`Agente: operación bloqueada.`);
      } else {
        append('assistant', `No se pudo ejecutar: ${result.error || 'error desconocido'}.`);
        announce(`Agente: error al ejecutar.`);
      }
    } catch (e) {
      append('assistant', `Error de conexión: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const send = () => {
    if (!selected || busy || pending) return;
    let args: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(argumentsText || '{}');
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('debe ser un objeto JSON');
      args = parsed as Record<string, unknown>;
    } catch (e) {
      append('assistant', `Argumentos inválidos: ${(e as Error).message}`);
      return;
    }
    append('user', `${selected} ${argumentsText}`);
    void run(selected, args);
  };

  const approve = () => {
    if (!pending || busy) return;
    append('user', `Confirmo ${pending.tool}.`);
    void run(pending.tool, pending.args, pending.token);
    setPending(null);
  };

  const cancel = () => {
    if (!pending) return;
    void agentApi.cancel().catch(() => {});
    setPending(null);
    append('assistant', 'Confirmación cancelada. No se ejecutó ninguna acción.');
    announce('Agente: confirmación cancelada.');
  };

  return (
    <div data-testid="agent-panel" className="flex min-h-0 flex-1 flex-col gap-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">Asistente de lotes</h2>
          <p className="text-xs text-muted-foreground">
            Ejecuta herramientas de la API con los permisos de tu sesión. Las acciones sensibles piden confirmación.
          </p>
        </div>
        <span className="rounded border px-2 py-1 text-[11px] text-muted-foreground">Sin LLM · modo seguro</span>
      </div>

      <div className="flex min-h-[180px] flex-1 flex-col gap-2 overflow-auto rounded border bg-card p-3" role="log" aria-label="Conversación con el asistente">
        {messages.length === 0 ? (
          <p className="text-xs text-muted-foreground">Elegí una herramienta, escribí los argumentos y enviá la instrucción.</p>
        ) : messages.map((message) => (
          <div key={message.id} data-testid="agent-message" className={`text-xs whitespace-pre-wrap ${message.role === 'user' ? 'text-primary' : 'text-foreground'}`}>
            <span className="font-semibold">{message.role === 'user' ? 'Vos' : 'Asistente'}: </span>
            {message.text}
          </div>
        ))}
      </div>

      {loadError && <p className="text-xs text-red-600">No se pudieron cargar las herramientas: {loadError}</p>}

      {pending && (
        <div data-testid="agent-approval" className="rounded border border-amber-400 bg-amber-50 p-3 text-xs text-amber-900 dark:bg-amber-500/10 dark:text-amber-200">
          <p className="mb-2 font-semibold">Confirmación requerida</p>
          <div className="flex gap-2">
            <Button data-testid="agent-approve" size="sm" onClick={approve} disabled={busy}>Confirmar</Button>
            <Button data-testid="agent-cancel" size="sm" variant="outline" onClick={cancel} disabled={busy}>Cancelar</Button>
          </div>
        </div>
      )}

      <div className="flex flex-col gap-2 sm:flex-row">
        <label className="flex min-w-0 flex-1 flex-col gap-1 text-[11px] text-muted-foreground">
          Herramienta
          <Select value={selected} onValueChange={setSelected}>
            <SelectTrigger data-testid="agent-tool" size="sm" className="w-full text-xs"><SelectValue placeholder="Elegí una herramienta" /></SelectTrigger>
            <SelectContent>
              {tools.map((tool) => (
                <SelectItem key={tool.name} value={tool.name}>{tool.name} · {tool.level}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </label>
        <label className="flex min-w-0 flex-[2] flex-col gap-1 text-[11px] text-muted-foreground">
          Argumentos (JSON)
          <textarea
            data-testid="agent-arguments"
            value={argumentsText}
            onChange={(event) => setArgumentsText(event.target.value)}
            rows={3}
            spellCheck={false}
            className="w-full resize-y rounded-md border bg-background px-2 py-1.5 font-mono text-xs"
          />
        </label>
      </div>
      <div className="flex justify-end">
        <Button data-testid="agent-send" size="sm" onClick={send} disabled={busy || !selected || Boolean(pending)}>
          {busy ? 'Ejecutando…' : 'Enviar'}
        </Button>
      </div>
    </div>
  );
}
