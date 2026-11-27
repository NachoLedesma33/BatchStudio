# Seguridad del agente — BatchStudio

Estado: implementado en local con gates verdes; sin LLM conectado. El asistente ejecuta herramientas declaradas, no navega, no abre shell y no genera código.

## Modelo de confianza

- El agente es un orquestador de function-calling sobre la API v2 existente.
- Toda herramienta se resuelve desde `AgentToolRegistry`; lo que no está en la allowlist no existe para el agente.
- El despacho reutiliza la API interna con el token de la petición original. No hay cliente HTTP arbitrario ni credenciales propias.
- En cloud, `get_session_id` sigue resolviendo la sesión por owner; el agente no puede elegir otra sesión.

## Capas (en orden)

1. **Registry** (`backend/app/agent/registry.py`): herramientas estáticas + `operation.preview.<kind>` / `operation.run.<kind>` derivadas de `services.registry.kinds()`. Nombres inválidos se descartan.
2. **Policy** (`backend/app/agent/policy.py`): scopes `agent:read`, `agent:plan`, `agent:run`, `agent:write`. Default = `read+plan`. Sin scope → denegado. Operaciones L2 siempre requieren aprobación. Argumentos mal formados (`NaN`, `inf`, no-mapping) → denegado.
3. **Guardrails** (`backend/app/agent/guardrails.py`): denylist de endpoints de sistema/import/reglas, método HTTP permitido, claves `[A-Za-z_][A-Za-z0-9_.-]`, sin paths relativos/absolutos, sin `..`, sin barras invertidas, sin URLs, sin caracteres de shell, sin `NaN`/`inf`, tope de profundidad/ítems/longitud/payload. Devuelve una copia limpia; nunca muta la entrada.
4. **Executor** (`backend/app/agent/executor.py`): una aprobación L2 = token opaco de un solo uso, ligado a sesión + herramienta + argumentos canónicos, con TTL. Reutilizar un token, cambiar argumentos o cambiar sesión → `invalid_approval`. Límite de llamadas por sesión. Errores de despacho se reportan como `dispatch_failed`, sin stack ni secretos.
5. **Auditoría** (`backend/app/agent/audit.py`): log append-only con secuencia monótona y lock. Registra también denegaciones y aprobaciones pendientes. Redacta `password`, `secret`, `token`, `credential`, `authorization`, `api_key`, `private_key`, `cookie`, `path`, `url`; acota strings a 512 chars y listas a 100 items; JSON sin valores no finitos.
6. **API** (`backend/app/api/agent.py`): `GET /api/agent/tools`, `POST /api/agent/execute`, `GET /api/agent/audit`, `POST /api/agent/cancel`. `PDFBS_AGENT_ENABLED=0` deshabilita los cuatro (404).

## Límites y configuración

Ver `.env.agent.example`. Valores por defecto: scopes `read+plan`, 32 llamadas por sesión, TTL de aprobación 300 s, payload 64 KB. `build_config()` rechaza scopes desconocidos al arrancar.

## Riesgos aceptados / pendientes

- **Sin LLM todavía**: la UI muestra herramientas y argumentos; no hay interpretación de lenguaje natural ni prompt injection que mitigar en este momento. Cuando se conecte un modelo, el output del modelo nunca debe convertirse en herramienta ni argumento sin pasar por registry + policy + guardrails.
- **Auditoría en memoria**: no sobrevive al reinicio. Persistir en DB antes de exposición pública multiusuario.
- **Rate limit**: el agente hereda el rate limit global de `/api`; no tiene uno propio por token aún.
- **MCP**: solo como capa futura opcional, con token audience propio, sin passthrough y con validación SSRF. No se habilita en este entregable.
- **Licencias**: decidir AGPL vs comercial de PyMuPDF antes de publicar el servicio (`docs/CLOUD_ROADMAP.md`, C8).

## Verificación

Gates por lote: `ruff check`, `pytest` (registry/policy/audit/guardrails/executor + suite completa), `oxlint`, `vitest`, `tsc -b && vite build`. CI debe estar en verde en cada commit antes de avanzar.
