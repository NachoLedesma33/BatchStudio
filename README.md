# PDF Batch Studio

Aplicación para preparar, revisar y transformar **lotes de archivos PDF** desde una sola interfaz. Funciona igual en dos modos:

- **Local** (predeterminado): el procesamiento ocurre en tu máquina. Los PDF no salen del equipo. SQLite, diálogos nativos, worker embebido y token por proceso.
- **Cloud**: la misma UI apunta a una API persistente con Postgres, storage S3/R2, tokens por navegador/sesión y descarga mediante URLs firmadas. Útil para exponer el flujo a un equipo sin instalar nada.

No es un visor de PDF: es una **estación de trabajo por lotes**. Entrás con una carpeta o una cola de archivos, revisás el plan, ejecutás la operación y obtenés un resultado trazable.

## Qué podés hacer

### Ingesta y organización

- Arrastrar PDFs o elegirlos desde el explorador; en local también podés agregar una carpeta completa.
- Quitar o incluir documentos del lote sin borrar los archivos originales.
- Detectar duplicados por `sha256`: solo marca contenido idéntico byte a byte, nunca archivos distintos por tener el mismo nombre.
- Ordenar la lista manualmente, por nombre, tamaño o cantidad de páginas.
- Reordenar el lote con drag & drop (dnd-kit), con selección por `Ctrl`/`Shift` + clic.
- Renombrar el lote y definir el nombre del archivo final.
- Previsualizar páginas renderizadas en el backend antes de aplicar cambios.

### Unir y dividir

- **Unir** cientos de PDF en un único documento, con resumen de archivos, páginas y tamaño.
- **Dividir** por rangos (`1-3, 5, 8-10`), cada N páginas o página por página.
- Vista previa del plan de división con advertencias y errores antes de ejecutar.
- Plantillas de nombre y políticas de colisión: sufijo, fallar o sobrescribir.
- Elegir carpeta de destino y controlar la sobrescritura.

### Edición por página

- Rotar páginas seleccionadas `+90`/`-90` con deshacer/rehacer.
- Incluir o excluir páginas.
- Extraer la selección a un nuevo PDF.
- Guardar el estado de organización y volver a cargarlo.
- Rotación automática de páginas escaneadas.

### Conversiones y extracción

- PDF a imágenes (PNG u otros formatos, DPI configurable).
- Imágenes a PDF con rotación configurable.
- Extraer texto y extraer anotaciones.
- Editar metadatos: título, autor, asunto, palabras clave y limpieza.
- Comprimir PDF (modo normal o con pérdida cuando el entorno lo permite).
- Marca de agua y numeración de páginas con formato `{page}` / `{total}`.
- Recortar márgenes por lado.
- Desbloquear PDF protegido con contraseña.
- Firma visual con imagen (no firma criptográfica).
- Comparar dos PDF.
- Intento de conversión a PDF/A, con aviso claro cuando falta generador/validador.

### Búsqueda, cola y trazabilidad

- Índice de texto buscable con reconstrucción manual.
- Cola de trabajos con estado, etapa, progreso en tiempo real vía SSE y archivo actual.
- Cancelar trabajos en ejecución y reintentar los fallidos.
- Historial exportable a JSON, CSV o TXT.
- Autoguardado y restauración de la sesión de trabajo.
- Región viva para lectores de pantalla y avisos de resultado.

### Automatización (modo local)

- Reglas guardadas para repetir operaciones: unir, dividir, extraer o comprimir.
- Perfiles de parámetros reutilizables.
- Carpetas vigiladas con activar/pausar/eliminar.
- Atajos de teclado y diálogos nativos de carpeta y "Guardar como".

### Interfaz

- Temas claro/oscuro y cuatro paletas persistentes: **Taller** (grafito + cian, predeterminada), Dossier, Editorial y Prensa.
- Iconografía SVG consistente y marca propia, sin dependencias de imágenes externas.
- Diseño responsive, foco visible y mensajes accesibles.

## Entrega de valor

| Necesidad | Qué entrega BatchStudio |
|-----------|-------------------------|
| Procesar volumen de PDF sin abrir uno por uno | Lote único con resumen, vista previa y ejecución en cola |
| Evitar errores de orden o páginas sueltas | Reordenamiento visual, inclusión/exclusión, duplicados por contenido y plan previo |
| Trabajar con información sensible | Modo local por defecto: los archivos nunca se suben a un servidor |
| Trabajar en equipo sin instalaciones | Modo cloud: UI estática + API persistente, tokens por sesión y datos aislados por dueño |
| No perder trabajo | Autoguardado, historial, reintentos, export y cola recuperable al reiniciar |
| Saber qué pasó | Progreso por etapa, reportes, avisos accesibles y export del historial |
| Integrarse en un flujo existente | Reglas, perfiles y carpetas vigiladas en local; API v2 en ambos modos |
| Operar con entornos heterogéneos | Detección real de herramientas externas: `/api/system/capabilities` marca lo disponible y lo que falta, sin simularlo |

La propuesta de valor es simple: **menos trabajo manual, menos errores de lote y más control sobre dónde se procesan los archivos**. El mismo código cubre desde uso personal offline hasta un servicio interno desplegado, sin mantener dos aplicaciones distintas.

## Modos de ejecución

