# Enterprise Hybrid RAG

Motor RAG empresarial con búsqueda híbrida, permisos por documento, respuestas con citas y auditoría verificable.

**Estado: fases 1 a 7 implementadas; siguiente entrega: evaluación de calidad y rendimiento.** PDF/DOCX con OCR local español/inglés, versiones y referencias al origen. Búsqueda semántica con E5 y pgvector, BM25 real y fusión RRF, con permisos aplicados antes de puntuar. Un indexador incorpora automáticamente los fragmentos nuevos y existentes. La fase 5 añade reranking local y generación con citas comprobadas contra las fuentes.

## Arranque local

Requisitos: Ubuntu en WSL2 con Docker Engine activo, plugin Docker Compose, GNU Make y uv. Python 3.12 se selecciona mediante `.python-version`.

```bash
make bootstrap
make dev
make smoke
```

- Interfaz: http://localhost:8000/app/ — [acceso y desarrollo](docs/demo-interface.md)
- API: http://localhost:8000
- OpenAPI de desarrollo: http://localhost:8000/docs
- `GET /health/live`: proceso activo, sin consultar dependencias.
- `GET /health/ready`: comprueba PostgreSQL; devuelve `503` si no está disponible.

Compose provisiona los roles y aplica las migraciones antes de iniciar API, worker e indexador. `make smoke` verifica salud, autorización, ingesta con OCR y las tres modalidades de búsqueda por HTTP con el modelo real. Elimina sus identidades y documentos temporales al terminar. Para crear tu propia demo: `uv run --locked rag-admin demo --output demo.token.json`; consulta [identidad y roles](docs/access-control.md), [subida y versiones](docs/document-ingestion.md) y [búsqueda híbrida](docs/hybrid-retrieval.md).

`make bootstrap` genera contraseñas locales aleatorias en `.env` con permisos `600`, completa las variables nuevas y conserva los valores existentes. Los puertos se publican en `127.0.0.1`. `make down` conserva el volumen de desarrollo.

Bootstrap y la construcción Docker descargan modelos fijados por revisión y SHA-256: unos 279 MB en total, incluido el reranker. Los embeddings, el reranking y el OCR funcionan localmente, sin claves de proveedores ni descargas en ejecución. Los tests de calidad usan adaptadores deterministas de prueba; el smoke Docker y las mediciones de recuperación usan OCR, embeddings y reranker reales. El LLM de generación se prueba con proveedores simulados.

La interfaz permite gestionar documentos y versiones, seguir la ingesta y consultar respuestas con fuentes. La fase 5 se entregó en PR por funcionalidad. La primera incorpora [reranking multilingüe local](docs/reranking.md), opcional mediante `rerank: true` en el endpoint de búsqueda. El [adaptador LLM configurable](docs/generation-provider.md) queda desactivado hasta indicar servidor y modelo. Ya está disponible el endpoint de [respuestas con citas y abstención](docs/answers.md) y [SSE con cancelación](docs/answer-streaming.md).

## Calidad

```bash
make test              # Unitarios, sin Docker ni proveedores externos
make test-integration  # PostgreSQL/pgvector efímero e independiente
make coverage          # Suite completa; umbral del 90 %, incluidas ramas
make lint              # Ruff: estilo e imports
make typecheck         # mypy estricto
make check             # Todos los controles anteriores salvo test unitario duplicado
```

Cada PR ejecuta los mismos controles y verifica la imagen Docker. `coverage.xml` queda disponible como artefacto de CI. Las pruebas no requieren claves de proveedores. La generación real necesita configurar un servidor, un modelo y, si el proveedor lo exige, su clave.

## Organización

```text
src/enterprise_hybrid_rag/  API, configuración y conexión a PostgreSQL
tests/unit/                Configuración, fallos, timeouts y contrato HTTP
tests/integration/         PostgreSQL y extensión vector reales
docker/                    Inicialización de servicios
scripts/                   Arranque, integración y smoke tests
docs/                      Plan, desarrollo y decisiones de arquitectura
.github/workflows/         Integración continua
```

Consulta [el plan por fases](docs/plan.md), [la guía WSL2](docs/development.md), [la arquitectura](docs/architecture.md) y [las instrucciones de contribución](AGENTS.md).

La fase 7 incorpora [trazabilidad y consumo](docs/observability.md), [verificación de integridad y anclajes](docs/audit-integrity.md), y [límites compartidos/panel administrativo](docs/usage-controls.md). El operador puede usar `rag-audit verify` para comprobar el registro y `rag-admin limits` para ajustar capacidad por empresa. La evaluación de calidad/rendimiento queda en la fase 8.
