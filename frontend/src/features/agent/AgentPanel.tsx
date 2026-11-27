import { useEffect, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { api } from '@/lib/api';
import { agentApi, type AgentTool } from '@/lib/api/agent';
import { request } from '@/lib/api/client';

interface Message {
  id: number;
  role: 'user' | 'assistant';
  text: string;
}

interface AgentLlm {
  enabled: boolean;
  mode: string;
  model: string | null;
}

interface AskProposal {
  status: 'ok';
  text: string;
  tool: string | null;
  arguments: Record<string, unknown>;
  approval_required: boolean;
}

interface PendingApproval {
  token: string;
  tool: string;
  args: Record<string, unknown>;
}

interface AgentPanelProps {
  announce: (message: string) => void;
}

type FieldValue = string | number | boolean;

interface Field {
  id: string;
  key: string;
  label: string;
  type: 'text' | 'number' | 'checkbox';
  default: FieldValue;
  placeholder?: string;
  min?: number;
  max?: number;
}

interface Intent {
  id: string;
  label: string;
  tool: string;
  scope: string;
  help: string;
  base: Record<string, unknown>;
  fields: Field[];
}

const INTENTS: Intent[] = [
  {
    id: 'list',
    label: 'Ver mis PDFs',
    tool: 'documents.list',
    scope: 'agent:read',
    help: 'Muestra los documentos del lote actual.',
    base: {},
    fields: [],
  },
  {
    id: 'capabilities',
    label: '¿Qué podés hacer?',
    tool: 'capabilities.get',
    scope: 'agent:read',
    help: 'Explica las funciones listas para usar y las que faltan, en lenguaje simple.',
    base: {},
    fields: [],
  },
  {
    id: 'search',
    label: 'Buscar texto',
    tool: 'search.query',
    scope: 'agent:read',
    help: 'Busca una palabra o frase en el texto indexado del lote.',
    base: {},
    fields: [
      { id: 'query', key: 'query', label: '¿Qué querés buscar?', type: 'text', default: '', placeholder: 'factura' },
      { id: 'limit', key: 'limit', label: 'Máximo de resultados', type: 'number', default: 50, min: 1, max: 100 },
    ],
  },
  {
    id: 'history',
    label: 'Ver historial',
    tool: 'history.list',
    scope: 'agent:read',
    help: 'Muestra las acciones recientes de esta sesión.',
    base: {},
    fields: [],
  },
  {
    id: 'preview-merge',
    label: 'Planificar unión',
    tool: 'operation.preview.merge',
    scope: 'agent:plan',
    help: 'Prepara el plan para unir los PDFs del lote. No modifica archivos.',
    base: { kind: 'merge', params: {} },
    fields: [],
  },
  {
    id: 'preview-compress',
    label: 'Planificar compresión',
    tool: 'operation.preview.compress',
    scope: 'agent:plan',
    help: 'Prepara el plan de compresión con valores seguros (100 DPI). No modifica archivos.',
    base: { kind: 'compress', params: { lossy: false, dpi: 100 } },
    fields: [],
  },
  {
    id: 'run-merge',
    label: 'Unir ahora',
    tool: 'operation.run.merge',
    scope: 'agent:run',
    help: 'Crea el trabajo de unión. Requiere el permiso “run” habilitado.',
    base: { kind: 'merge', params: {} },
    fields: [],
  },
  {
    id: 'run-compress',
    label: 'Comprimir ahora',
    tool: 'operation.run.compress',
    scope: 'agent:run',
    help: 'Crea el trabajo de compresión. Requiere el permiso “run” habilitado.',
    base: { kind: 'compress', params: { lossy: false, dpi: 100 } },
    fields: [],
  },
];

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const isScalar = (value: unknown): value is string | number | boolean =>
  ['string', 'number', 'boolean'].includes(typeof value);

const asArray = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

const asText = (value: unknown): string => (isScalar(value) ? String(value) : '');

const asNumber = (value: unknown): number =>
  typeof value === 'number' && Number.isFinite(value) ? value : 0;

const humanize = (value: string): string =>
  value.replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());

