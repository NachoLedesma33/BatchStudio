# Cloud roadmap — PDF Batch Studio

Objetivo: mismo código, dos modos.

- `PDFBS_MODE=local` (default): comportamiento actual. SQLite en `~/.pdf-batch-studio`, diálogos nativos, token por proceso, worker embebido. **No se rompe.**
- `PDFBS_MODE=cloud`: API detrás de un host con proceso persistente (Render/Railway free), DB Postgres, object storage S3/R2, tokens por usuario, UI por upload/download.

Frontend se publica en Vercel como sitio estático. API NO va a Vercel Functions: el worker, SQLite y SSE no sobreviven a invocaciones efímeras.

Regla de ejecución: cada item se marca `[x]` recién cuando pasan los gates correspondientes. No se marca por "casi".

## Estado

| Fase | Estado |
|------|--------|
| C0 CI + manifiestos de deploy | LISTO (falta ejecución remota) |
| C1 Modo cloud (config, health, capabilities) | LISTO |
| C2 Auth por usuario + dueño de sesión + scopings | LISTO |
| C3 Storage S3/R2 + upload/download | LISTO |
| C4 Worker durable + materialización + SSE/polling | LISTO |
| C5 Frontend cloud (base URL, upload, sin diálogos nativos) | LISTO |
| C6 Hardening cloud (CORS, rate limit, tamaños, headers) | LISTO |
| C7 Tests cloud + E2E + gates | LISTO (CI remota verde en `3b8cc8c`) |
| C8 Runbook, secretos y licencia PyMuPDF | PAUSADO: licencia comercial decidida; secretos pendientes |
| A0 Agente sin LLM sobre API v2 | LISTO (CI remota verde en `3b8cc8c`) |
| P0 Verificación F7 (desbloqueo/firma/comparación/PDF-A) | LISTO |

Última corrida local: backend `165 passed`; frontend lint sin errores (warnings preexistentes), `tsc -b`, `24 tests`, build OK.

## C0 — CI + manifiestos de deploy

- [x] `.github/workflows/ci.yml` existente: pytest (Windows), oxlint, tsc, vitest, build.
- [x] `vercel.json` con build de `frontend/` y `outputDirectory: frontend/dist`.
- [x] `render.yaml` con web service Python, `plan: free`, `healthCheckPath: /api/health`.
- [x] `.github/workflows/deploy.yml` con deploy a Render por `RENDER_DEPLOY_HOOK_URL` y a Vercel por `VERCEL_TOKEN`/`VERCEL_ORG_ID`/`VERCEL_PROJECT_ID`; sin secretos = no-op verde.
- [x] `.env.cloud.example` con todas las variables cloud.
- [x] CI no falla cuando no hay secretos de deploy (gate `workflow_run` + secrets a nivel job).

## C1 — Modo cloud en backend

- [x] `AppConfig.mode` (`local|cloud`) desde `PDFBS_MODE`.
- [x] `PDFBS_DATA_DIR` en cloud apunta a `/tmp` por defecto (efímero explícito).
- [x] `/api/health` y `/api/capabilities` reportan `mode` y storage/DB seleccionados.
- [x] `build_services()` construye repos DB y storage según modo.
- [x] Modo local queda con valores por defecto idénticos a hoy.

## C2 — Auth por usuario y dueño de sesión

- [x] Migración `004_cloud.sql`: `sessions.owner_id`, `api_tokens(token_hash, session_id, created_at, revoked_at)`.
- [x] Endpoint público `POST /api/auth/claim` (solo cloud): crea sesión + token aleatorio; devuelve token y `session_id`.
- [x] Middleware en cloud valida `X-PDFBS-Token`/Bearer contra hash en DB y fija `request.state.owner_id`.
- [x] `get_session_id` en cloud: usa la sesión del dueño del token; ignora `session_id` ajeno con 404/403.
- [x] Endpoints que hoy no filtran por sesión (documentos, jobs, eventos, cancel/retry, reportes, páginas, búsqueda, reglas, settings, historial) pasan a filtrar por dueño.
- [x] Token local NO se acepta en modo cloud y viceversa (test dedicado).

## C3 — Storage S3/R2

- [x] `app/storage/base.py`: `save`, `materialize`, `delete`, `url`, `key`.
- [x] `app/storage/local.py`: comportamiento actual.
- [x] `app/storage/s3.py`: S3-compatible (R2) vía `boto3`, opcional; `endpoint_url`, bucket, keys por `owner/session/job`.
- [x] Upload multipart existente (`/api/files/upload`) pasa por storage.
- [x] Download de resultados por key con control de dueño (`/api/artifacts/download`).
- [x] Las URIs `s3://...` nunca se devuelven como path local del servidor.

## C4 — Worker y progreso en la nube

- [x] Cola en DB persistente; `recover_interrupted()` se ejecuta al arrancar en cloud.
- [x] Worker materializa insumos `s3://` en `tmp_dir/inputs` antes de `plan()`/`execute()` y publica salidas a storage.
- [x] `output_path` entregado es URI `s3://`; la descarga usa URL firmada.
- [x] Eventos SSE siguen funcionando con proceso persistente; frontend usa fetch+SSE según modo.
- [x] Un único worker por proceso + limpieza de `tmp_dir` al terminar cada job.

