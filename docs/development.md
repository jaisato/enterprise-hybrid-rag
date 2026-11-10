# Desarrollo en Ubuntu / WSL2

El daemon Docker debe ejecutarse dentro de Ubuntu. Este proyecto utiliza Docker Engine y el plugin Compose; no requiere Docker Desktop.

Para ejecutar todo el proyecto sin dependencias de desarrollo en el host, utiliza
[el stack completo Docker/WSL](local-docker.md). Esta guía describe el desarrollo
con herramientas del host y el Compose base.

## Comprobaciones previas

```bash
uname -r
systemctl is-active docker
docker info
docker compose version
uv --version
```

Si Docker no está instalado, sigue la [guía oficial para Ubuntu](https://docs.docker.com/engine/install/ubuntu/). WSL admite [systemd](https://learn.microsoft.com/en-us/windows/wsl/systemd). La cuenta debe tener acceso autorizado al socket del daemon; no cambies sus permisos a `666`.

Mantén el repositorio en el sistema Linux, por ejemplo `~/projects/enterprise-hybrid-rag`. `make bootstrap` ejecuta `uv sync --locked`, crea `.env` con permisos `600` y contraseñas aleatorias si falta, y completa únicamente variables nuevas o vacías. Conserva los valores existentes y no sigue enlaces simbólicos de `.env`. No modifica instalaciones globales ni la configuración de WSL.

## Ciclo de desarrollo

`make dev` espera a que API, worker, indexador y PostgreSQL estén saludables. `make logs` sigue sus logs. `make smoke` comprueba autorización, OCR, ingesta y búsqueda con el modelo real. Los procesos usan un usuario sin privilegios, filesystem de solo lectura y `/tmp` temporal. Worker e indexador tienen límites de memoria, CPU y procesos; sus healthchecks comprueban actividad reciente y no exponen puertos HTTP.

Para recarga automática en el host, levanta PostgreSQL con `docker compose up -d --wait db`, ejecuta `docker compose run --rm provision`, `make migrate`, y después `make run`, `make worker` y `make indexer` en terminales distintas. Si cambias `DATABASE_PORT` o las credenciales, actualiza también los tres DSN de `.env`. Los caracteres reservados de contraseñas necesitan codificación URL; la interpolación sencilla de Compose está destinada únicamente a las credenciales locales generadas por bootstrap.

`make down` conserva los datos. La imagen PostgreSQL ejecuta `docker/postgres/init.sql` solo al inicializar un volumen vacío. Los cambios posteriores se aplican mediante Alembic y el servicio `provision` configura los roles también en volúmenes existentes.

## Tests

`make test` no necesita servicios. `make coverage` levanta PostgreSQL en un proyecto Compose separado, con almacenamiento efímero, ejecuta unitarios e integración y elimina ese contenedor al terminar, incluso si un test falla.

El puerto de integración es `55433`; puede cambiarse con `TEST_DATABASE_PORT=55434 make coverage`. El nombre del proyecto de tests se fija explícitamente para no heredar `COMPOSE_PROJECT_NAME`; puede personalizarse mediante `TEST_COMPOSE_PROJECT_NAME`. Para suites simultáneas, usa nombres y puertos de tests distintos. La API y base de desarrollo usan `8000` y `55432`; se pueden configurar en `.env`.

## Configuración y secretos

La aplicación requiere `DATABASE_URL` con esquema `postgresql+asyncpg`. `APP_ENV` acepta `development`, `test` o `production`; las rutas de documentación solo se habilitan en desarrollo. El plazo total de readiness es configurable entre más de cero y 30 segundos.

La API utiliza `rag_app`, el worker `rag_worker`, y las migraciones y administración explícita `rag_migrator`. Las variables de contraseña son `RAG_APP_PASSWORD`, `RAG_WORKER_PASSWORD` y `RAG_MIGRATOR_PASSWORD`. `provision` configura esos roles de forma idempotente y `migrate` aplica Alembic antes de arrancar API y worker. Cada contenedor recibe solo su propio DSN; el parser hijo no hereda esos DSN.

Para actualizar una instalación de la fase 1, conserva el volumen y ejecuta `make bootstrap`: añade las contraseñas de roles y `MIGRATION_DATABASE_URL` que falten sin rotar las credenciales existentes. Después ejecuta `make dev` y `make smoke`. No hace falta eliminar el volumen. Si ejecutas la API en el host con `make run`, ajusta el `DATABASE_URL` heredado al usuario `rag_app` y su nueva contraseña; Compose ya utiliza esa cuenta de forma independiente.

`make migrate` o `uv run --locked rag-migrate upgrade head` aplican las migraciones con `MIGRATION_DATABASE_URL`. Las credenciales con caracteres reservados deben codificarse como URL en los DSN del host; las contraseñas de los ejemplos son alfanuméricas y solo de desarrollo. El Compose base es de desarrollo; el overlay de producción y sus ensayos están documentados en [deploy/README.md](../deploy/README.md). Consulta [los permisos y comandos de administración](access-control.md).

Para actualizar desde la fase 2, ejecuta `make bootstrap`, `make dev` y `make smoke`. Bootstrap añade `RAG_WORKER_PASSWORD` y `WORKER_DATABASE_URL` sin cambiar los valores existentes. La migración `0002_document_ingestion` conserva los documentos de metadatos previos, que tendrán `active_version=null` hasta subir su primer archivo. No elimines el volumen para actualizar. Una base sin la migración esperada produce readiness `503`.

Desde la fase 3 se usa la misma secuencia. `0003_hybrid_retrieval` añade las características de búsqueda sin modificar originales ni fragmentos. El indexador prepara automáticamente las versiones activas existentes. Durante ese proceso, sus búsquedas devuelven `503` y `Retry-After: 2`. El rol del indexador sigue siendo `rag_worker`; no se añaden credenciales.

`rag-assets` verifica/provisiona OCR, E5 y el reranker en `~/.cache/enterprise-hybrid-rag` (host) o `/opt/rag-models` (imagen); `RAG_MODEL_DIR` permite cambiar esa ubicación. `rag-assets --ocr-only` evita descargar los modelos semánticos para las pruebas deterministas. La primera provisión requiere red; los procesos de inferencia no descargan archivos y la telemetría de ONNX está desactivada. Para medir con modelos reales: `uv run --locked python scripts/evaluate-retrieval.py --rerank`.

La etapa 5c añade `0004_answer_audit` (acciones de preparación y finalización de respuestas). Ejecutar `make migrate` antes de arrancar la nueva API; readiness exige esta revisión. El downgrade al esquema de fase 4 conserva las auditorías históricas.