const OP_LABELS: Record<string, string> = {
  merge: 'unión',
  split: 'división',
  compress: 'compresión',
  rotate: 'rotación',
  'auto-rotate': 'rotación automática',
  crop: 'recorte',
  extract: 'extracción de páginas',
  'extract-text': 'extracción de texto',
  'extract-annotations': 'extracción de anotaciones',
  'edit-metadata': 'edición de metadatos',
  'page-numbers': 'numeración de páginas',
  'pdf-to-images': 'convertir PDF a imágenes',
  'images-to-pdf': 'convertir imágenes a PDF',
  watermark: 'marca de agua',
  unlock: 'desbloqueo',
  'to-pdfa': 'convertir a PDF/A',
  'visual-signature': 'firma visual',
};

const CAPABILITY_LABELS: Record<string, string> = {
  tesseract: 'OCR (leer texto de imágenes)',
  libreoffice: 'convertir Word/Excel a PDF',
  qpdf: 'reparación avanzada de PDF',
  ghostscript: 'compresión avanzada',
};

const TOOL_LABELS: Record<string, string> = {
  'capabilities.get': 'consulta de capacidades',
  'documents.list': 'lista de PDFs',
  'operations.list': 'lista de operaciones',
  'search.query': 'búsqueda en el lote',
  'search.status': 'estado del índice',
  'history.list': 'historial',
};

const toolLabel = (tool: string): string => {
  const prefix = 'operation.';
  if (tool.startsWith(prefix)) {
    const [action, kind = ''] = tool.slice(prefix.length).split('.');
    const label = OP_LABELS[kind] ?? humanize(kind).toLowerCase();
    return `${action === 'preview' ? 'plan de' : 'ejecución de'} ${label}`;
  }
  return TOOL_LABELS[tool] ?? humanize(tool).toLowerCase();
};

const WARNING_LABELS: Record<string, string> = {
  OUTPUT_EXISTS: 'El archivo de destino ya existe. Activá «Sobrescribir» para reemplazarlo.',
};