## C5 — Frontend cloud

- [x] `VITE_API_BASE` con default `/api`.
- [x] `VITE_MODE=cloud` oculta import por ruta/carpeta/reveal/reglas y la operación que requiere imágenes locales.
- [x] Cloud entra con `POST /api/auth/claim`, guarda token en `localStorage`.
- [x] Upload multipart y descarga de resultados por key.
- [x] La UI no muestra rutas absolutas del servidor; preview y SSE incluyen token.
- [x] Modo local sin cambio visual ni de atajos.

## C6 — Hardening

- [x] CORS configurable por `PDFBS_CORS_ORIGINS` (cloud), loopback-only en local.
- [x] `Host` permitido configurable en cloud (`PDFBS_ALLOWED_HOSTS`).
- [x] Rate limit en `/api/auth/claim` y uploads por IP.
- [x] Cap de tamaño de upload por request (`PDFBS_MAX_UPLOAD_MB`).
- [x] Headers de seguridad en respuestas cloud (`nosniff`, `X-Frame-Options`, `Referrer-Policy`, `no-store`).
- [x] Logs sin tokens, paths de usuario ni contenido de PDFs (worker solo registra IDs y códigos).

## C7 — Gates

- [x] pytest suite completa en local y en modo cloud con mocks de S3 (162 tests).
- [x] oxlint 0 errores, `tsc -b`, vitest (17 tests), build.
- [x] Prueba de aislamiento: usuario A no ve sesión/doc/job/historial/settings de usuario B.
- [x] Prueba de que modo local sigue idéntico (token por proceso + path Policy + worker arrancando).
- [x] CI de GitHub en verde con los nuevos tests (`3b8cc8c`, run `46060368072`).

## C8 — Runbook

- [x] `docs/CLOUD_DEPLOY.md`: orden de variables, secretos y verificación post-deploy.
- [x] Decisión PyMuPDF: licencia comercial elegida 2026-11-27. No exponer público sin clave vigente. Deploy real pausado por decisión del usuario hasta cargar secretos en el panel del proveedor.
- [x] Aviso de que Render free duerme y su FS es efímero; Postgres/R2 externos para datos persistentes.
- [x] Repositorio no expone secretos; `.env.cloud.example` sin valores reales.

## P0 — Verificación F7

- [x] Revisar `d2152ff`, `64d7dff`, `059e700` contra los planes: desbloqueo, firma visual, comparación, recorte, páginas en blanco, rotación automática, anotaciones, PDF/A.
- [x] Corregir lo que no esté realmente implementado.
- [x] Tests/API de las operaciones tocadas (`tests/unit/test_f7_operations.py`).

## A0 — Agente (sin LLM)

- [x] L1 `backend/app/agent/registry.py`: allowlist deny-by-default derivada de `services.registry.kinds()` + tools `preview`/`run` (`97d0973`).
- [x] L2 `backend/app/agent/policy.py`: scopes `agent:read|plan|run|write`, default `read+plan`, fail-closed en args malos (`8359f02`).
- [x] L3 `backend/app/agent/audit.py`: log append-only, seq monótona, redacción de secretos/paths/URLs (`2c11b85`).
- [x] L4 `backend/app/agent/guardrails.py`: denylist de sistema/import/reglas, paths/URLs/chars/límites (`9a7f917`).
- [x] L5 `backend/app/agent/executor.py`: HITL L2 con token opaco de un solo uso ligado a args, TTL y límite por sesión (`d23cf1a`).
- [x] L6 `backend/app/api/agent.py`: `/tools`, `/execute`, `/audit`, `/cancel` sobre la misma sesión/token (`ccd4ed1`).
- [x] L7-8 UI `AgentPanel` + cliente tipado + pestaña "Asistente" + tests de aprobación/cancelación (`859be37`, `ea5dffc`).
- [x] L9 configuración `PDFBS_AGENT_*`, kill switch y `.env.agent.example` (`94b334c`, `3b8cc8c`).
- [x] Test de integración API: scopes, redacción en auditoría, aprobación one-time y kill switch (`3b8cc8c`).
- [x] Gates locales: `ruff`, pytest `162 passed`, `oxlint`, vitest `17 passed`, `tsc -b`, `build`.
- [x] CI remota verde (`3b8cc8c`, run `46060368072`).
- [x] `docs/AGENT_SECURITY.md`: modelo de confianza, capas, configuración y riesgos.
- [ ] Conexión LLM futura: la salida del modelo nunca debe saltarse registry + policy + guardrails.
- [ ] Persistir auditoría y añadir rate limit propio antes de exposición pública multiusuario.

## Gates finales

- `python -m pytest -q` en backend → 162 passed.
- `npm run lint` → 0 errores (warnings preexistentes).
- `npx tsc -b` → OK.
- `npm run test:run` → 17 passed.
- `npm run build` → OK.
- CI de GitHub en verde → `3b8cc8c`, run `46060368072`.
- Deploy en seco (`deploy.yml` sin secretos) no rompe nada → lógica verificada; ejecución remota pendiente.