| Modo | Datos | Archivos | Autenticación | Funciones limitadas |
|------|-------|----------|---------------|---------------------|
| `local` | SQLite en `~/.pdf-batch-studio` | Sistema de archivos local | Token por proceso en `#token=…` | Ninguna; incluye diálogos nativos, reglas y carpetas vigiladas |
| `cloud` | Postgres | S3/R2 con URIs `s3://…` | Token anónimo por navegador emitido por `/api/auth/claim` | Sin import por ruta/carpeta, sin diálogos nativos ni reglas |

En cloud, los resultados se descargan desde `/api/artifacts/download`, que valida que la URI pertenezca al job de la sesión y redirige a una URL firmada. Las rutas absolutas del servidor nunca se exponen en la UI.

Ver `docs/CLOUD_DEPLOY.md` para variables, secretos y verificación post-deploy. Ver `docs/CLOUD_ROADMAP.md` para el estado de las fases.

## Estructura

- `backend/` — FastAPI + PyMuPDF (Python 3.12)
- `frontend/` — React + TypeScript + Vite
- `scripts/` — generación de PDFs de prueba, benchmark y empaquetado de escritorio
- `docs/` — SDD, roadmap cloud, runbook y resultados de benchmark

## Requisitos

- Python 3.12
- Node.js 20+
- Opcional en cloud: Postgres y storage compatible con S3 (Cloudflare R2 recomendado)

## Backend

```bash
cd backend
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload
```

## Frontend

```bash
cd frontend
npm install
npm run dev
```

Abrir <http://localhost:5173> (el proxy redirige `/api` al backend). Para usar otro puerto sin chocar con otras apps:

```bash
VITE_PORT=5187 VITE_API_TARGET=http://127.0.0.1:8791 npm run dev
```

## Modo aplicación (un solo proceso)

Compilá la interfaz una vez y el backend la sirve desde el mismo proceso; se abre en el navegador sin necesidad de levantar Vite:

```bash
cd frontend
npm install
npm run build

cd ../backend
python -m app.desktop
```

Si el puerto 8765 está ocupado, elige uno libre automáticamente.

## Ejecutable de escritorio

Genera un ejecutable autónomo (no requiere Python instalado):

```bash
cd frontend && npm install && npm run build && cd ..
pip install pyinstaller
python scripts/build_desktop.py
```

El resultado queda en `packaging/build/dist/PDF Batch Studio/`.

## Datos y configuración

- Directorio de datos: `~/.pdf-batch-studio` (configurable con `PDFBS_DATA_DIR`). Ahí viven `db/app.db` (SQLite en WAL), `cache/thumbs/`, `imports/` y `tmp/`.
- API v2: `/api/sessions`, `/api/documents`, `/api/jobs`, `/api/history`, `/api/system/capabilities`, `/api/health`. `/api/merge-jobs` queda como alias compatible.
- Token local: viaja en `#token=…`, se guarda en `sessionStorage` y se envía en `X-PDFBS-Token`.
- Capacidades externas (Tesseract, LibreOffice, qpdf, Ghostscript) se detectan en tiempo real; `/api/system/capabilities` informa cuáles faltan, sin simularlas.
- En cloud, `PDFBS_MODE=cloud` habilita Postgres, S3/R2, CORS/Host configurables, rate limit y token por dueño. Nunca commitear secretos; usar `.env.cloud.example` como plantilla.

## Ejecución rápida

```bash
npm run all    # backend + frontend en desarrollo (sin token)
npm run prod   # compila el frontend y abre la app en un solo proceso
```

## Tests

Backend:

```bash
cd backend
python -m pytest -q
```

Frontend:

```bash
cd frontend
npm run lint
npx tsc -b
npm run test:run
npm run build
```

CI (`.github/workflows/ci.yml`) corre ambos gates en `windows-latest` para cada PR. El deploy (`.github/workflows/deploy.yml`) corre solo después de CI verde y no hace nada si faltan secretos.

## Benchmark

```bash
python scripts/benchmark_split.py --pages 500
```

## Limitaciones honestas

- La firma visual inserta una imagen; no equivale a una firma digital criptográfica.
- La conversión a PDF/A es un intento dependiente del entorno; no incluye un validador propio.
- En cloud no hay importación por ruta absoluta ni carpetas vigiladas: el ingreso es por upload. Es una decisión de seguridad, no una omisión.
- Antes de exponer el servicio al público hay que resolver la licencia de PyMuPDF (AGPL vs comercial).

## Desviaciones del SDD

- Token de sesión del backend: implementado en F0 (token local en `#token=…`, header `X-PDFBS-Token`, verificación de `Origin`/`Host`, `/api/health` exento).
- La importación en el frontend se realiza por carga de archivos (upload) a una carpeta temporal controlada, porque el navegador no expone rutas absolutas.
- El reordenamiento se hace con dnd-kit (drag & drop) además de la lista.
- Se usa renderizado de páginas en el backend (PNG) en lugar de PDF.js en el frontend.
- Los diálogos nativos de carpeta y "Guardar como" corren en un proceso aparte (tkinter) porque el navegador no puede abrir el selector del sistema operativo.
- La detección de duplicados compara `sha256` (contenido idéntico byte a byte): nunca marca archivos distintos. Solo excluye/incluye documentos del lote; no borra archivos.
- El ejecutable de escritorio abre la interfaz en el navegador del sistema (no incluye un WebView propio).