const formatBytes = (bytes: number): string => {
  if (bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  return bytes >= 1024 * 1024
    ? `${(bytes / (1024 * 1024)).toFixed(1)} MB`
    : `${Math.round(bytes / 1024)} KB`;
};

const formatCapabilities = (value: unknown): string => {
  const data = isRecord(value) ? value : {};
  const engine = isRecord(data.pdf_engine) ? data.pdf_engine : {};
  if (engine.available === false) {
    return 'No detecté el motor de PDF. No puedo trabajar con archivos hasta que esté disponible.';
  }
  const tools = isRecord(data.tools) ? data.tools : {};
  const unavailable = Object.entries(tools)
    .filter(([, info]) => isRecord(info) && info.available === false)
    .map(([name]) => CAPABILITY_LABELS[name] ?? humanize(name).toLowerCase());
  const ready = 'Tu equipo puede unir, dividir, rotar, comprimir y extraer texto de PDFs.';
  return unavailable.length
    ? `${ready} No están disponibles: ${unavailable.join(', ')}. Son funciones extra; no frenan las operaciones básicas.`
    : `${ready} Todas las funciones detectadas están disponibles.`;
};

const formatDocuments = (value: unknown): string => {
  const data = isRecord(value) ? value : {};
  const docs = asArray(data.documents);
  if (!docs.length) return 'No hay PDFs en el lote. Importá archivos para empezar.';
  const examples = docs.slice(0, 4).map((item) => {
    const doc = isRecord(item) ? item : {};
    const pages = asNumber(doc.page_count);
    return `${asText(doc.name) || 'PDF sin nombre'}${pages ? ` (${pages} pág.)` : ''}`;
  });
  const extra = docs.length > 4 ? ` y ${docs.length - 4} más` : '';
  const included = docs.filter((item) => isRecord(item) && item.included !== false).length;
  return `Tenés ${docs.length} PDF${docs.length === 1 ? '' : 's'} (${included} incluidos): ${examples.join(', ')}${extra}.`;
};

const formatOperations = (value: unknown): string => {
  const data = isRecord(value) ? value : {};
  const kinds = asArray(data.kinds).map((kind) => OP_LABELS[asText(kind)] ?? asText(kind)).filter(Boolean);
  return kinds.length ? `Podés ${kinds.join(', ')}.` : 'No hay operaciones disponibles.';
};

const formatSearch = (value: unknown): string => {
  const data = isRecord(value) ? value : {};
  const results = asArray(data.results);
  if (!results.length) return 'No encontré coincidencias.';
  const examples = results.slice(0, 3).map((item) => {
    const hit = isRecord(item) ? item : {};
    const name = asText(hit.document_name ?? hit.name ?? hit.filename);
    const page = asNumber(hit.page ?? hit.page_number);
    const snippet = asText(hit.snippet ?? hit.text ?? hit.content ?? hit.match).slice(0, 120);
    return `${name}${page ? ` pág. ${page}` : ''}${snippet ? `: «${snippet}»` : ''}`.trim();
  });
  const more = results.length > 3 ? ' …' : '';
  return `Encontré ${results.length} coincidencias. ${examples.join(' | ')}${more}`;
};

const formatPreview = (value: unknown): string => {
  const data = isRecord(value) ? value : {};
  const summary = isRecord(data.summary) ? data.summary : {};
  const kind = asText(data.kind) || 'operación';
  const label = OP_LABELS[kind] ?? humanize(kind).toLowerCase();
  const files = asNumber(summary.total_files);
  const pages = asNumber(summary.total_pages);
  const base = `Plan de ${label}: ${files} archivo${files === 1 ? '' : 's'}, ${pages} pág${pages === 1 ? 'ina' : 'inas'}, ${formatBytes(asNumber(summary.total_bytes_estimate))} estimados.`;
  const warnings = asArray(data.warnings).map((item) => {
    const warning = isRecord(item) ? item : {};
    const code = asText(warning.code);
    return WARNING_LABELS[code] ?? asText(warning.message);
  }).filter(Boolean);
  const errors = asArray(data.errors).map((item) => {
    const error = isRecord(item) ? item : {};
    return asText(error.message ?? error);
  }).filter(Boolean);
  const details = [warnings.length ? `Ojo: ${warnings.join(' ')}` : '', errors.length ? `Problemas: ${errors.join(' ')}` : ''].filter(Boolean).join(' ');
  return `${base}${details ? ` ${details}` : ''} No modifiqué archivos.`;
};

const formatHistory = (value: unknown): string => {
  const data = isRecord(value) ? value : {};
  const items = asArray(data.history ?? data.items ?? data);
  if (!items.length) return 'Todavía no hay acciones registradas en esta sesión.';
  const recent = items.slice(-3).map((item) => {
    const entry = isRecord(item) ? item : {};
    return asText(entry.summary ?? entry.description ?? entry.action ?? entry.tool);
  }).filter(Boolean);
  const suffix = recent.length ? ` Últimas: ${recent.join('; ')}.` : '';
  return `${items.length} acción${items.length === 1 ? '' : 'es'} registrada${items.length === 1 ? '' : 's'}.${suffix}`;
};

const formatGeneric = (value: unknown): string => {
  if (value === null || value === undefined) return 'La herramienta no devolvió datos.';
  if (isScalar(value)) return String(value);
  if (Array.isArray(value)) return `La herramienta devolvió ${value.length} elemento${value.length === 1 ? '' : 's'}.`;
  const record = value as Record<string, unknown>;
  const fields = Object.entries(record)
    .filter(([, item]) => isScalar(item))
    .slice(0, 4)
    .map(([key, item]) => `${humanize(key).toLowerCase()}: ${String(item)}`);
  return fields.length
    ? fields.join(' · ')
    : `La herramienta devolvió ${Object.keys(record).length} campos.`;
};

const formatResult = (tool: string, value: unknown): string => {
  if (tool.startsWith('operation.preview.')) return formatPreview(value);
  switch (tool) {
    case 'capabilities.get': return formatCapabilities(value);
    case 'documents.list': return formatDocuments(value);
    case 'operations.list': return formatOperations(value);
    case 'search.query': return formatSearch(value);
    case 'history.list': return formatHistory(value);
    default: return formatGeneric(value);
  }
};

const initialValues = (intent: Intent): Record<string, FieldValue> =>
  Object.fromEntries(intent.fields.map((field) => [field.id, field.default]));

function setPath(target: Record<string, unknown>, path: string, value: unknown): void {
  const parts = path.split('.');
  let cursor = target;
  for (const part of parts.slice(0, -1)) {
    const next = cursor[part];
    if (!next || typeof next !== 'object' || Array.isArray(next)) cursor[part] = {};
    cursor = cursor[part] as Record<string, unknown>;
  }
  cursor[parts[parts.length - 1]] = value;
}

function buildArgs(intent: Intent, values: Record<string, FieldValue>): Record<string, unknown> {
  const args = JSON.parse(JSON.stringify(intent.base)) as Record<string, unknown>;
  for (const field of intent.fields) {
    const raw = values[field.id] ?? field.default;
    let value: unknown = raw;
    if (field.type === 'number') {
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) {
        value = Math.min(field.max ?? Number.MAX_SAFE_INTEGER, Math.max(field.min ?? 0, parsed));
      }
    } else if (field.type === 'checkbox') {
      value = Boolean(raw);
    }
    setPath(args, field.key, value);
  }
  return args;
}

