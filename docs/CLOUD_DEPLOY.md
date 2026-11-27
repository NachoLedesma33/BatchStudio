# Cloud deploy runbook — BatchStudio

Objetivo: publicar la UI en Vercel y la API persistente en Render/Railway sin romper el modo local.

## 1. Precondiciones

1. Repo con CI verde (`CI` workflow).
2. Postgres externo (Neon/Supabase/Render/Railway). Render Postgres free expira a los 30 días: usar un proveedor separado para producción duradera.
3. Object storage S3-compatible. Recomendado Cloudflare R2 (egress gratis): bucket privado + access key con permisos `GetObject`, `PutObject`, `DeleteObject`.
4. Cuenta de Render/Railway y de Vercel.
5. Licencia comercial de PyMuPDF decidida 2026-11-27; clave vigente **antes** de exponer el servicio al público.
6. Deploy real pausado por decisión del usuario: `deploy.yml` sigue como no-op verde hasta cargar secretos en el panel del proveedor.

## 2. Backend (Render/Railway)

Crear un web service desde `render.yaml` (o equivalente en Railway).

Comando sugerido:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Variables de entorno (valores reales solo en el panel del proveedor):

```dotenv
PDFBS_MODE=cloud
PDFBS_DATA_DIR=/tmp/pdfbs
PDFBS_DB_URL=postgresql://user:password@host:5432/dbname?sslmode=require
PDFBS_STORAGE=s3
PDFBS_S3_BUCKET=<bucket>
PDFBS_S3_ENDPOINT=https://<account>.r2.cloudflarestorage.com
PDFBS_S3_REGION=auto
PDFBS_S3_ACCESS_KEY=<access-key>
PDFBS_S3_SECRET_KEY=<secret-key>
PDFBS_CORS_ORIGINS=https://<proyecto>.vercel.app
PDFBS_ALLOWED_HOSTS=<servicio>.onrender.com
PDFBS_MAX_UPLOAD_MB=25
PDFBS_RATE_LIMIT_PER_MIN=60
```

`PDFBS_CORS_ORIGINS` y `PDFBS_ALLOWED_HOSTS` son obligatorios en cloud. Separar múltiples valores con coma.

Verificación:

```bash
curl https://<servicio>.onrender.com/api/health
# {"status":"ok","mode":"cloud","storage":"s3","db":"postgres"}
```

`POST /api/auth/claim` debe devolver `{"token":"...","session_id":"..."}` sin enviar headers.

## 3. Frontend (Vercel)

Importar el repo con root `frontend/` o usar `vercel.json` incluido.

Variables de entorno de Vercel:

```dotenv
VITE_MODE=cloud
VITE_API_BASE=https://<servicio>.onrender.com/api
```

La UI guarda el token cloud en `localStorage`, oculta import por ruta/carpeta, reglas y diálogos nativos, y descarga resultados vía `/api/artifacts/download`.

## 4. Deploy automático

Secretos del repo (nunca en el código):

- `RENDER_DEPLOY_HOOK_URL`
- `VERCEL_TOKEN`
- `VERCEL_ORG_ID`
- `VERCEL_PROJECT_ID`

`deploy.yml` corre **después** de que `CI` termine con éxito en `main`. Si faltan secretos, los jobs quedan verdes con un mensaje de "deploy omitido". El commit desplegado es el SHA que pasó CI, no un `main` movido después.

## 5. Post-deploy

1. `GET /api/health`: `mode=cloud`, `storage=s3`, `db=postgres`.
2. Subir un PDF desde la UI cloud: el documento debe persistir con URI `s3://...`.
3. Ejecutar una unión: el resultado debe descargarse y no exponer rutas absolutas del servidor.
4. Abrir dos navegadores/perfiles: cada token ve solo sus documentos, jobs e historial.
5. Confirmar que `OPTIONS` y orígenes no listados en CORS son rechazados.
6. Confirmar que `/api/auth/claim` y `/api/files/upload` devuelven `429` al superar el límite.

## 6. Limpieza y rollback

- Los temporales de cada job viven en `PDFBS_DATA_DIR/tmp` y se borran al terminar; el filesystem del host es efímero.
- Render free duerme tras ~15 min de inactividad; Railway free tras ~5–10 min. El primer request tras el sueño puede tardar.
- Para volver al modo local: quitar `PDFBS_MODE`/`VITE_MODE` o ponerlos en `local`. SQLite, token por proceso, `PathPolicy`, reglas y diálogos nativos vuelven a su comportamiento original.
- Revocar un token cloud: actualizar `api_tokens.revoked_at`. No borrar la sesión: conserva el historial del dueño.