export function AgentPanel({ announce }: AgentPanelProps) {
  const [tools, setTools] = useState<AgentTool[]>([]);
  const [scopes, setScopes] = useState<string[]>([]);
  const [activeId, setActiveId] = useState('list');
  const [fieldValues, setFieldValues] = useState<Record<string, FieldValue>>(() => initialValues(INTENTS[0]));
  const [selected, setSelected] = useState('');
  const [argumentsText, setArgumentsText] = useState('{}');
  const [messages, setMessages] = useState<Message[]>([]);
  const [pending, setPending] = useState<PendingApproval | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [llm, setLlm] = useState<AgentLlm | null>(null);
  const [prompt, setPrompt] = useState('');
  const [proposal, setProposal] = useState<AskProposal | null>(null);
  const advancedRef = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    let alive = true;
    agentApi
      .tools()
      .then((response) => {
        if (!alive) return;
        const r = response as typeof response & { llm?: AgentLlm };
        const loadedTools = r.tools ?? [];
        const loadedScopes = r.scopes ?? [];
        const available = new Set(loadedTools.map((tool) => tool.name));
        const allowed = new Set(loadedScopes);
        setTools(loadedTools);
        setScopes(loadedScopes);
        setLlm(r.llm ?? { enabled: false, mode: 'off', model: null });
        setSelected((current) => current || loadedTools[0]?.name || '');
        setActiveId((current) => {
          const keep = INTENTS.find(
            (intent) => intent.id === current && available.has(intent.tool) && allowed.has(intent.scope),
          );
          const first = INTENTS.find((intent) => available.has(intent.tool) && allowed.has(intent.scope));
          return keep?.id ?? first?.id ?? '';
        });
      })
      .catch((e: Error) => { if (alive) setLoadError(e.message); });
    return () => { alive = false; };
  }, []);

  const available = new Set(tools.map((tool) => tool.name));
  const allowed = new Set(scopes);
  const visibleIntents = INTENTS.filter(
    (intent) => available.has(intent.tool) && allowed.has(intent.scope),
  );
  const activeIntent = visibleIntents.find((intent) => intent.id === activeId) ?? visibleIntents[0];

  const append = (role: Message['role'], text: string) =>
    setMessages((current) => [...current, { id: Date.now() + current.length, role, text }]);

  const run = async (
    tool: string,
    args: Record<string, unknown>,
    approvalToken?: string,
    prepareIndex = false,
  ) => {
    setBusy(true);
    try {
      if (prepareIndex) {
        const status = await agentApi.execute('search.status', {});
        const indexed = Number((status.data as { indexed?: number } | undefined)?.indexed ?? 0);
        if (indexed === 0) {
          const built = await api.rebuildSearchIndex();
          append('assistant', `Preparé el índice: ${built.indexed} documentos, ${built.total} páginas. Buscando…`);
        }
      }
      const result = await agentApi.execute(tool, args, approvalToken);
      if (result.status === 'ok') {
        const data = result.data as { results?: unknown[] } | undefined;
        if (tool === 'search.query' && data && Array.isArray(data.results) && data.results.length === 0) {
          const term = String(args.query ?? '').trim();
          append('assistant', `No encontré «${term}» en el lote. Probá otra palabra.`);
        } else {
          append('assistant', formatResult(tool, result.data));
        }
        announce(`Agente: ${toolLabel(tool)} completado.`);
      } else if (result.status === 'approval_required') {
        setPending({ token: result.approval_token, tool, args });
        append('assistant', `«${toolLabel(tool)}» necesita tu confirmación antes de ejecutarse.`);
        announce(`Agente: ${toolLabel(tool)} espera confirmación.`);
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

  const askLocal = async () => {
    const text = prompt.trim();
    if (!llm?.enabled || !text || busy || pending) return;
    append('user', text);
    setPrompt('');
    setProposal(null);
    setBusy(true);
    try {
      const answer = await request<AskProposal>('/agent/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: text }),
      });
      append('assistant', answer.text);
      const proposedTool = answer.tool;
      if (proposedTool && available.has(proposedTool)) setProposal({ ...answer, tool: proposedTool });
      else append('assistant', 'No encontré una acción válida para esa solicitud. Elegí una opción del asistente guiado.');
    } catch (e) {
      append('assistant', `No se pudo consultar el modelo local: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const executeProposal = () => {
    const tool = proposal?.tool;
    if (!tool || !proposal || busy || pending) return;
    const args = proposal.arguments;
    setProposal(null);
    append('user', `Ejecutar ${toolLabel(tool)}.`);
    void run(tool, args, undefined, tool === 'search.query');
  };

  const chooseIntent = (intent: Intent) => {
    setActiveId(intent.id);
    setFieldValues(initialValues(intent));
  };

  const sendGuided = () => {
    if (!activeIntent || busy || pending) return;
    if (activeIntent.id === 'search' && !String(fieldValues.query ?? '').trim()) {
      append('assistant', 'Escribí qué querés buscar.');
      return;
    }
    const args = buildArgs(activeIntent, fieldValues);
    const detail = activeIntent.fields
      .map((field) => `${field.label}: ${String(fieldValues[field.id] ?? field.default)}`)
      .join(' · ');
    append('user', detail ? `${activeIntent.label} · ${detail}` : activeIntent.label);
    void run(activeIntent.tool, args, undefined, activeIntent.id === 'search');
  };

  const sendAdvanced = () => {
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

  const send = () => {
    if (advancedRef.current?.open) sendAdvanced();
    else sendGuided();
  };

  const approve = () => {
    if (!pending || busy) return;
    append('user', `Confirmo ${toolLabel(pending.tool)}.`);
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
            Elegí qué querés hacer. Los datos se completan con campos, sin JSON. Las acciones sensibles piden confirmación.
          </p>
        </div>
        <span className="rounded border px-2 py-1 text-[11px] text-muted-foreground">
          {llm?.enabled ? `LLM local · ${llm.model ?? 'Ollama'}` : 'Sin LLM · modo guiado'}
        </span>
      </div>

      <div className="flex min-h-[180px] flex-1 flex-col gap-2 overflow-auto rounded border bg-card p-3" role="log" aria-label="Conversación con el asistente">
        {messages.length === 0 ? (
          <p className="text-xs text-muted-foreground">Elegí una acción, completá los campos y enviá la instrucción.</p>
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

      {llm?.enabled && (
        <form
          className="flex flex-col gap-2 rounded border bg-muted/30 p-3 sm:flex-row"
          onSubmit={(event) => { event.preventDefault(); void askLocal(); }}
        >
          <label className="flex min-w-0 flex-1 flex-col gap-1 text-[11px] text-muted-foreground">
            Pedilo con tus palabras
            <Input
              data-testid="agent-prompt"
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              placeholder="Ej.: listá los documentos del lote"
              className="text-xs"
            />
          </label>
          <Button data-testid="agent-ask" type="submit" size="sm" disabled={busy || Boolean(pending) || !prompt.trim()}>
            Preguntar
          </Button>
        </form>
      )}

      {proposal && (
        <div data-testid="agent-proposal" className="rounded border border-cyan-500 bg-cyan-50 p-3 text-xs dark:bg-cyan-500/10">
          <p className="font-semibold">Acción propuesta: {toolLabel(proposal.tool ?? '')}</p>
          <p className="mt-1 text-[11px] text-muted-foreground">Revisala antes de ejecutarla.</p>
          <div className="mt-2 flex gap-2">
            <Button data-testid="agent-proposal-run" size="sm" onClick={executeProposal} disabled={busy || Boolean(pending)}>Ejecutar propuesta</Button>
            <Button size="sm" variant="outline" onClick={() => setProposal(null)}>Descartar</Button>
          </div>
        </div>
      )}

      <div className="rounded border bg-muted/30 p-3">
        <p className="mb-2 text-xs font-semibold">¿Qué querés hacer?</p>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Acciones sugeridas">
          {visibleIntents.map((intent) => (
            <Button
              key={intent.id}
              type="button"
              data-testid={`agent-intent-${intent.id}`}
              size="sm"
              variant={activeIntent?.id === intent.id ? 'default' : 'outline'}
              onClick={() => chooseIntent(intent)}
              disabled={busy || Boolean(pending)}
            >
              {intent.label}
            </Button>
          ))}
        </div>
        {activeIntent && <p className="mt-2 text-[11px] text-muted-foreground">{activeIntent.help}</p>}
      </div>

      {activeIntent && activeIntent.fields.length > 0 && (
        <div className="flex flex-col gap-2 sm:flex-row">
          {activeIntent.fields.map((field) => (
            <label key={field.id} className="flex min-w-0 flex-1 flex-col gap-1 text-[11px] text-muted-foreground">
              {field.label}
              {field.type === 'checkbox' ? (
                <input
                  type="checkbox"
                  data-testid={`agent-field-${field.id}`}
                  checked={Boolean(fieldValues[field.id] ?? field.default)}
                  onChange={(event) => setFieldValues((current) => ({ ...current, [field.id]: event.target.checked }))}
                  className="h-4 w-4"
                />
              ) : (
                <Input
                  data-testid={`agent-field-${field.id}`}
                  type={field.type}
                  value={String(fieldValues[field.id] ?? field.default)}
                  placeholder={field.placeholder}
                  min={field.min}
                  max={field.max}
                  onChange={(event) => setFieldValues((current) => ({ ...current, [field.id]: event.target.value }))}
                  className="text-xs"
                />
              )}
            </label>
          ))}
        </div>
      )}

      <details data-testid="agent-advanced" ref={advancedRef} className="rounded border px-3 py-2">
        <summary data-testid="agent-advanced-toggle" className="cursor-pointer text-xs text-muted-foreground">
          Modo avanzado (JSON)
        </summary>
        <div className="mt-2 flex flex-col gap-2 sm:flex-row">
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
      </details>

      <div className="flex justify-end">
        <Button data-testid="agent-send" size="sm" onClick={send} disabled={busy || Boolean(pending)}>
          {busy ? 'Ejecutando…' : 'Enviar'}
        </Button>
      </div>
    </div>
  );
}
